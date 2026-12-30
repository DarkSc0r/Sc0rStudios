from pathlib import Path
import tempfile
import unittest

from sc0rdev import rolling_policy as policy
from sc0rdev.tasks import SCHEMA, exact_edit_schema


def rows():
    return {item["child"]: {"id":item["child"],"parent_id":item["child"][:3],
                            "parent_risk":"medium","version":"0.2.2",
                            "work_type":"bounded_implementation","preferred_routing":"ollama-first"}
            for item in policy.SCOPES.values()}


class RollingPolicyTests(unittest.TestCase):
    def test_exact_implementation_schema_preserves_the_authorized_strings(self):
        edit = {"path":"web/app.js","before":"attribute='old'","after":'attribute="new"'}
        schema = exact_edit_schema(SCHEMA,edit)
        edits = schema["properties"]["edits"]
        self.assertEqual((edits["minItems"],edits["maxItems"]),(1,1))
        self.assertEqual({name:value["enum"][0] for name,value in edits["items"]["properties"].items()},edit)
        self.assertEqual(SCHEMA["properties"]["edits"]["maxItems"],6)

    def plan(self, state, records=None, authorized=True, local_window=True):
        return {row["id"]:row["status"] for row in policy.plan(
            state,records or rows(),authorized=authorized,local_window=local_window)}

    def test_window_refills_without_requeuing_checkpointed_or_parked_scopes(self):
        first = self.plan({})
        self.assertEqual(list(first.values()).count("Ready"),policy.WINDOW)
        reserve = next(key for key,status in first.items() if status=="Ready reserve")
        passing,failed = [key for key,status in first.items() if status=="Ready"][:2]
        second = self.plan({passing:{"status":"Checkpointed"},failed:{"status":"Set aside"}})
        self.assertEqual(second[reserve],"Ready")
        self.assertEqual(second[passing],"Checkpointed")
        self.assertEqual(second[failed],"Set aside")

    def test_source_applicability_requires_unique_anchors_and_skips_existing_edits(self):
        changes=[("old","old plus")]
        self.assertEqual(policy.applicability("old",changes),"Ready")
        self.assertEqual(policy.applicability("old plus",changes),"Already satisfied")
        self.assertEqual(policy.applicability("old old",changes),"Source anchor pending")


        key = "S03.03-show-count"
        prerequisite = "S03.03-list-summary"
        self.assertEqual(self.plan({})[key],"Technical prerequisite")
        self.assertEqual(self.plan({prerequisite:{"status":"Set aside"}})[key],"Technical prerequisite")
        self.assertEqual(self.plan({prerequisite:{"status":"Checkpointed"}})[key],"Ready")

    def test_fresh_integrated_prerequisite_does_not_override_a_parked_scope(self):
        key,dependent=next((need,item_id) for item_id,item in policy.EXACT_SCOPES.items()
                           for need in item["requires"] if need in policy.EXACT_SCOPES)
        item=policy.EXACT_SCOPES[key]
        records=rows()
        record=records[item["child"]]
        if record["parent_id"] in {"F03","F04","F05"}:
            record["version"]="0.3.0"
        body="\n".join(change[1] for change in item["edits"])
        self.assertTrue(policy.integrated_prerequisite(key,None,records,body))
        self.assertFalse(policy.integrated_prerequisite(key,{"status":"Set aside"},records,body))
        self.assertFalse(policy.integrated_prerequisite(key,None,records,body+"\n"+body))
        record["parent_risk"]="high"
        self.assertFalse(policy.integrated_prerequisite(key,None,records,body))

    def test_no_policy_no_execution_and_high_risk_stays_for_review(self):
        key = "S02.01-job-progress"
        self.assertEqual(self.plan({},authorized=False)[key],"Policy approval required")
        self.assertEqual(self.plan({},local_window=False)[key],"Bootstrap evidence required")
        records = rows()
        records["S02.01"]["parent_risk"] = "high"
        self.assertEqual(self.plan({},records)[key],"Scope requires review")
        records["S02.01"]["parent_risk"] = "medium"
        records["S02.01"]["work_type"] = "architecture_or_high_risk_implementation"
        self.assertEqual(self.plan({},records)[key],"Scope requires review")

    def test_approval_is_bound_to_catalog_and_execution_checks(self):
        from types import SimpleNamespace
        import json

        queue = SimpleNamespace(state={"catalog_digest":"catalog"})
        records = rows()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            checks = ["studio-unittest","studio-browser"]
            stamp = policy.fingerprint(queue,records,checks)
            (base/policy.RECEIPT).write_text(json.dumps({"policy_sha256":stamp}),encoding="utf8")
            self.assertTrue(policy.approved(base,queue,records,checks))
            self.assertFalse(policy.approved(base,queue,records,["studio-unittest"]))
            records["S02.01"]["parent_risk"] = "high"
            self.assertFalse(policy.approved(base,queue,records,checks))


class ScopeDependencyTests(unittest.TestCase):
    def test_rejects_cycle_or_missing_prerequisite(self):
        for scopes in ({"a":{"requires":["missing"]}},
                       {"a":{"requires":["b"]},"b":{"requires":["a"]}}):
            with self.assertRaisesRegex(ValueError, "prerequisite"):
                policy.validate_dependencies(scopes)
        policy.validate_dependencies({"a":{"requires":["b"]},"b":{"requires":[]}})
