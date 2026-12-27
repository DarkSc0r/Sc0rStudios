from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import core, jobs, music, project_admin, scripts


class WorkflowExpansionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.enterContext(patch.multiple(core, DATA=root, PROJECTS=root/"Series", DB=root/"db.sqlite"))
        core.init()

    def project(self):
        return core.create_project("ftb_neotech_hardcore", "Example")

    def test_import_cache_reuses_probe_and_invalidates_on_change(self):
        root = core.DATA
        source = root/"game.mkv"
        source.write_bytes(b"original")
        a, b, c = (self.project() for _ in range(3))
        with patch.object(core, "probe", return_value={"width": 1920, "height": 1080, "duration": 120}) as probe:
            for project in (a,b):
                imported = core.add_paths(project["id"], [str(source)])
                self.assertEqual(imported["assets"][0]["path"], str(source.resolve()))
            self.assertEqual(probe.call_count, 1)
            source.write_bytes(b"updated source")
            core.add_paths(c["id"], [str(source)])
            self.assertEqual(probe.call_count, 2)

    def test_duplicate_import_job_is_rejected_while_original_is_processing(self):
        project = self.project()
        release = threading.Event()
        def blocking(*args, **kwargs):
            release.wait(5)
            return {"assets": []}
        with patch.object(core, "add_paths", side_effect=blocking):
            job = jobs.create(project["id"], "import", {"paths": ["unused"]})
            try:
                with self.assertRaises(ValueError):
                    jobs.create(project["id"], "import", {"paths": ["unused"]})
            finally:
                release.set()
                for _ in range(100):
                    if job["id"] not in jobs._running:
                        break
                    time.sleep(.01)

    def test_delete_requires_confirmation_and_keeps_referenced_recording(self):
        project = self.project()
        source = core.DATA/"original.mkv"
        source.write_bytes(b"outside project folder")
        project["assets"] = [{"path": str(source)}]
        core.save_project(project)
        inventory = project_admin.change(project["id"], "preview-delete")
        with self.assertRaises(ValueError):
            project_admin.change(project["id"], "delete", confirm="wrong")
        project_admin.change(project["id"], "delete", confirm=inventory["confirmation"])
        self.assertEqual(source.read_bytes(), b"outside project folder")

    def test_delete_protects_a_project_copy_and_archive_restores(self):
        project = self.project()
        root = core.project_path(project["id"])
        media = root/"Incoming"/"clip.mp4"
        media.parent.mkdir()
        media.write_bytes(b"protected")
        inventory = project_admin.change(project["id"], "preview-delete")
        with self.assertRaises(ValueError):
            project_admin.change(project["id"], "delete", confirm=inventory["confirmation"])
        project_admin.change(project["id"], "archive")
        self.assertFalse(core.list_projects())
        project_admin.change(project["id"], "restore")
        self.assertEqual(core.list_projects()[0]["id"],project["id"])
        self.assertTrue(media.is_file())

    def test_music_requires_approval_and_respects_exclusions(self):
        path = core.DATA/"track.wav"
        path.write_bytes(b"track")
        info = {"duration": 90, "audio_streams": 1}
        with patch.object(core, "probe", return_value=info), patch.object(music, "analyze", return_value={"energy":"low"}):
            music.import_tracks({"paths":[str(path)]},lambda *_:None)
        track = music.library()[0]
        project = dict(self.project(), music_enabled=True)
        self.assertIsNone(music.choose(project,60))
        with self.assertRaises(ValueError):
            music.update(track["id"],{"approved":True})
        music.update(track["id"],{"approved":True,"license":"Test permission","platforms":["youtube"]})
        self.assertEqual(music.choose(project,60)["id"],track["id"])
        music.update(track["id"],{"excluded":True})
        self.assertIsNone(music.choose(project,60))

    def test_script_generation_and_section_revision_need_no_episode(self):
        with patch.object(scripts.local_ai, "ensure_server"), patch.object(scripts.local_ai, "selected_model", return_value="test"),              patch.object(scripts.local_ai, "unload"), patch.object(scripts.local_ai, "structured", side_effect=[
                 {"title":"Update","moments":[{"heading":"Hook","text":"A first draft."},{"heading":"End","text":"Keep this."}]},
                 {"title":"Update","moments":[{"heading":"Hook","text":"A revised opening."}]}]):
            draft = scripts.generate({"brief":{"format":"Game development update","topic":"Factory controls"}},lambda:False)
            updated = scripts.generate({"id":draft["id"],"action":"section","index":0},lambda:False)
        self.assertEqual(updated["sections"][1]["text"],"Keep this.")
        self.assertIn("A revised opening.",scripts.export(updated,True))
        self.assertEqual(core.list_projects(),[])
