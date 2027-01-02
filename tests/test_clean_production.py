from pathlib import Path
import tempfile
import threading
import unittest

from unittest.mock import patch

from studio import core, jobs, visual


class CleanProductionTests(unittest.TestCase):
    def test_discover_only_closed_session_with_matching_recording_end(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            matching=folder/"NeoTech_2026-01-01_12-00-00.txt"
            matching.write_text(
                "EVENT:START STREAM @ 2026-01-01 12:00:00\n"
                "HOTKEY:Important Progress @ 2026-01-01 12:12:00\n"
                "EVENT:STOP STREAM @ 2026-01-01 13:00:00\n",encoding="utf8")
            decoy=folder/"NeoTech_2026-01-01_12-00-01.txt"
            decoy.write_text(
                "EVENT:START STREAM @ 2026-01-01 12:00:01\n"
                "HOTKEY:Quest Completed @ 2026-01-01 12:14:00\n"
                "EVENT:STOP STREAM @ 2026-01-01 14:00:00\n",encoding="utf8")
            asset={"id":"clean","kind":"video","role":"clean","media":{"duration":3540},
                   "recording_start_local":"2026-01-01 12:01:00"}
            data={"assets":[asset]}
            paths=core.session_marker_logs(data,folder)
            self.assertEqual(paths,[matching])
            self.assertEqual([(row["offset"],row["discovered"]) for row in core.match_markers(data,paths)],[(660,True)])

    def test_clean_game_audio_is_not_implicitly_transcribed(self):
        clean={"id":"clean","kind":"video","role":"clean","media":{"audio_streams":1}}
        mic={"id":"mic","kind":"audio","role":"microphone","media":{"audio_streams":1}}
        self.assertEqual(jobs.analysis_audio_sources({"assets":[clean]}),[])
        self.assertEqual(jobs.analysis_audio_sources({"assets":[clean,mic]}),[mic])
        opted_in={**clean,"analysis_audio_track":0}
        self.assertEqual(jobs.analysis_audio_sources({"assets":[opted_in]}),[opted_in])

    def test_qualified_plan_does_not_pad_with_unverified_samples(self):
        asset={"id":"clean","path":"gameplay.mkv"}
        clip={"id":"marker","asset_id":"clean","start":3,"end":16,"label":"Progress",
              "confidence":.95,"evidence":["InfoWriter"]}
        sparse={**clip,"id":"sparse","start":23,"end":35,"confidence":.25}
        plan=core.create_plan({"assets":[asset]},[clip,sparse])
        self.assertEqual([segment["candidate_id"] for segment in plan["segments"]],["marker"])


    def test_long_pause_after_movement_is_trimmed(self):
        samples=[(t,bytes([value])*32) for t,value in zip(range(1,32,3),
                 [20,80,140,200,20,220,220,220,220,220,220])]
        left,right=visual.active_span(samples,0,34,12)
        self.assertEqual(left,0)
        self.assertLess(right,17)

    def test_fully_static_window_cannot_fill_an_episode(self):
        samples=[(t,b"same") for t in range(1,32,3)]
        self.assertIsNone(visual.active_span(samples,0,34,12))


    def test_insufficient_evidence_never_reaches_rough_render(self):
        project = {"warnings": [], "production_quality": "diagnostic", "status": "imported"}
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with patch.multiple(core,DATA=root,PROJECTS=root/"Series",DB=root/"studio.sqlite3"):
                core.init()
                with (patch.object(jobs,"get",return_value={"kind":"produce","project_id":"fixture","checkpoint":0}),
                      patch.object(core,"project",return_value=project),
                      patch.object(core,"save_project"),
                      patch.object(jobs.local_ai,"connection_status",return_value={"available":False,"reason":"fixture"}),
                      patch.object(jobs.resources,"can_start_heavy",return_value=(True,"")),
                      patch.object(jobs,"_stage") as stages,
                      patch.object(jobs,"_update") as updates):
                    jobs._worker("clean-fixture-insufficient",threading.Event(),threading.Event())
        self.assertEqual([call.args[0] for call in stages.call_args_list],["transcribe","analyze","plan"])
        self.assertEqual(updates.call_args.kwargs["state"],"needs_evidence")
        self.assertEqual(project["status"],"needs_evidence")
