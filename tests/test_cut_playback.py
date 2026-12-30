from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock, skipUnless

from studio import core, cut_model, cut_playback, workspace_render


def clip(key, asset, at, start, end, **fields):
    return {"id":key,"asset":asset,"at":at,"in":start,"out":end,**fields}


class PlaybackPlanTests(TestCase):
    def test_picture_priority_and_resume_at_correct_source_frame(self):
        base = clip("one","base",3,22,32)
        overlay = clip("two","overlay",6,4,8)
        tail = clip("three","stem",0,0,15)
        rows = [{"kind":"picture","clips":[base]},{"kind":"picture","clips":[overlay]},
                {"kind":"audio","clips":[tail]}]
        spans,frames = cut_playback.picture_spans({"tracks":rows})
        self.assertEqual(frames,15)
        self.assertEqual([(s["start"],s["end"],s["asset"],s["source"]) for s in spans],
                         [(0,3,None,0),(3,6,"base",22),(6,10,"overlay",4),
                          (10,13,"base",29),(13,15,None,0)])

    def test_approved_audio_only_and_muted_solo_does_not_suppress_other_tracks(self):
        one = clip("one","mic",0,0,30)
        two = clip("two","game",0,0,30)
        game = {"kind":"audio","clips":[two],"gain_db":-5}
        mic = {"kind":"audio","clips":[one],"muted":True,"solo":True}
        cut = {"tracks":[mic,game,{"kind":"picture","clips":[one]}]}
        self.assertEqual(cut_playback.audible_clips(cut,False),[])
        self.assertEqual(cut_playback.audible_clips(cut,True),[(-5,two)])
        mic["muted"] = False
        self.assertEqual(cut_playback.audible_clips(cut,True),[(0,one)])

    def test_split_preserves_outer_fades_and_rejects_split_in_fade(self):
        sources = {"mic":{"kind":"audio","media":{"duration":3}}}
        first = clip("one","mic",0,0,60,fade_in=12,fade_out=15)
        draft={"fps":30,"tracks":[{"id":"a","kind":"audio","clips":[first]}]}
        command = {"action":"split","track":"a","id":"one","new_id":"two","at":6}
        with self.assertRaisesRegex(ValueError,"outer fades"):
            cut_model.execute(draft,command,sources)
        edited=cut_model.execute(draft,{**command,"at":30},sources)["tracks"][0]["clips"]
        self.assertEqual([(row["fade_in"],row["fade_out"]) for row in edited],[(12,0),(0,15)])
        self.assertEqual(first["out"],60)

    def test_stem_alignment_trims_early_start_and_uses_only_matching_sync_result(self):
        assets = [{"id":"mic","kind":"audio"},{"id":"view","kind":"video"}]
        sync = {"mic:view":{"offset":1.25,"timestamp_offset":2,"method":"audio correlation"}}
        with mock.patch.object(core,"project",return_value={"assets":assets,"audio_sync":sync}):
            with mock.patch.object(core,"recording_offset",return_value=2):
                result=workspace_render.stem_position("fixture","mic","view",4,1)
                self.assertEqual(result,{"source_in":1.75,"edit_at":0,"method":"audio correlation"})
            with mock.patch.object(core,"recording_offset",return_value=3):
                result=workspace_render.stem_position("fixture","mic","view",1,3)
                self.assertEqual(result,{"source_in":0,"edit_at":5,"method":"OBS recording start timestamps"})


@skipUnless(core.FFMPEG.is_file() and core.FFPROBE.is_file(),"Local FFmpeg and FFprobe required")
class WorkspaceRenderTests(TestCase):
    def test_edited_track_export_with_real_decoder_and_synthetic_test_signal(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            video,mic = root/"picture.mp4",root/"mic.wav"
            for output,expression,encoding in [
                (video,"testsrc2=s=192x108:r=30:d=3",["-c:v","libx264","-threads","2"]),
                (mic,"sine=f=640:r=48000:d=3",["-c:a","pcm_s16le"]),
            ]:
                finished=core.run_capture([core.FFMPEG,"-v","error","-f","lavfi","-i",expression,*encoding,output],timeout=20)
                self.assertEqual(finished.returncode,0,finished.stderr)
            inputs={"v":{"kind":"video","path":str(video),"media":{"duration":3}},
                    "m":{"kind":"audio","path":str(mic),"media":{"duration":3}}}
            cut={"fps":30,"tracks":[
                {"id":"v","kind":"picture","clips":[clip("pic","v",0,30,84)]},
                {"id":"m","kind":"audio","gain_db":-3,"clips":[clip("sig","m",6,6,54,fade_in=6,fade_out=6)]},
            ]}
            original=[path.read_bytes() for path in (video,mic)]
            report=cut_playback.render(cut,inputs,root/"renders",preview=True,audio_allowed=True,
                                       progress=lambda *_:None,stopped=lambda:False)
            self.assertEqual(report["timeline_frames"],54)
            self.assertTrue(report["full_decode_passed"])
            self.assertEqual(report["audio_clips"],1)
            self.assertFalse(report["av_alignment"]["timing_warning"])
            self.assertGreater(report["max_volume_db"],-35)
            self.assertLess(report["max_volume_db"],-3)
            self.assertEqual(original,[path.read_bytes() for path in (video,mic)])
            self.assertTrue(any(cut_playback.waveform(mic,0,1)))
