import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from studio import cut_drafts, cut_model

ASSETS = {
    "picture":{"id":"picture","kind":"video","media":{"duration":20}},
    "mic":{"id":"mic","kind":"audio","media":{"duration":20,"audio_streams":1}},
}
EPISODE = {"segments":[{"asset_id":"picture","start":1,"end":5,"timeline_start":0}]}


class CutModelTests(TestCase):
    def test_multitrack_split_ripple_and_overlap(self):
        cut = cut_model.from_episode(EPISODE,ASSETS,30)
        cut = cut_model.execute(cut,{"action":"add-track","track":"voice","kind":"audio"},ASSETS)
        cut = cut_model.execute(cut,{"action":"insert","track":"voice","id":"take","asset":"mic",
                                     "in":10,"out":120,"at":0},ASSETS)
        split = cut_model.execute(cut,{"action":"split","track":"picture","id":"picture-1",
                                       "new_id":"picture-2","at":45},ASSETS)
        self.assertEqual(split["tracks"][0]["clips"][1]["in"],75)
        with self.assertRaisesRegex(ValueError,"overlap"):
            cut_model.execute(split,{"action":"move","track":"picture","id":"picture-2","at":44},ASSETS)
        ripple = cut_model.execute(split,{"action":"ripple-delete","track":"picture","id":"picture-1"},ASSETS)
        self.assertEqual(ripple["tracks"][0]["clips"][0]["at"],0)
        self.assertEqual(ripple["tracks"][1],cut["tracks"][1])
        self.assertEqual(len(cut["tracks"][0]["clips"]),1)

    def test_draft_review_counts_picture_gaps_and_audio_separately(self):
        cut = cut_model.from_episode(EPISODE,ASSETS,30)
        cut = cut_model.execute(cut,{"action":"move","track":"picture","id":"picture-1","at":15},ASSETS)
        cut = cut_model.execute(cut,{"action":"add-track","track":"voice","kind":"audio"},ASSETS)
        cut = cut_model.execute(cut,{"action":"insert","track":"voice","id":"take","asset":"mic",
                                     "in":0,"out":150,"at":0},ASSETS)
        review = cut_model.draft_review(cut)
        self.assertEqual(review["picture_gaps"],[[0,15],[135,150]])
        self.assertEqual(review["active_audio_clips"],1)
        self.assertFalse(review["render_ready"])

    def test_locked_tracks_and_asset_limits(self):
        cut = cut_model.from_episode(EPISODE,ASSETS,30)
        locked = cut_model.execute(cut,{"action":"lock","track":"picture","value":True},ASSETS)
        with self.assertRaisesRegex(ValueError,"Unlock"):
            cut_model.execute(locked,{"action":"remove","track":"picture","id":"picture-1"},ASSETS)
        with self.assertRaisesRegex(ValueError,"beyond"):
            cut_model.execute(cut,{"action":"trim","track":"picture","id":"picture-1","out":999},ASSETS)


class DraftRecoveryTests(TestCase):
    def test_persist_reload_undo_redo_and_recover_without_touching_plan(self):
        with TemporaryDirectory() as folder:
            workspace = Path(folder)
            root = workspace/"series"/"Episodes"/"fixture"
            (root/"Analysis").mkdir(parents=True)
            plan = root/"Analysis"/"plan.json"
            plan.write_text(json.dumps(EPISODE),encoding="utf8")
            original = plan.read_bytes()
            with (patch("studio.core.PROJECTS",workspace),
                  patch("studio.core.project_path",return_value=root),
                  patch("studio.core.project",return_value={"assets":list(ASSETS.values())})):
                def update(kind, action, revision=None, **values):
                    return cut_drafts.update("fixture",kind,dict(action=action,revision=revision,**values))
                initial = update("episode","initialize")
                self.assertEqual(cut_drafts.load("fixture","episode"),initial)
                move = {"action":"move","track":"picture","id":"picture-1","at":15}
                edited = update("episode","edit",initial["revision"],command=move)
                with self.assertRaises(cut_drafts.DraftConflict):
                    update("episode","undo",initial["revision"])
                undone = update("episode","undo",edited["revision"])
                self.assertTrue(undone["can_redo"])
                redone = update("episode","redo",undone["revision"])
                self.assertEqual(redone["cut"],edited["cut"])
                (root/"TimelineDrafts"/"episode.json").write_text("broken JSON",encoding="utf8")
                recovered = cut_drafts.load("fixture","episode")
                self.assertTrue(recovered["recovered"])
                self.assertEqual(recovered["cut"],undone["cut"])
                (root/"Analysis"/"candidates.json").write_text(json.dumps([
                    {"id":"short-candidate","format":"short","asset_id":"picture","start":4,"end":8}
                ]),encoding="utf8")
                with self.assertRaisesRegex(ValueError,"available Shorts candidate"):
                    update("short","initialize",candidate_id="missing")
                short = update("short","initialize",candidate_id="short-candidate")
                self.assertEqual(short["cut"]["tracks"][0]["clips"][0]["in"],120)
                self.assertEqual(recovered["cut"],undone["cut"])
                self.assertEqual(plan.read_bytes(),original)
