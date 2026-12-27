from pathlib import Path
import tempfile
import unittest
from sc0rdev import repository as repo, tasks
from sc0rdev.provider import Ollama


class SafetyTests(unittest.TestCase):
    def test_nonlocal_endpoints_are_rejected(self):
        for endpoint in ("https://example.org", "http://127.0.0.1@example.org", "http://10.0.0.1"):
            with self.assertRaises(ValueError):
                Ollama(endpoint, 30, 4096)

    def test_path_parser_rejects_escape_and_ntfs_reserved_names(self):
        for name in ("../file", "a/../file", "C:/file", "a\\file", "aux.md", "a/file:stream", "a/.git/file"):
            with self.assertRaises(ValueError):
                repo.relative(name)

    def test_patch_scope_and_unique_anchor(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"README.md").write_text("A\n")
            task = {"allowed":["README.md","SECURITY.md"],"forbidden":[]}
            patch = {"plan":"Update","review":"Check","edits":[{"path":"README.md","before":"A","after":"B"}]}
            self.assertEqual(tasks.prepare_patch(root,patch,task),{"README.md":"B\n"})
            patch["edits"][0]["before"] = "wrong"
            with self.assertRaises(ValueError):
                tasks.prepare_patch(root,patch,task)
            patch["edits"][0]["path"] = "SECURITY.md"
            with self.assertRaises(ValueError):
                tasks.prepare_patch(root,patch,task)

    def test_syntax_gate_rejects_invalid_python_without_running_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"example.py").write_text("value = 1\n")
            task = {"allowed":["example.py"],"forbidden":[]}
            patch={"plan":"Update","review":"Check","edits":[{"path":"example.py","before":"value = 1","after":"value = ("}]}
            with self.assertRaises(SyntaxError):
                tasks.prepare_patch(root,patch,task)

    def test_invalid_scope_and_high_risk_tasks_are_rejected(self):
        import json
        path = Path(__file__).parents[1]/"tasks"/"studio-import.json"
        task = json.loads(path.read_text())
        tasks.validate_task(task)
        task["risk"] = "high"
        with self.assertRaises(ValueError):
            tasks.validate_task(task)

    def test_bounded_repair_and_rollback_preserve_user_files(self):
        import json
        from unittest.mock import patch
        if not repo.GIT:
            self.skipTest("Git is required")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base/"repo"
            source.mkdir()
            repo.git(source,"init","-q")
            (source/"README.md").write_text("Alpha\n")
            repo.git(source,"add","README.md")
            repo.git(source,"-c","user.name=Fixture","-c","user.email=fixture@localhost","commit","-qm","fixture")
            (source/"unrelated.txt").write_text("user work")
            task = json.loads((Path(__file__).parents[1]/"tasks/studio-import.json").read_text())
            task.update(id="repair-fixture",allowed=["README.md"],required_tests=[],permitted_commands=[],
                        acceptance=[{"path":"README.md","op":"contains","text":"Beta"}])
            model = {"name":"local-test","capabilities":["edit"]}
            config = {"endpoint":"http://127.0.0.1:11434","timeout_seconds":20,
                      "context_tokens":4096,"roles":{"Sc0rDocs":[model]}}
            responses = [({"plan":"Bad anchor","review":"retry","edits":[
                {"path":"README.md","before":"Missing","after":"Beta"}]},{}),
                ({"plan":"Exact anchor","review":"checked","edits":[
                {"path":"README.md","before":"Alpha","after":"Beta"}]}, {})]
            runs = base/"runs"
            runs.mkdir()
            with patch.object(tasks,"check",return_value=({"model_gb":10},{})), patch.object(tasks,"Ollama") as stub:
                stub.return_value.models.return_value = {"local-test":{"size":1}}
                stub.return_value.request.return_value = {"models":[]}
                stub.return_value.generate.side_effect = responses
                result = tasks.run(source,task,config,runs)
            self.assertEqual(result["state"],"Awaiting approval")
            self.assertEqual([x["outcome"] for x in result["attempts"]],["failed","passed"])
            folder = runs/task["id"]
            tasks.rollback(folder/"worktree",folder,result["baseline"])
            self.assertEqual((folder/"worktree"/"README.md").read_text(),"Alpha\n")
            self.assertEqual((source/"unrelated.txt").read_text(),"user work")


if __name__ == "__main__":
    unittest.main()
