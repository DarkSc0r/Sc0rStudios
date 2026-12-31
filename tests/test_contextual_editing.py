from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless
from unittest.mock import patch

from studio import contextual_events,core,cut_model,cut_playback,draft_production,footage_intel


def scene(key,start,label,*,source="video",review=False):
    return {"id":key,"asset_id":source,"start":start,"end":start+8,"label":label,
            "marker":{"label":label},"requires_visual_review":review,"confidence":.61}


class ContextualTests(TestCase):
    def test_problem_to_action_requires_shared_subject(self):
        bug=scene("bug",1,"Inventory error")
        action=scene("action",12,"Configure inventory")
        foreign=scene("foreign",24,"Configure inventory",source="elsewhere")
        uncertain=scene("uncertain",35,"Configure inventory",review=True)
        graph=contextual_events.relationships([bug,action,foreign,uncertain])
        self.assertEqual([(link["from"],link["to"]) for link in graph["edges"]],[("bug","action")])

    def test_unconnected_visual_ranges_are_not_used_as_filler(self):
        anchor=scene("anchor",1,"Inventory error")
        candidates=[anchor,*[dict(scene(str(index),index*30+20,"Visual"),marker=None,visual_context=True) for index in range(3)]]
        kept,held=contextual_events.constrain(candidates,{"edges":[]})
        self.assertEqual(len(kept),2)
        self.assertEqual(held,["1","2"])

    def test_reserved_arc_survives_budget_and_hook_placement(self):
        rows = [scene("generic", 60, "Scenery"), scene("goal", 5, "Plan inventory"),
                dict(scene("work", 20, "Built inventory"), format="short"),
                scene("result", 35, "Completed inventory")]
        for row in rows:
            row["evidence"] = []
        ranked, ids = contextual_events.reserve_arc(rows, contextual_events.relationships(rows), 24)
        self.assertEqual(ids, ("goal", "work", "result"))
        data = {"assets": [{"id": "video", "path": "fixture.mp4"}]}
        with patch.object(core, "episode_target_seconds", return_value=24):
            plan = core.create_plan(data, ranked)
        draft_production.place_hook(plan, ranked, protected=ids)
        self.assertEqual(tuple(row["candidate_id"] for row in plan["segments"]), ids)
        self.assertEqual(plan["duration"], 24)
        self.assertEqual(contextual_events.reserve_arc(rows, contextual_events.relationships(rows), 23)[1], ())

    def test_two_links_with_different_subjects_do_not_make_an_arc(self):
        rows = [scene("goal", 5, "Plan inventory"),
                scene("work", 20, "Build inventory refinery"),
                scene("result", 35, "Completed refinery")]
        graph = contextual_events.relationships(rows)
        self.assertEqual(len(graph["edges"]), 2)
        self.assertEqual(contextual_events.reserve_arc(rows, graph, 30)[1], ())

    def test_creator_phase_wins_and_visual_suggestion_does_not_confirm_a_result(self):
        human = dict(scene("human", 1, "Plan inventory"), human_annotation="a",
                     review_phase="payoff", review_story="inventory")
        lead = dict(scene("lead", 12, "Unknown", review=True), marker=None)
        suggestion = {"id":"visual","at":16,"subject":"inventory","kind":"operation",
                      "selection":"outcome_to_review"}
        footage_intel.record_temporal_lead(lead,suggestion)
        footage_intel.record_temporal_lead(lead,suggestion)
        self.assertEqual(contextual_events.describe(human)["role"], "result")
        graph = contextual_events.relationships([human,lead])
        self.assertEqual(graph["nodes"][1]["visual_leads"],[suggestion])
        self.assertFalse(graph["nodes"][1]["verified"])
        self.assertFalse(graph["edges"])

    def test_speed_ripples_later_picture_and_uses_source_frames(self):
        assets={"video":{"kind":"video","media":{"duration":25}}}
        original={"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[
            {"id":"first","asset":"video","at":0,"in":0,"out":145},
            {"id":"second","asset":"video","at":145,"in":300,"out":450}]}]}
        edited=cut_model.execute(original,{"action":"picture-treatment","track":"picture",
                                 "id":"first","rate":4,"zoom":125,"callout":"Progress"},assets)
        spans,frames=cut_playback.picture_spans(edited)
        self.assertEqual((frames,spans[0]["source_frames"],spans[1]["start"]),(187,145,37))
        self.assertEqual(original["tracks"][0]["clips"][1]["at"],145)
        self.assertEqual(spans[0]["callout"],"Progress")

    @skipUnless(core.FFMPEG.is_file() and core.FFPROBE.is_file(),"FFmpeg runtime required")
    def test_real_treatment_render_preserves_frame_count(self):
        with TemporaryDirectory() as location:
            folder=Path(location)
            source=folder/"source.mp4"
            capture=core.run_capture([core.FFMPEG,"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=30",
                                      "-t","5","-c:v","libx264","-y",source],timeout=30)
            self.assertEqual(capture.returncode,0,capture.stderr)
            assets={"video":{"kind":"video","path":str(source),"name":"Source","media":{"duration":5}}}
            cut={"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[
                {"id":"shot","asset":"video","at":0,"in":0,"out":145,"rate":2,"zoom":125,"callout":"Progress 100%"}]}]}
            qa=cut_playback.render(cut,assets,folder/"out",preview=True,audio_allowed=False,
                                   progress=lambda *_:None,stopped=lambda:False)
            self.assertEqual(qa["timeline_frames"],73)
            self.assertTrue(qa["full_decode_passed"])
