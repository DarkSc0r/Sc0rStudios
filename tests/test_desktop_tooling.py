from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools import draft_desktop_notes


class DesktopToolingTests(TestCase):
    def test_generated_notes_are_marked_as_drafts(self):
        old = "1" * 40
        new = "2" * 40
        with patch.object(draft_desktop_notes, "check_output", side_effect=[old, new, "feat: Add editor\n"]):
            notes = draft_desktop_notes.draft(old, new, ["fix: Preserve media"])
        self.assertTrue(notes.startswith("DRAFT FOR REVIEW"))
        self.assertIn("New features\n- Add editor", notes)
        self.assertIn("Bug fixes\n- Preserve media", notes)

    def test_storage_lock_releases_on_context_exit(self):
        from studio.data_lock import exclusive
        with TemporaryDirectory() as root:
            data = Path(root) / "StudioData"
            with exclusive(data):
                with self.assertRaises(RuntimeError):
                    with exclusive(data):
                        self.fail("A concurrent writer acquired the lock")
            with exclusive(data):
                self.assertTrue(data.is_dir())
