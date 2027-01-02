from array import array
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from studio import commentary, core, cut_model, cut_playback, draft_audio, server


class ProfessionalAudioTests(TestCase):
    def test_crossfade_and_mixer_commands_are_atomic(self):
        assets = {"a":{"kind":"audio","media":{"duration":10,"audio_streams":2}}}
        original = {"fps":30,"tracks":[
            {"id":"one","kind":"audio","clips":[{"id":"outgoing","asset":"a","at":0,"in":0,"out":60}]},
            {"id":"two","kind":"audio","clips":[{"id":"incoming","asset":"a","at":45,"in":0,"out":60}]}]}
        updated = cut_model.execute(original,{"action":"crossfade","track":"one","id":"outgoing",
                                              "incoming_track":"two","incoming_id":"incoming"},assets)
        self.assertEqual([updated["tracks"][0]["clips"][0]["fade_out"],
                          updated["tracks"][1]["clips"][0]["fade_in"]],[15,15])
        self.assertNotIn("fade_in",original["tracks"][1]["clips"][0])
        with self.assertRaisesRegex(ValueError,"stream present"):
            cut_model.execute(updated,{"action":"clip-mix","track":"one","id":"outgoing","stream":2},assets)
        updated = cut_model.execute(updated,{"action":"mix-settings","master_gain_db":-3,"normalize_lufs":-18,
                                              "duck_music":False,"music_start":1,"music_end":2},assets)
        self.assertEqual(updated["normalize_lufs"],-18)
        with self.assertRaises(ValueError):
            cut_model.execute(updated,{"action":"mix-settings","music_end":.5},assets)

    def test_stream_roles_and_mixed_fallback(self):
        asset = {"id":"obs","kind":"video","media":{"duration":5,"audio_streams":3,"audio_tracks":[
            {"ordinal":0,"title":"OBS mix"},{"ordinal":1,"title":"Microphone"},{"ordinal":2,"title":"Desktop Audio"}]}}
        cut = {"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[
            {"id":"scene","asset":"obs","in":30,"out":90,"at":0}]}]}
        self.assertEqual(core.audio_track(asset,"analysis"),1)
        tracks = draft_audio.embedded_tracks({"assets":[asset]},cut,{"microphone"})
        self.assertEqual([(track["role"],track["clips"][0]["stream"]) for track in tracks],[("desktop",2)])
        asset["media"]["audio_tracks"]=[]
        self.assertEqual(draft_audio.embedded_tracks({"assets":[asset]},cut,set()),[])
        asset["media"]["audio_streams"]=1
        self.assertEqual(draft_audio.embedded_tracks({"assets":[asset]},cut,set())[0]["role"],"mixed")

    def test_speech_labels_pause_and_safe_split(self):
        cues=commentary.speech_intervals([
            {"text":"Because the belt is reversed","start":.2,"end":1.7},
            {"text":"Oh no","start":3,"end":3.8},{"text":"invalid","start":5,"end":float("inf")}])
        self.assertEqual([cue["label"] for cue in cues],["possible explanation","possible reaction"])
        self.assertEqual(cues[1]["pause_before"],1.3)
        assets={"obs":{"kind":"video","media":{"duration":5}}}
        cut=cut_model.from_episode({"segments":[{"asset_id":"obs","timeline_start":0,"start":0,
                                                  "end":4,"speech":cues}]},assets,30)
        result=cut_model.execute(cut,{"action":"speech-split","track":"picture","id":"picture-1",
                                      "new_id":"right","at":39},assets)
        self.assertEqual(result["tracks"][0]["clips"][0]["out"],51)

    def test_voice_take_choice_and_placement_undo(self):
        project = {"id":"fixture","voice_blocks":[{"id":"vo-01","recording":"a.wav","duration":1,
                  "takes":[{"id":"second","recording":"b.wav","duration":2}]}]}
        with patch.object(core,"project",return_value=project),patch.object(core,"save_project"),patch(
                "studio.project_admin.idle"),patch("studio.media.voice_file",return_value=Path("b.wav")):
            block = server.edit_voice_take("fixture","vo-01",{"action":"select","id":"second"})
            self.assertEqual(block["recording"],"b.wav")
            server.edit_voice_take("fixture","vo-01",{"action":"place","at":1.25})
            self.assertEqual(block["timeline_at"],1.25)
            server.edit_voice_take("fixture","vo-01",{"action":"undo"})
            self.assertIsNone(block["timeline_at"])
            server.edit_voice_take("fixture","vo-01",{"action":"undo"})
            self.assertEqual(block["recording"],"a.wav")
            self.assertEqual(block["takes"][0]["recording"],"b.wav")

    @skipUnless(core.FFMPEG.is_file() and core.FFPROBE.is_file(),"FFmpeg runtime required")
    def test_export_stream_gain_duck_and_normalization(self):
        with TemporaryDirectory() as temporary:
            folder=Path(temporary)
            base=folder/"obs.mkv"
            music=folder/"bed.wav"
            for cmd in (
                ["-f","lavfi","-i","testsrc2=s=320x180:r=30","-f","lavfi","-i","sine=f=230:r=48000",
                 "-f","lavfi","-i","sine=f=440:r=48000","-map","0:v","-map","1:a","-map","2:a",
                 "-t","3","-c:v","libx264","-c:a","pcm_s16le",base],
                ["-f","lavfi","-i","sine=f=870:r=48000","-t","3",music]):
                result=core.run_capture([core.FFMPEG,"-v","error",*cmd],timeout=20)
                self.assertEqual(result.returncode,0,result.stderr)
            assets={"obs":{"kind":"video","path":str(base),"media":core.probe(base)},
                    "music":{"kind":"audio","path":str(music),"media":core.probe(music)}}
            cut={"fps":30,"tracks":[
                {"id":"p","kind":"picture","clips":[{"id":"p","asset":"obs","in":0,"out":90,"at":0,
                 "animate_zoom":True,"zoom":125,"dip":True,"caption":"Text","caption_position":"top","caption_style":"amber"}]},
                {"id":"m","kind":"audio","role":"microphone","clips":[{"id":"a","asset":"obs","stream":1,
                 "gain_db":6,"in":0,"out":30,"at":30}]},
                {"id":"b","kind":"audio","role":"music","clips":[{"id":"b","asset":"music","in":0,"out":90,"at":0}]}]}
            def render_draft(settings,label):
                dest=folder/label
                report=cut_playback.render(settings,assets,dest,preview=True,audio_allowed=True,
                                           progress=lambda *_:None,stopped=lambda:False)
                self.assertTrue(report["full_decode_passed"])
                self.assertEqual(report["timeline_frames"],90)
                return dest/"review.mp4",report
            def amplitude(path,frequency,start):
                raw=subprocess.check_output([str(core.FFMPEG),"-v","error","-ss",str(start),"-i",str(path),
                                             "-t","0.25","-vn","-ar","8000","-ac","1","-f","s16le","-"])
                samples=array("h",raw)
                angle=2*math.pi*frequency/8000
                real=sum(value*math.cos(angle*i) for i,value in enumerate(samples))
                imag=sum(value*math.sin(angle*i) for i,value in enumerate(samples))
                return math.hypot(real,imag)/len(samples)
            dry,dry_qa=render_draft({**cut,"duck_music":False},"dry")
            ducked,ducked_qa=render_draft(cut,"ducked")
            self.assertTrue(ducked_qa["audio_mix"]["commentary_bus"])
            self.assertGreater(amplitude(dry,440,1.4),amplitude(dry,230,1.4)*30)
            self.assertLess(amplitude(ducked,870,1.4),amplitude(dry,870,1.4)*.8)
            self.assertAlmostEqual(amplitude(ducked,870,.4),amplitude(dry,870,.4),delta=50)
            leveled,level_qa=render_draft({**cut,"normalize_lufs":-18,"master_gain_db":-3},"master")
            self.assertAlmostEqual(level_qa["audio_mix"]["integrated_lufs"],-21,delta=1.5)
            self.assertLess(level_qa["audio_mix"]["true_peak_dbtp"],0)
            self.assertIn("line:12%",(leveled.parent/"captions.vtt").read_text(encoding="utf8"))
            approved = {"id":"approved","path":str(music),"title":"Fixture tone",
                        "license":"Fixture permission","attribution":"Fixture tone"}
            with patch("studio.music.choose",return_value=approved):
                dest=folder/"approved"
                licensed_cut={**cut,"music_start":.6,"music_end":2.4,"tracks":cut["tracks"][:2]}
                qa=cut_playback.render(licensed_cut,assets,dest,preview=True,audio_allowed=True,
                                       music_project={"music_enabled":True,"music_gain":.2},
                                       progress=lambda *_:None,stopped=lambda:False)
            self.assertTrue(qa["full_decode_passed"])
            self.assertEqual(qa["music_credit"],"Fixture tone")
            output=dest/"review.mp4"
            self.assertGreater(amplitude(output,870,.95),amplitude(output,870,.1)*3)
            self.assertLess(amplitude(output,870,2.65),amplitude(output,870,2.05)*.3)
