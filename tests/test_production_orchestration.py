from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import core, cut_drafts, jobs


class ProductionOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.enterContext(patch.multiple(core, DATA=root, PROJECTS=root / "Series", DB=root / "studio.sqlite3"))
        core.init()
        self.project = core.create_project("ftb_neotech_hardcore", "Orchestration fixture")

    def wait(self, job_id):
        for _ in range(300):
            result = jobs.get(job_id)
            if result["state"] not in jobs.ACTIVE:
                if job_id not in jobs._running:
                    return result
            time.sleep(.01)
        self.fail("Production fixture did not reach a terminal state")

    def test_workflow_modes_have_distinct_stage_boundaries(self):
        self.assertEqual(jobs._stage_sequence("produce", {"workflow_mode": "automatic"})[-4:],
                         ["shorts", "subtitles", "qa", "publishing"])
        self.assertEqual(jobs._stage_sequence("produce", {"workflow_mode": "collaborative"}),
                         ["transcribe", "analyze", "plan", "rough", "thumbnails", "publishing"])
        self.assertEqual(jobs._stage_sequence("produce", {"workflow_mode": "manual_assist"}),
                         ["transcribe", "analyze", "plan"])

    def test_stage_rerun_checks_prerequisite_and_records_attempt_history(self):
        project_id = self.project["id"]
        root = core.project_path(project_id)
        with self.assertRaisesRegex(ValueError, "episode plan"):
            jobs.create(project_id, "stage", {"stage": "thumbnails"})
        (root / "Analysis").mkdir(parents=True, exist_ok=True)
        (root / "Analysis" / "plan.json").write_text(json.dumps({"segments": []}), encoding="utf8")
        calls = 0

        def run(stage, project, progress, cancel):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise TimeoutError("fixture transient timeout")
            progress(1, "Fixture stage complete")

        with patch.object(jobs, "_stage", side_effect=run), \
                patch.object(jobs.resources, "can_start_heavy", return_value=(True, "")):
            queued = jobs.create(project_id, "stage", {"stage": "thumbnails"})
            result = self.wait(queued["id"])
        self.assertEqual(result["state"], "complete")
        self.assertEqual([row["state"] for row in result["stage_history"]], ["failed", "complete"])
        self.assertEqual([row["attempt"] for row in result["stage_history"]], [1, 2])
        self.assertEqual(result["stage_history"][-1]["stage"], "thumbnails")
        self.assertEqual(jobs.get(queued["id"])["estimated_remaining_seconds"], 0)

    def test_completed_stage_timings_feed_later_estimate(self):
        project_id = self.project["id"]
        root = core.project_path(project_id)
        (root / "Analysis").mkdir(parents=True, exist_ok=True)
        (root / "Analysis" / "plan.json").write_text("{}", encoding="utf8")

        def run(stage, project, progress, cancel):
            progress(1, "Fixture stage complete")

        with patch.object(jobs, "_stage", side_effect=run), \
                patch.object(jobs.resources, "can_start_heavy", return_value=(True, "")):
            first = jobs.create(project_id, "stage", {"stage": "thumbnails"})
            self.assertEqual(self.wait(first["id"])["state"], "complete")
            job_id = "queued-estimate"
            stamp = core.now()
            with jobs._connect() as db:
                db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (job_id, project_id, "stage", "queued", "waiting", 0, "Queued",
                            0, None, stamp, stamp))
                db.execute("INSERT INTO job_payloads VALUES(?,?)",
                           (job_id, json.dumps({"stage": "thumbnails"})))
            estimate = jobs.get(job_id)
        self.assertEqual(estimate["estimate_note"], "Based on measured stage durations")
        self.assertIsInstance(estimate["estimated_remaining_seconds"], int)

    def test_stage_history_survives_normal_database_reopen(self):
        project_id = self.project["id"]
        root = core.project_path(project_id)
        (root / "Analysis").mkdir(parents=True, exist_ok=True)
        (root / "Analysis" / "plan.json").write_text("{}", encoding="utf8")
        with patch.object(jobs, "_stage", return_value=None), \
                patch.object(jobs.resources, "can_start_heavy", return_value=(True, "")):
            queued = jobs.create(project_id, "stage", {"stage": "thumbnails"})
            self.assertEqual(self.wait(queued["id"])["state"], "complete")
        core.init(recover_jobs=False)
        reopened = jobs.get(queued["id"])
        self.assertEqual(reopened["stage_history"][0]["state"], "complete")

    def test_restart_marks_the_live_stage_interrupted_and_keeps_its_checkpoint(self):
        job_id = "interrupted-fixture"
        stamp = core.now()
        with jobs._connect() as db:
            db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (job_id, self.project["id"], "produce", "running", "analyze", .4,
                        "Analyzing", 1, None, stamp, stamp))
            db.execute("INSERT INTO job_payloads VALUES(?,?)",
                       (job_id, json.dumps({"workflow_mode": "automatic"})))
        jobs._stage_run_start(job_id, "analyze", 1)
        core.init()
        recovered = jobs.get(job_id)
        self.assertEqual(recovered["state"], "paused")
        self.assertEqual(recovered["checkpoint"], 1)
        self.assertEqual(recovered["stage_history"][0]["state"], "interrupted")

    def test_plan_regeneration_keeps_a_manually_locked_timeline_draft(self):
        project_id = self.project["id"]
        project = core.project(project_id)
        project["mode"] = "episode"
        project["assets"] = [{"id": "fixture-video", "kind": "video",
                              "path": str(core.DATA / "fixture.mp4"),
                              "media": {"duration": 12, "width": 1280, "height": 720}}]
        core.save_project(project)
        root = core.project_path(project_id)
        (root / "Analysis" / "candidates.json").write_text("[]", encoding="utf8")
        cut_drafts.update(project_id, "episode",
                          {"action": "initialize", "revision": None, "blank": True})
        draft_path = root / "TimelineDrafts" / "episode.json"
        state = json.loads(draft_path.read_text(encoding="utf8"))
        state["history"][state["cursor"]]["tracks"][0]["locked"] = True
        draft_path.write_text(json.dumps(state), encoding="utf8")
        before = draft_path.read_bytes()
        plan = {"segments": [{"candidate_id": "candidate", "asset_id": "fixture-video",
                              "start": 0, "end": 5, "timeline_start": 0,
                              "confidence": .8, "evidence": ["fixture"]}],
                "production_quality": "evidence_based", "warnings": [],
                "recording_slots": []}
        with patch("studio.editorial.plan_episode", return_value=plan), \
                patch.object(core, "voice_blocks", return_value=[]):
            jobs._stage("plan", project_id, lambda *_: None, lambda: False)
        self.assertEqual(draft_path.read_bytes(), before)
        self.assertTrue(json.loads(draft_path.read_text(encoding="utf8"))
                        ["history"][0]["tracks"][0]["locked"])


if __name__ == "__main__":
    unittest.main()
