from collections import Counter
from email.message import Message
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sc0rdev.dashboard import home_icon, remote_settings, request_identity
from sc0rdev.notifications import message, tick
from sc0rdev.monitor_status import docker_status, ollama_status
from sc0rdev.telemetry import session


class MonitorTests(unittest.TestCase):
    def test_home_screen_icon_has_expected_dimensions(self):
        from struct import unpack

        for size in (192,512):
            png = home_icon(size)
            self.assertEqual(png[:8], bytes.fromhex("89504e470d0a1a0a"))
            self.assertEqual(unpack(">II",png[16:24]), (size,size))

    def test_private_auth_rejects_unknown_identity_origin_and_header_multiples(self):
        address = "127.0.0.1:8766"
        remote = ("work.tailnet.ts.net","owner@example.invalid")
        good = {"Host":remote[0],"Tailscale-User-Login":remote[1]}
        self.assertEqual(request_identity(good,address,remote),"private")
        self.assertIsNone(request_identity({"Host":remote[0]},address,remote))
        self.assertIsNone(request_identity({**good,"Tailscale-User-Login":"other@example.invalid"},address,remote))
        self.assertIsNone(request_identity({**good,"Origin":"https://other.invalid"},address,remote))
        self.assertIsNone(request_identity({**good,"Host":address},address,remote))
        self.assertIsNone(request_identity({**good,"Sec-Fetch-Site":"cross-site"},address,remote))
        duplicate = Message()
        for key,value in good.items():
            duplicate[key] = value
        duplicate["Host"] = address
        self.assertIsNone(request_identity(duplicate,address,remote))
        self.assertEqual(request_identity({"Host":address},address,remote),"local")
        self.assertIsNone(remote_settings({}))
        with self.assertRaises(ValueError):
            remote_settings({"monitor_remote":{"host":"example.invalid","owner_login":remote[1]}})

    def test_monitor_queries_ollama_only_for_process_status(self):
        with patch("sc0rdev.monitor_status.http.client.HTTPConnection") as factory:
            connection = factory.return_value
            response = connection.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"models":[{"name":"qwen3:8b"},{"name":"private/path"}]}'
            self.assertEqual(ollama_status("http://127.0.0.1:11434"),
                             {"state":"Online","models":["qwen3:8b"]})
            connection.request.assert_called_once_with("GET","/api/ps")

    def test_monitor_reports_docker_engine_and_actionable_offline_state(self):
        with (patch("sc0rdev.monitor_status.shutil.which",return_value="docker.exe"),
              patch("sc0rdev.monitor_status.subprocess.run",
                    return_value=subprocess.CompletedProcess(["docker.exe"],0,"linux\n","")) as run):
            self.assertEqual(docker_status(),{"state":"Online","message":
                "Docker Linux engine responds. Sc0rDev still requires a passing isolation probe before dispatch."})
            self.assertEqual(run.call_args.args[0],["docker.exe","info","--format","{{.OSType}}"])
        with (patch("sc0rdev.monitor_status.shutil.which",return_value="docker.exe"),
              patch("sc0rdev.monitor_status.subprocess.run",
                    side_effect=subprocess.TimeoutExpired("docker.exe",1.5))):
            result=docker_status()
            self.assertEqual(result["state"],"Unavailable")
            self.assertIn("Start Docker Desktop",result["message"])

    def test_standing_heartbeat_has_no_task_payload_or_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with session(base,"watcher") as update:
                update("Paused")
                data = json.loads((base/"monitor-watcher.json").read_text())
                self.assertEqual(data["status"],"Paused")
                self.assertEqual(set(data),{"mode","started","last_activity","heartbeat","status"})
            self.assertEqual(json.loads((base/"monitor-watcher.json").read_text())["status"],"Stopped")

    def test_notifications_baseline_and_dedup_never_emit_task_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            with (patch("sc0rdev.notifications.outcomes") as outcomes,
                  patch("sc0rdev.notifications.deliver") as send):
                outcomes.return_value = {"0:S01":"completed"}
                self.assertEqual(tick(base,"secret supplied only to transport"),0)
                send.assert_not_called()
                outcomes.return_value["1:private-task"] = "failed"
                self.assertEqual(tick(base,"secret supplied only to transport"),1)
                payload = send.call_args.args[1]
                self.assertEqual(payload,message(Counter(failed=1)))
                self.assertNotIn("private-task",json.dumps(payload))
                self.assertEqual(tick(base,"secret supplied only to transport"),0)
                send.assert_called_once()
