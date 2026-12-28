from types import SimpleNamespace
import unittest

from sc0rdev import discovery
from sc0rdev.tasks import SCHEMA, exact_edit_schema


class DiscoveryTests(unittest.TestCase):
    def test_allows_a_function_only_and_rejects_system_access(self):
        original = "def away_window(start, end, spans):\n    return False"
        discovery.validate_edit("F03.03",original,
                                "def away_window(start, end, spans):\n    return start < end")
        for replacement in (
            original + "\nopen('secret.txt')",
            "def away_window(start, end, spans):\n    return open('secret.txt')",
            "def away_window(start, end, spans):\n    return spans.__class__",
            "def away_window(start, end):\n    return False",
        ):
            with self.assertRaises(ValueError):
                discovery.validate_edit("F03.03",original,replacement)

    def test_repair_schema_leaves_only_the_replacement_free(self):
        prior={"path":"studio/visual.py","before":"old","after":"first"}
        props=exact_edit_schema(SCHEMA,prior,allow_replacement=True)["properties"]["edits"]["items"]["properties"]
        self.assertEqual(props["path"]["enum"],["studio/visual.py"])
        self.assertEqual(props["before"]["enum"],["old"])
        self.assertEqual(props["after"],{"type":"string"})
        with self.assertRaisesRegex(ValueError,"not valid Python"):
            discovery.validate_edit("F03.03","def away_window(start, end, spans): return False","def invalid(")

    def test_local_readiness_needs_capability_without_formal_release_approval(self):
        proposal={"id":"F03.03","title":"Motion and repetition","work_type":"bounded_implementation",
                  "preferred_routing":"ollama-first","parent_risk":"medium","version":"0.3.0"}
        catalog={"F03.03":proposal}
        self.assertEqual(discovery.rows_for({},catalog,{})[0]["status"],"Development evidence required")
        self.assertEqual(discovery.rows_for({},catalog,{"baseline":"present"})[0]["status"],"Technical prerequisite")
        self.assertEqual(discovery.rows_for({},catalog,{"interfaces":["F02"]})[0]["status"],"Ready")
        self.assertEqual(discovery.rows_for({"F03.03-derived":{"status":"Set aside"}},catalog,
                                            {"interfaces":["F02"]})[0]["status"],"Set aside")

    def test_transitive_roots_fold_shared_release_blockers(self):
        nodes={"release":{"kind":"gate","depends_on":[]},"one":{"kind":"task","depends_on":["release"]},
               "two":{"kind":"task","depends_on":["one"]}}
        queue=SimpleNamespace(nodes=nodes,entries={},state={"release_holds":{"release":"hold"}},
                              blockers=lambda key:nodes[key]["depends_on"])
        report=discovery.roots(queue,[],{})
        self.assertEqual(report["verification_roots"],{"release":3})
        self.assertEqual(report["edge_count"],2)
