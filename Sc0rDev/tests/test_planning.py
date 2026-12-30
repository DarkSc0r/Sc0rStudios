from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from sc0rdev import planning


class PlanningTests(TestCase):
    def test_admission_is_bounded_and_persistent(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            rows = [{"child":"T03.01","title":"Timeline","status":"Awaiting planning"},
                    {"child":"M02.04","title":"Usage","status":"Awaiting planning"},
                    {"child":"X99.99","title":"Unreviewed","status":"Awaiting planning"}]
            for _ in range(2):
                result = planning.prepare(base, rows, lambda _: {"capability":"X99.99"})
                self.assertEqual(result["status"],"Planning proposal rejected")
            result = planning.prepare(base, rows, lambda options: {"capability":next(iter(options))})
            self.assertEqual(result,{"status":"Scope prepared","id":"M02.04"})
            journal = planning.read(base)
            self.assertIn("M02.04",journal["admitted"])
            self.assertNotIn("X99.99",journal["admitted"])
            self.assertEqual(journal["failed"]["T03.01"],2)

    def test_model_cannot_extend_scope(self):
        with self.assertRaisesRegex(ValueError,"Expected one"):
            planning.validate({"capability":"T03.01","path":"another.py"},{"T03.01":True})
        with self.assertRaisesRegex(ValueError,"outside"):
            planning.validate({"capability":"L04.01"},{"T03.01":True})

    def test_local_checkpoint_cannot_verify_parent_integration(self):
        result = planning.decomposition([{"child":"T03.01","status":"Checkpointed"}],ready=True)
        timeline = next(row for row in result if row["id"]=="timeline")["stages"]
        self.assertEqual(timeline[1]["depends_on"],["timeline-foundation"])
        self.assertEqual(timeline[2]["depends_on"],["timeline-foundation","T03.01"])
        self.assertEqual(timeline[2]["status"],"Independent review")
        self.assertEqual(timeline[3]["depends_on"],["timeline-integration"])
