from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from studio import core, editorial, style_import, sync, visual


class AdaptiveEvidenceTests(TestCase):
    def test_focus_is_bounded_and_away_from_coarse_samples(self):
        coarse = [75, 225, 375, 525]
        selected = visual.focus_centers(600, coarse, [(.7, 225), (.4, 375)], [(26, 53)])
        self.assertLessEqual(len(selected), visual.FOCUS_WINDOWS)
        self.assertTrue(all(12 <= item <= 588 for item in selected))
        self.assertTrue(all(abs(item-old) >= 13 for item in selected for old in coarse))

    def test_corroboration_requires_specific_shared_semantic_evidence(self):
        earlier = {"kind":"automation","subject":"electric furnace"}
        self.assertTrue(visual.corroborate(earlier, {"kind":"automation","subject":"furnace output"}))
        self.assertFalse(visual.corroborate(earlier, {"kind":"build","subject":"furnace output"}))
        self.assertFalse(visual.corroborate({"kind":"build","subject":"structure"},
                                            {"kind":"build","subject":"stone structure"}))

    def test_only_one_bounded_editorial_replan(self):
        self.assertEqual(editorial.editorial_options({"target_minutes":3}),
                         {"target_minutes":3,"replan_attempts":1})
        with self.assertRaises(ValueError):
            editorial.editorial_options({"replan_attempts":2})
        plan = {"target_seconds":180,"segments":[{"start":0,"end":40,"confidence":.92,
                                               "requires_visual_review":False}]}
        self.assertEqual(editorial.duration_review(plan)["status"],"short_on_evidence")

    def test_long_audio_alignment_requires_agreement(self):
        source = {"media":{"duration":600}}
        a = {"offset":4.21,"confidence":.82}
        b = {"offset":4.24,"confidence":.77}
        with patch.object(sync,"correlate",side_effect=[a,b]):
            result = sync.corroborated_alignment(source,source,4,lambda:False)
        self.assertAlmostEqual(result["offset"],4.225)
        with patch.object(sync,"correlate",side_effect=[a,dict(b,offset=5.0)]):
            result = sync.corroborated_alignment(source,source,4,lambda:False)
        self.assertEqual(result["method"],"recording timestamps")


class StyleDNAImportTests(TestCase):
    def test_edl_reel_offsets_and_primary_track(self):
        text = """TITLE: Test
FCM: NON-DROP FRAME
001 AX V C 02:00:12:00 02:00:16:00 01:00:02:00 01:00:06:00
002 AX A C 02:00:12:00 02:00:16:00 01:00:02:00 01:00:06:00
"""
        reels = {"AX":{"start":"02:00:00:00"}}
        result = style_import.edl_cuts(text,30,reels,"01:00:00:00")
        self.assertEqual(result, [{"source":"AX","source_start":12.0,"source_end":16.0,
                                   "cut_start":2.0,"cut_end":6.0}])
        with self.assertRaises(ValueError):
            style_import.edl_cuts(text.replace("NON-DROP","DROP"),30,reels)

    def test_alignment_refuses_ambiguous_originals(self):
        reference, source = Path("edit"), Path("gameplay")
        cuts = [{"cut_start":0,"cut_end":4}]
        windows = [{"source":"A","start":8,"end":20}]
        def sample(path, second):
            elapsed = second if path == reference else second-10
            return bytes([min(255,max(0,int(elapsed*50)))]) * 12
        result = style_import.match_edits(reference,{"A":source},cuts,windows,sample=sample)
        self.assertEqual(result["matched"][0]["source_start"],10.0)
        windows.append({"source":"B","start":8,"end":20})
        result = style_import.match_edits(reference,{"A":source,"B":Path("copy")},cuts,windows,sample=sample)
        self.assertFalse(result["matched"])
        self.assertEqual(result["unresolved"][0]["reason"],"No unique three-frame match")

    def test_combination_requires_confirmed_distinct_editors(self):
        with TemporaryDirectory() as tmp, patch.object(core,"DATA",Path(tmp)):
            for name, shot in (("First",4),("Second",8)):
                style_import.save_profile(name,{"median_shot_seconds":shot,"median_speed_ratio":1,
                                                 "mapped_fraction":1,"clip_count":2},{"pace":"tight"},confirmed=True)
            with self.assertRaises(ValueError):
                style_import.combine_profiles(["First","Second"],approved=False)
            mixed=style_import.combine_profiles(["First","Second"],approved=True)
            self.assertEqual(mixed["measured"]["median_shot_seconds"],6)
            self.assertEqual(mixed["shared_preferences"],{"pace":"tight"})
