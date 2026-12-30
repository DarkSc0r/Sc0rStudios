from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from studio.timeline import picture_index, project_marker, source_usage


class TimelineTests(TestCase):
    def test_trimmed_marks_and_reused_footage(self):
        assets = [{"id": "a", "name": "Recorded footage"}]
        plan = {"segments": [
            {"asset_id": "a", "start": 10, "end": 20, "timeline_start": 0},
            {"asset_id": "a", "start": 15, "end": 25, "timeline_start": 10},
            {"asset_id": "a", "start": 20, "end": 20, "timeline_start": 20},
        ]}
        marks = [{"asset_id": "a", "label": str(at), "offset": at} for at in (9, 10, 18, 20, 25)]
        result = picture_index(plan, assets, marks)
        self.assertEqual(result["invalid_shots"], 1)
        self.assertEqual([s["unique_seconds"] for s in result["sources"]], [15])
        self.assertEqual([m["edit_time"] for m in result["shots"][0]["markers"]], [0, 8])
        self.assertEqual([m["edit_time"] for m in result["shots"][1]["markers"]], [13, 15])


    def test_marker_projection_rejects_invalid_clocks(self):
        self.assertEqual(project_marker(5.125, 5, 8, 1), 1.125)
        self.assertIsNone(project_marker(8, 5, 8, 1))
        self.assertIsNone(project_marker(True, 0, 8, 1))
        self.assertIsNone(project_marker(5, 5, 8, float("inf")))

    def test_source_usage_preserves_fractional_seconds_and_missing_duration(self):
        self.assertEqual(source_usage(1.5, 6), {"unique_seconds":1.5,"unused_seconds":4.5,"coverage_fraction":.25})
        self.assertEqual(source_usage(1.5, None), {"unique_seconds":1.5,"unused_seconds":None,"coverage_fraction":None})

    def test_publishing_uses_plan_if_segment_cache_is_missing(self):
        from studio import publishing

        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Publishing").mkdir()
            plan = {"segments": [
                {"label": "Setup", "start": 100, "end": 112, "confidence": .9},
                {"label": "Result", "start": 120, "end": 135, "confidence": .9},
            ]}
            with (patch("studio.core.project_path", return_value=root),
                  patch("studio.core.profile_for", return_value={"name": "Series"}),
                  patch("studio.core.probe") as probe):
                draft = publishing.generate({"id":"episode", "series_id":"series", "title":"Draft"},
                                            plan, root / "final.mp4")
            probe.assert_not_called()
            self.assertEqual([item["time"] for item in draft["chapters"]], ["00:00", "00:12"])
            self.assertIn("Provisional", draft["chapters_note"])


    def test_partial_style_metrics_and_nonfinite_chapter_clock(self):
        from studio import publishing, style_import

        result = style_import.compare_metrics({"mapped_fraction": .25}, {"mapped_fraction": .5})
        self.assertEqual(result["mapped_fraction"]["difference_percentage_points"], 25)
        self.assertIsNone(result["median_shot_seconds"]["difference"])
        for value in (-1, True, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                publishing._stamp(value)
