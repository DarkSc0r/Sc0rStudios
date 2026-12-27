import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from sc0rdev.roadmap import Queue, build_graph, load_catalog
from sc0rdev.sandbox import Blocked, Docker, snapshot


REVISION = "a" * 40


def catalog():
    return {"schema_version":1,"tasks":[
        {"id":"D01","title":"Review infrastructure","approval_required":True,"risk":"high",
         "preferred_executor":"codex-review","max_local_repairs":2,"depends_on":[]},
        {"id":"D02","title":"Update instructions","approval_required":True,"risk":"low",
         "preferred_executor":"ollama-first","max_local_repairs":1,"depends_on":["D01"]}],
        "milestones":[{"gate_id":"GATE-0.2.1","tasks":["D01","D02"],"requires":[]}]}


def task():
    return {"id":"roadmap-d02-readme","role":"Sc0rDocs","risk":"low","objective":"Update instructions",
            "allowed":["README.md"],"forbidden":[],"dependency_policy":"no changes","max_repairs":1,
            "requirements":[],"acceptance":[{"path":"README.md","op":"contains","text":"Setup"}],
            "required_tests":[],"permitted_commands":[],"completion":["Review"],"escalation":["Stop"]}


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.root = self.base/"repo"
        self.state = self.base/"state"

        def git(root,*args):
            if "--show-toplevel" in args:
                return str(self.root)
            if args[0] == "rev-parse":
                return self.head
            if args[0] == "merge-base":
                return ""
            raise AssertionError(args)

        self.head = REVISION
        mocked_git = patch("sc0rdev.roadmap.git",side_effect=git)
        mocked_git.start()
        self.addCleanup(mocked_git.stop)

    def test_import_reads_data_and_keeps_progress(self):
        archive = self.base/"roadmap.zip"
        with ZipFile(archive,"w") as z:
            z.writestr("docs/roadmap/BACKLOG.json",json.dumps(catalog()))
            z.writestr("../surprise.py","raise Exception()")
        queue = Queue(self.state,load_catalog(archive))
        queue.verify("D01",self.root,REVISION,"Baseline tests and evidence reviewed")
        self.assertEqual(Queue(self.state,load_catalog(archive)).entries["D01"]["state"],"Verified")
        self.assertFalse((self.base/"surprise.py").exists())
        modified = catalog()
        modified["tasks"][0]["title"] = "Different"
        with self.assertRaisesRegex(ValueError,"migration"):
            Queue(self.state,modified)

    def test_rejects_cycle_and_missing_gate_member(self):
        invalid = catalog()
        invalid["tasks"][0]["depends_on"] = ["GATE-0.2.1"]
        with self.assertRaises(ValueError):
            build_graph(invalid)
        invalid = catalog()
        invalid["milestones"][0]["tasks"].pop()
        with self.assertRaises(ValueError):
            build_graph(invalid)

    @patch("sc0rdev.roadmap.run")
    def test_approval_dependencies_pause_and_escalation(self, runner):
        queue = Queue(self.state,catalog())
        with self.assertRaisesRegex(ValueError,"independent review"):
            queue.authorize("D01",self.root,task())
        too_many = {**task(),"max_repairs":2}
        with self.assertRaisesRegex(ValueError,"repair limit"):
            queue.authorize("D02",self.root,too_many)
        queue.authorize("D02",self.root,task())
        with self.assertRaisesRegex(ValueError,"dependencies"):
            queue.verify("GATE-0.2.1",self.root,REVISION,"No evidence supplied for dependencies")
        self.assertEqual(queue.advance(self.root,{},1)["runs"],[])
        queue.verify("D01",self.root,REVISION,"Baseline tests and evidence reviewed")
        queue.state["paused"] = True
        queue.save("pause")
        queue = Queue(self.state)
        self.assertEqual(queue.advance(self.root,{},1)["stop"],"Paused")
        runner.assert_not_called()
        queue.state["paused"] = False
        runner.return_value = {"state":"Blocked","reason":"test isolation unverified"}
        self.assertEqual(queue.advance(self.root,{},2)["stop"],"Escalated")
        self.assertEqual(Queue(self.state).entries["D02"]["state"],"Escalated")
        self.assertEqual(runner.call_args.kwargs,{"isolated":True,"expected_revision":REVISION})
        self.assertEqual(queue.advance(self.root,{},2)["runs"],[])

    @patch("sc0rdev.roadmap.run")
    def test_resource_deferral_preserves_authorization_for_retry(self, runner):
        queue = Queue(self.state,catalog())
        queue.verify("D01",self.root,REVISION,"Baseline tests and evidence reviewed")
        queue.authorize("D02",self.root,task())
        runner.side_effect = [{"state":"Deferred","reason":"Resource threshold exceeded"},
                              {"state":"Awaiting approval"}]
        self.assertEqual(queue.advance(self.root,{},1)["stop"],"Waiting for resources")
        self.assertEqual(Queue(self.state).entries["D02"]["state"],"Authorized")
        self.assertEqual(Queue(self.state).advance(self.root,{},1)["stop"],"Awaiting review")

    @patch("sc0rdev.roadmap.run")
    def test_release_hold_permits_only_explicit_isolated_ui_proposals(self, runner):
        source = catalog()
        source["tasks"].append({"id":"S01","title":"UI accessibility","approval_required":False,
                                "risk":"low","preferred_executor":"ollama-first","max_local_repairs":1,
                                "depends_on":["GATE-0.2.1"]})
        source["milestones"].append({"gate_id":"GATE-0.2.2","tasks":["S01"],"requires":["GATE-0.2.1"]})
        queue = Queue(self.state,source)
        scope = {**task(),"id":"roadmap-s01-navigation","role":"Sc0rUI","allowed":["web/index.html"],
                 "required_tests":["studio-unittest"],"permitted_commands":["studio-unittest"],
                 "acceptance":[{"path":"web/index.html","op":"contains","text":"aria-current"}]}
        queue.hold_release("GATE-0.2.1","The dependency finding awaits independent remediation")
        with self.assertRaisesRegex(ValueError,"only outstanding dependency"):
            queue.authorize("S01",self.root,scope,local_only=True)
        queue.verify("D01",self.root,REVISION,"Baseline tests and evidence reviewed")
        queue.verify("D02",self.root,REVISION,"Routine checks and evidence reviewed")
        with self.assertRaisesRegex(ValueError,"Release hold"):
            queue.verify("GATE-0.2.1",self.root,REVISION,"Attempt to approve the release with an active hold")
        queue.authorize("S01",self.root,scope)
        self.assertEqual(queue.advance(self.root,{},1)["runs"],[])
        runner.assert_not_called()
        with self.assertRaisesRegex(ValueError,"limited to low-risk Studio UI"):
            queue.authorize("S01",self.root,{**scope,"allowed":["web/index.html","studio/media.py"]},local_only=True)
        queue.authorize("S01",self.root,scope,local_only=True)
        queue = Queue(self.state)
        runner.return_value = {"state":"Awaiting approval"}
        self.assertEqual(queue.advance(self.root,{},1)["stop"],"Awaiting review")
        self.assertEqual(runner.call_args.kwargs,{"isolated":True,"expected_revision":REVISION})
        self.assertEqual(queue.blockers("S01"),["GATE-0.2.1"])
        with self.assertRaisesRegex(ValueError,"Verify dependencies first"):
            queue.verify("S01",self.root,REVISION,"Attempt to verify the locally prepared proposal")
        self.assertNotIn("GATE-0.2.1",queue.entries)
        self.assertNotIn("GATE-0.2.2",queue.entries)
        prior = self.state/scope["id"]
        prior.mkdir(exist_ok=True)
        (prior/"state.json").write_text(json.dumps({"state":"Awaiting approval","attempts":[{}]}),encoding="utf8")
        revision = {**scope,"id":"roadmap-s01-navigation-r2"}
        note = "Reject because inactive navigation items retain the selected state"
        with self.assertRaisesRegex(ValueError,"explicit rejection note"):
            queue.authorize("S01",self.root,revision,local_only=True)
        with self.assertRaisesRegex(ValueError,"original attempt budget"):
            queue.authorize("S01",self.root,revision,local_only=True,revision_note=note)
        revision["max_repairs"] = 0
        queue.authorize("S01",self.root,revision,local_only=True,revision_note=note)
        reopened = Queue(self.state)
        self.assertEqual(reopened.entries["S01"]["review_history"][0]["run_id"],scope["id"])
        self.assertEqual(reopened.entries["S01"]["review_history"][0]["reason"],note)
        self.assertEqual(reopened.advance(self.root,{},1)["review_required"],["S01"])
        self.assertTrue((prior/"state.json").is_file())
        self.assertEqual(reopened.blockers("S01"),["GATE-0.2.1"])


    @patch("sc0rdev.roadmap.run")
    def test_revision_change_invalidates_scope(self, runner):
        queue = Queue(self.state,catalog())
        queue.verify("D01",self.root,REVISION,"Baseline tests and evidence reviewed")
        queue.authorize("D02",self.root,task())
        self.head = "b"*40
        result = queue.advance(self.root,{},1)
        self.assertIn("revision",result["reason"])
        self.assertEqual(Queue(self.state).entries["D02"]["state"],"Escalated")
        runner.assert_not_called()


class IsolationTests(unittest.TestCase):
    def test_unconfigured_backend_refuses_execution(self):
        with self.assertRaises(Blocked):
            Docker({})

    @patch("sc0rdev.sandbox.repository.git",return_value="studio/core.py\0Data/raw.mkv\0Sc0rDev/sc0rdev/tasks.py\0")
    def test_snapshot_contains_only_allowed_tracked_text(self, _git):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo,dest = root/"repo",root/"input"
            (repo/"studio").mkdir(parents=True)
            (repo/"studio/core.py").write_text("value = 1",encoding="utf8")
            (repo/"studio/untracked.py").write_text("must not export",encoding="utf8")
            self.assertEqual(len(snapshot(repo,dest)),64)
            self.assertEqual({p.relative_to(dest).as_posix() for p in dest.rglob("*.py")},{"studio/core.py"})
            (repo/"studio/core.py").write_bytes(b"not text "+bytes([0]))
            with self.assertRaisesRegex(ValueError,"Potential credential or binary"):
                snapshot(repo,dest)
