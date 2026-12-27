import unittest
from pathlib import Path
from unittest.mock import patch

from sc0rdev.batch import PACKAGES, bind_replacements, planned_files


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

    def test_nearby_edits_in_one_file_use_one_anchor_and_keep_intervening_text(self):
        before,after = bind_replacements("prefix A keep B tail",[("B","second"),("A","first")],"web/app.js")
        self.assertEqual((before,after),("A keep B","first keep second"))

    def test_overlapping_and_distant_edits_are_rejected(self):
        with self.assertRaisesRegex(ValueError,"overlap"):
            bind_replacements("abcdef",[("abc","1"),("cde","2")],"web/app.js")
        with self.assertRaisesRegex(ValueError,"too far apart"):
            bind_replacements("A"+"-"*2000+"B",[("A","1"),("B","2")],"web/app.js")

    def test_standing_scope_contains_only_the_three_s01_ui_packages(self):
        self.assertEqual(set(PACKAGES),{"current-page-r2","import-picker-hint","import-layout"})
        self.assertEqual(set().union(*PACKAGES.values()),{"web/app.js","web/index.html","web/style.css"})
