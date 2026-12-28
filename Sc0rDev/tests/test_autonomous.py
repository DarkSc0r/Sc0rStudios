import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from sc0rdev import autonomous, autonomous_policy as policy


class AutonomousPreparationTests(unittest.TestCase):
    def prepare(self, folder, response):
        key = "S01.05-focus-spacing"
        child,_,filename,changes = policy.SCOPES[key]
        before,after = changes[0]
        local = Mock()
        local.models.return_value = {autonomous.MODEL:{}}
        local.request.return_value = {"models":[]}
        local.generate.return_value = response,{"seconds":.01}
        with (patch.object(autonomous,"Ollama",return_value=local),
              patch.object(autonomous,"bind_files",return_value=({filename:(before,after)},{filename:after}))):
            return autonomous.prepare(Path("."),"baseline",folder,{"id":key},
                {"endpoint":"http://127.0.0.1:11434","timeout_seconds":90,"context_tokens":8192},
                {child:{"max_local_repairs":1}})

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
