from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from studio import core, cut_drafts, cut_model, cut_playback, draft_audio, editorial, editorial_knowledge as knowledge
from studio import style_learning


def add(data, **payload):
    return knowledge.modify(data,{"revision":data["revision"],"action":"add","content_types":["tutorial"],**payload})


def status(data, value):
    return knowledge.modify(data,{"revision":data["revision"],"action":"status","id":data["entries"][-1]["id"],"status":value})


class EditorialLearningTests(TestCase):
    def test_persistence_scope_freshness_and_review_undo(self):
        with TemporaryDirectory() as location,patch.object(core,"DATA",Path(location)):
            data=knowledge.read()
            for editor in ("Pat","Dee"):
                data=knowledge.write(knowledge.modify(data,{"revision":data["revision"],"action":"editor","name":editor}))
            data=knowledge.write(add(data,field="shot_seconds",value=6,editor="Pat",context="inventory"))
            self.assertEqual(knowledge.select(knowledge.read(),"tutorial","inventory",["Pat"]),[])
            data=knowledge.write(status(data,"approved"))
            data=knowledge.write(add(data,field="shot_seconds",value=12,editor="Dee",context="inventory"))
            data=knowledge.write(status(data,"approved"))
            self.assertEqual(knowledge.select(data,"tutorial","inventory",["Pat"])[0]["value"],6)
            self.assertEqual(knowledge.select(data,"tutorial","inventory",["Dee"])[0]["value"],12)
            self.assertFalse(knowledge.select(data,"tutorial","inventory",["Pat","Dee"]))
            self.assertFalse(knowledge.select(data,"gameplay","inventory",["Pat"]))
            self.assertFalse(knowledge.select(data,"tutorial","cooking",["Pat"]))
            with self.assertRaisesRegex(ValueError,"changed"):
                knowledge.modify(data,{"revision":0,"action":"undo"})
            revised=knowledge.write(knowledge.modify(data,{"revision":data["revision"],"action":"correct",
                                           "id":data["entries"][-1]["id"],"value":11}))
            self.assertEqual(revised["entries"][-1]["status"],"suggested")
            restored=knowledge.write(knowledge.modify(revised,{"revision":revised["revision"],"action":"undo",
                                             "id":revised["entries"][-1]["id"]}))
            self.assertEqual(restored["entries"][-1]["value"],12)
            self.assertEqual(len(knowledge.search(restored,"inventory","Dee","approved")),1)

    def test_plan_uses_approved_knowledge_for_relevant_content(self):
        with TemporaryDirectory() as location,patch.object(core,"DATA",Path(location)):
            state=knowledge.write(add(knowledge.read(),field="shot_seconds",value=6,context="inventory"))
            state=knowledge.write(status(state,"approved"))
            state=knowledge.write(add(state,field="duck_music",value=False))
            state=knowledge.write(status(state,"approved"))
            state=knowledge.write(add(state,field="technique",value="jump_cut"))
            knowledge.write(status(state,"disabled"))
            asset={"id":"video","kind":"video","path":"synthetic.mp4","media":{"duration":40}}
            data={"id":"fixture","series_id":"fixture","assets":[asset],"ollama_preflight":{"available":False},
                  "editorial_options":{"objective":"Tutorial explaining inventory"}}
            candidates=[{"id":"a","asset_id":"video","start":0,"end":30,"label":"Build inventory",
                         "confidence":.7,"evidence":[],"marker":{"label":"Build inventory","offset":15}}]
            with patch.object(core,"profile_for",return_value={"name":"Fixture"}),patch.object(core,"accepted_preferences",
                    return_value={"learned_thumbnail_words":None,"learned_music_gain":None}):
                plan=editorial.plan_episode(data,candidates,lambda:False)
                other=editorial.plan_episode({**data,"editorial_options":{"objective":"Gameplay highlights"}},candidates,lambda:False)
            self.assertEqual(plan["duration"],6)
            self.assertEqual(other["duration"],30)
            self.assertEqual(plan["editorial_decisions"][0]["technique"],"straight_cut")
            self.assertFalse(cut_model.from_episode(plan,{"video":asset},30)["duck_music"])

    def test_reference_maps_source_ranges_and_reports_no_inferred_intent(self):
        assets=[{"id":"ref","kind":"video","media":{"duration":12}}]
        edl="001  R001 V C 00:00:01:00 00:00:04:00 01:00:00:00 01:00:03:00"
        read=style_learning.import_timeline({"assets":assets},{"format":"edl","fps":30,"reels":{"R001":"ref"},"edl":edl})
        self.assertEqual(read["shots"][0]["source_start"],1)
        self.assertEqual(read["intent"],"unknown")
        self.assertIsNone(read["audio"])
        self.assertEqual(style_learning.windows(400),[(0,30),(185,30),(370,30)])

    def test_embedded_stream_stops_at_its_own_duration(self):
        video={"id":"v","kind":"video","media":{"audio_streams":1,"duration":5,
               "audio_tracks":[{"ordinal":0,"title":"Mic","duration":1.75}]}}
        cut={"fps":30,"tracks":[{"id":"p","kind":"picture","clips":[
            {"id":"clip","asset":"v","at":0,"in":30,"out":90}]}]}
        tracks=draft_audio.embedded_tracks({"assets":[video]},cut,set())
        self.assertEqual(tracks[0]["clips"][0]["out"],52)

    def test_experiment_review_uses_undo_and_captures_correction(self):
        with TemporaryDirectory() as location:
            folder=Path(location)
            asset={"id":"video","kind":"video","media":{"duration":20}}
            with patch.object(core,"PROJECTS",folder),patch.object(core,"project_path",return_value=folder),patch.object(
                    core,"project",return_value={"assets":[asset]}):
                def save(previous,action,**data):
                    return cut_drafts.update("fixture","episode",{"revision":previous and previous["revision"],
                                                                   "action":action,**data})
                state=save(None,"initialize",blank=True)
                state=save(state,"edit",command={"action":"insert","track":"picture","id":"clip","asset":"video",
                                                "at":0,"in":0,"out":90})
                state=save(state,"edit",command={"action":"caption","track":"picture","id":"clip","text":"Introduction"})
                self.assertEqual(state["changes"][-1]["after"]["caption"],"Introduction")
                saved=state["cut"]
                state=save(state,"experiment-create",treatment="readable-captions")
                self.assertEqual(state["cut"],saved)
                self.assertEqual(state["experiment"]["cut"]["tracks"][0]["clips"][0]["caption_position"],"top")
                rejected=save(state,"experiment-reject",experiment=state["experiment"]["id"])
                self.assertEqual(rejected["cut"],saved)
                state=save(rejected,"experiment-create",treatment="readable-captions")
                accepted=save(state,"experiment-accept",experiment=state["experiment"]["id"])
                self.assertNotEqual(accepted["cut"],saved)
                self.assertEqual(save(accepted,"undo")["cut"],saved)

    def test_narration_fits_only_within_bounded_pitch_preserving_range(self):
        project={"id":"fixture","voice_blocks":[{"id":"v","recording":"voice.wav","candidate_id":"shot"}]}
        cut={"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[
            {"id":"p","asset":"video","candidate_id":"shot","in":0,"out":66,"at":0}]}]}
        with patch.object(core,"project_path",return_value=Path("fixture")),patch(
                "studio.media.voice_file",return_value=Path("voice.wav")),patch.object(
                core,"file_metadata",return_value={"duration":2.15,"audio_streams":1}):
            assets,tracks,warnings=draft_audio.creator_narration(project,cut)
        voice=tracks[0]["clips"][0]
        self.assertGreater(voice["voice_tempo"],1)
        self.assertEqual(cut_model._bounds(voice)[1],66)
        self.assertIn("pitch-preserving",warnings[0])
        cut_model.validate({"fps":30,"tracks":tracks},assets)

    @skipUnless(core.FFMPEG.is_file() and core.FFPROBE.is_file(),"FFmpeg runtime required")
    def test_dissolve_exports_with_correct_duration_and_blended_frame(self):
        with TemporaryDirectory() as location:
            folder=Path(location)
            assets={}
            for color in ("red","blue"):
                path=folder/(color+".mp4")
                result=core.run_capture([core.FFMPEG,"-v","error","-f","lavfi","-i",f"color={color}:s=160x90:r=30",
                                         "-t","3","-c:v","libx264",path],timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                assets[color]={"kind":"video","path":str(path),"media":{"duration":3}}
            cut={"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[
                {"id":"red","asset":"red","at":0,"in":0,"out":30},
                {"id":"blue","asset":"blue","at":30,"in":0,"out":30,"dissolve":16}]}]}
            output=folder/"output"
            report=cut_playback.render(cut,assets,output,preview=True,audio_allowed=False,
                                       progress=lambda *_:None,stopped=lambda:False)
            self.assertTrue(report["full_decode_passed"])
            self.assertEqual(report["timeline_frames"],60)
            result=subprocess.check_output([str(core.FFMPEG),"-v","error","-ss","1.26","-i",str(output/"review.mp4"),
                                            "-frames:v","1","-vf","scale=2:2","-pix_fmt","rgb24","-f","rawvideo","-"])
            self.assertGreater(result[0],55)
            self.assertGreater(result[2],55)
            reference=output/"review.mp4"
            observed=style_learning.video_observations({"path":str(reference),
                "media":{"duration":2,"size":reference.stat().st_size}},lambda *_:None,lambda:False)
            self.assertEqual(observed["sampled_seconds"],2)
            self.assertEqual(observed["evidence"],"estimated scene changes")
