import unittest
from pathlib import Path
from unittest.mock import patch

from sc0rdev.batch import PACKAGES, planned_files


class StandingScopeTests(unittest.TestCase):
    @patch("sc0rdev.batch.repo.git", return_value="prefix old suffix")
    def test_exact_scope_replaces_only_the_reviewed_anchor(self, git):
        self.assertEqual(planned_files(Path("."),"revision",{"web/index.html":[("old","new")]}),
                         {"web/index.html":"prefix new suffix"})
        git.assert_called_once_with(Path("."),"show","revision:web/index.html")

    @patch("sc0rdev.batch.repo.git", return_value="old old")
    def test_duplicate_anchor_fails_closed(self, _git):
        with self.assertRaisesRegex(ValueError,"anchor changed"):
            planned_files(Path("."),"revision",{"web/index.html":[("old","new")]})

    def test_standing_scope_contains_only_the_three_s01_ui_packages(self):
        self.assertEqual(set(PACKAGES),{"current-page-r2","import-picker-hint","import-layout"})
        self.assertEqual(set().union(*PACKAGES.values()),{"web/app.js","web/index.html","web/style.css"})
