from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from studio import contextual_events as context, core, cut_drafts, cut_playback, editorial, jobs


def fixture(folder=None, *, clocks=True):
    assets = []
    for key, day in (("finish",3),("build",2),("plan",1)):
        assets.append({"id":key,"kind":"video","path":str(Path(folder or ".")/f"{key}.mp4"),
                       "name":key,"media":{"duration":4},
                       "recording_start_local":f"2026-01-{day:02d}T10:00:00" if clocks else None})
    starts = {"plan":.25,"build":.5,"finish":.75}
    clips = [{"id":key,"asset_id":key,"start":starts[key],"end":starts[key]+1,"label":label,
              "confidence":.72,"score":.72,"evidence":[],"format":"episode",
              "marker":{"label":label}}
             for key,label in (("plan","Plan refinery"),("build","Build refinery"),("finish","Completed refinery"))]
    return {"id":"0123456789ab","series_id":"fixture","assets":assets,"ollama_preflight":{"available":False}}, clips


def review(data, clips, action, first=None, second=None, **extra):
    request = {"revision":context.link_history(data)["revision"],"action":action,
               "from":first,"to":second,"subject":"refinery",**extra}
    data["event_link_history"] = context.edit_links(data,clips,request)


def plan_for(data, clips):
    with patch.object(core,"profile_for",return_value={"name":"Fixture"}), patch.object(
            core,"accepted_preferences",return_value={"learned_thumbnail_words":None,"learned_music_gain":None}):
        return editorial.plan_episode(data,clips,lambda:False,connected_draft=True)


class CrossRecordingTests(TestCase):
    def test_subject_and_clock_suggest_without_verifying(self):
        data, clips = fixture()
        clips[1]["marker"] = None
        clips[1]["evidence"] = ["Transcript: We build the refinery"]
        clips[2]["marker"] = None
        clips[2]["requires_visual_review"] = True
        clips[2]["temporal_leads"] = [{"id":"lead","selection":"outcome_to_review","subject":"refinery","at":1}]
        graph = context.relationships(clips, data["assets"])
        self.assertEqual(graph["edges"],[])
        matches = {(edge["from"],edge["to"]):edge for edge in graph["cross_recording"]["suggested"]}
        self.assertEqual(set(matches),{("plan","build"),("build","finish"),("plan","finish")})
        self.assertIn("commentary",matches["plan","build"]["basis"])
        self.assertIn("visual suggestion",matches["build","finish"]["basis"])
        self.assertGreater(matches["build","finish"]["gap_seconds"],86000)
        with self.assertRaisesRegex(ValueError,"Confirm two"):
            plan_for(data,clips)
        review(data,clips,"confirm","plan","build")
        review(data,clips,"confirm","build","finish")
        draft = plan_for(data,clips)
        self.assertTrue(draft["segments"][-1]["requires_visual_review"])
        self.assertFalse(draft["segments"][-1].get("narration"))

    def test_correction_rejection_and_undo_with_stale_revision(self):
        data, clips = fixture()
        alternative = {**clips[1],"id":"alternate","start":2,"end":3,
                       "marker":{"label":"Build condenser"}}
        clips += [alternative]
        review(data,clips,"correct","plan","build",new_from="plan",new_to="alternate")
        view = context.relationships(clips,data["assets"],context.link_history(data))["cross_recording"]
        self.assertEqual([edge["to"] for edge in view["verified"]],["alternate"])
        self.assertIn("build",[edge["to"] for edge in view["rejected"]])
        with self.assertRaisesRegex(ValueError,"changed"):
            context.edit_links(data,clips,{"revision":0,"action":"undo"})
        review(data,clips,"undo")
        review(data,clips,"reject","plan","build")
        view = context.relationships(clips,data["assets"],context.link_history(data))["cross_recording"]
        self.assertFalse(view["verified"])
        self.assertEqual(view["rejected"][0]["to"],"build")
        review(data,clips,"undo")
        self.assertEqual(context.link_history(data)["edits"],[])

    def test_reviewed_arc_tolerates_a_floating_point_boundary(self):
        data, clips = fixture()
        for row in clips:
            row["start"],row["end"] = 1,1.1
        review(data,clips,"confirm","plan","build")
        review(data,clips,"confirm","build","finish")
        graph = context.relationships(clips,data["assets"],context.link_history(data))
        self.assertEqual(context.reserve_arc(clips,graph,.3)[1],("plan","build","finish"))
        self.assertEqual(context.reserve_arc(clips,graph,.29)[1],())

    def test_timestamps_prevent_reversed_link_and_missing_clock_uses_review_order(self):
        data, clips = fixture(clocks=False)
        review(data,clips,"confirm","plan","build")
        review(data,clips,"confirm","build","finish")
        plan = plan_for(data,clips)
        self.assertEqual([(row["asset_id"],row["start"],row["timeline_start"]) for row in plan["segments"]],
                         [("plan",.25,0),("build",.5,1),("finish",.75,2)])
        self.assertEqual(plan["event_context"]["selected_links"],2)
        self.assertEqual(plan["event_context"]["edges"][0]["clock"],"creator-confirmed order")
        data["assets"][2]["recording_start_local"]="2026-01-05T10:00:00"
        data["assets"][1]["recording_start_local"]="2026-01-02T10:00:00"
        with self.assertRaisesRegex(ValueError,"Confirm two"):
            plan_for(data,clips)

    @skipUnless(core.FFMPEG.is_file() and core.FFPROBE.is_file(),"FFmpeg runtime required")
    def test_three_source_edit_undo_and_export(self):
        with TemporaryDirectory() as location:
            folder=Path(location)
            data,clips=fixture(folder)
            for asset,color in zip(data["assets"],("blue","lime","red")):
                result=core.run_capture([core.FFMPEG,"-v","error","-f","lavfi","-i",
                                         f"color={color}:size=160x90:rate=30","-t","4","-c:v","libx264",asset["path"]],timeout=20)
                self.assertEqual(result.returncode,0,result.stderr)
            review(data,clips,"confirm","plan","build")
            review(data,clips,"confirm","build","finish")
            core.atomic_json(folder/"Analysis"/"candidates.json",clips)
            with patch.object(core,"PROJECTS",folder), patch.object(core,"project_path",return_value=folder), patch.object(core,"project",return_value=data), patch.object(
                    jobs,"list_jobs",return_value=[]),patch.object(core,"profile_for",return_value={"name":"Fixture"}),patch.object(
                    core,"accepted_preferences",return_value={"learned_thumbnail_words":None,"learned_music_gain":None}):
                key=data["id"]
                blank=cut_drafts.update(key,"episode",{"action":"initialize","revision":None,"blank":True})
                with self.assertRaises(cut_drafts.DraftConflict):
                    cut_drafts.update(key,"episode",{"action":"apply-connected-events","revision":blank["revision"],"link_revision":1})
                edited=cut_drafts.update(key,"episode",{"action":"apply-connected-events","revision":blank["revision"],"link_revision":2})
                undo=cut_drafts.update(key,"episode",{"action":"undo","revision":edited["revision"]})
                self.assertEqual(undo["cut"],blank["cut"])
                redo=cut_drafts.update(key,"episode",{"action":"redo","revision":undo["revision"]})
                self.assertEqual(redo["cut"],edited["cut"])
            picture=edited["cut"]["tracks"][0]["clips"]
            self.assertEqual([(row["asset"],row["in"],row["at"]) for row in picture],
                             [("plan",8,0),("build",15,30),("finish",22,60)])
            assets={asset["id"]:asset for asset in data["assets"]}
            qa=cut_playback.render(edited["cut"],assets,folder/"render",preview=True,audio_allowed=False,
                                   progress=lambda *_:None,stopped=lambda:False)
            self.assertTrue(qa["full_decode_passed"])
            self.assertEqual(qa["timeline_frames"],90)
            import subprocess
            output=next((folder/"render").rglob("*.mp4"))
            for time, channel in ((.25,0),(1.25,1),(2.25,2)):
                rgb=subprocess.check_output([str(core.FFMPEG),"-v","error","-ss",str(time),"-i",str(output),
                                             "-frames:v","1","-vf","scale=2:2","-f","rawvideo","-pix_fmt","rgb24","-"])
                self.assertEqual(max(range(3),key=lambda channel:rgb[channel]),channel)

