from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from sc0rdev import autonomous, autonomous_policy as policy
from sc0rdev.provider import ModelUnavailable, configured_model
from sc0rdev.resources import lock


class AutonomousPreparationTests(unittest.TestCase):
    def prepare(self, folder, response):
        key = "S01.05-focus-spacing"
        child,_,filename,changes = policy.SCOPES[key]
        before,after = changes[0]
        local = Mock()
        local.request.return_value = {"models":[]}
        local.generate.return_value = response,{"seconds":.01}
        with (patch.object(autonomous,"Ollama",return_value=local),
              patch.object(autonomous,"bind_files",return_value=({filename:(before,after)},{filename:after}))):
            return autonomous.prepare(Path("."),"baseline",folder,{"id":key},
                {"endpoint":"http://127.0.0.1:11434","timeout_seconds":90,"context_tokens":8192},
                {child:{"max_local_repairs":1}}, "configured-model")

    def test_exact_plan_produces_pinned_contract_and_preserves_repair_limit(self):
        _,_,path,changes = policy.SCOPES["S01.05-focus-spacing"]
        before,after = changes[0]
        response={"edits":[{"path":path,"before":before,"after":after}],"test_focus":"Observe keyboard focus."}
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            task,_=self.prepare(folder,response)
            self.assertEqual(task["max_repairs"],1)
            self.assertEqual(task["required_tests"],["studio-unittest","studio-browser"])
            contract=folder/task["id"]/"contract.json"
            stored=json.loads(contract.read_text())
            stored["task"]["allowed"]=["studio/core.py"]
            contract.write_text(json.dumps(stored))
            with self.assertRaisesRegex(ValueError,"Stored contract"):
                self.prepare(folder,response)

    def test_model_cannot_select_another_file_or_create_a_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            with self.assertRaisesRegex(ValueError,"exact approved change"):
                self.prepare(folder,{"edits":[{"path":"studio/core.py","before":"before","after":"after"}],
                                     "test_focus":"Observe keyboard focus."})
            self.assertFalse(list(folder.rglob("contract.json")))


class LocalModelFallbackTests(unittest.TestCase):
    def test_selects_installed_fallback_without_lifting_size_limit(self):
        config = {"roles": {"Sc0rDev": [
            {"name": "primary", "capabilities": ["edit"]},
            {"name": "too-large", "capabilities": ["edit"]},
            {"name": "fallback", "capabilities": ["edit"]},
        ]}}
        provider = Mock()
        provider.models.return_value = {"too-large": {"size": 15e9}, "fallback": {"size": 7e9}}
        self.assertEqual(configured_model(provider, config, "Sc0rDev", 10), "fallback")
        with self.assertRaises(ModelUnavailable):
            configured_model(provider, config, "Sc0rDev", 4)


class AutonomousLaunchLockTests(unittest.TestCase):
    def test_second_launch_reports_existing_worker_without_starting_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            printed = io.StringIO()
            with (lock(base/"autonomous-session.lock"),
                  patch.object(autonomous,"engine_for") as engine,
                  redirect_stdout(printed)):
                result = autonomous.run_loop(Path("."),base,{})
            self.assertEqual(result["status"],"Autonomous development is already running")
            self.assertEqual(json.loads(printed.getvalue()),result)
            engine.assert_not_called()
            self.assertFalse((base/"monitor-autonomous.json").exists())

    def test_real_permission_failure_is_not_reported_as_an_existing_worker(self):
        with patch.object(Path,"open",side_effect=PermissionError(13,"Permission denied","session.lock")):
            with self.assertRaises(PermissionError):
                autonomous.run_loop(Path("."),Path("runs"),{})

    def test_lock_does_not_relabel_a_permission_failure_from_protected_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PermissionError):
                with lock(Path(tmp)/"test.lock"):
                    raise PermissionError(13,"Permission denied","private-file")
