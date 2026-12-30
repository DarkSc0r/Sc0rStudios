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

    def test_prerequisite_promotion_keeps_the_parked_outcome(self):
        from sc0rdev import discovery

        rows = {child:dict(title=child,work_type="bounded_implementation",
                           preferred_routing="ollama-first",parent_risk="medium",version="0.4.5")
                for child in ("M02.04","M04.02")}
        items = {"M02.04-derived":{"status":"Set aside","report":"existing-escalation"}}
        receipt = {"policy_sha256":"reviewed"}
        admitted = {"admitted":{}}
        proof = {"satisfied":True,"policy_sha256":"reviewed","baseline":"a"*40,"snapshot_sha256":"b"*64}
        blocked = discovery.rows_for(items,rows,receipt,admitted)
        self.assertEqual(blocked[1]["status"],"Technical prerequisite")
        admitted_rows = discovery.rows_for(items,rows,receipt,admitted,{"M02.04":proof})
        self.assertEqual(admitted_rows[0]["status"],"Set aside")
        self.assertEqual(admitted_rows[1]["status"],"Awaiting planning")
        self.assertEqual(discovery.rows_for(items,rows,{"policy_sha256":"changed"},admitted,{"M02.04":proof})[1]
                         ["status"],"Technical prerequisite")
