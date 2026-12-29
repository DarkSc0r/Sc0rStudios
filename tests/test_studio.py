from __future__ import annotations

import json
import sqlite3
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from studio import core, local_ai, media, watcher


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        core.init()

    def test_infowriter_timestamp_matching(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "markers.txt"
            path.write_text("EVENT:START RECORDING @ 2026-01-01 12:00:00\n"
                            "HOTKEY:Potential Short @ 2026-01-01 12:00:12\n"
                            "0:00:12 Record Time Marker\n", encoding="utf-8")
            data = {"assets": [
                {"id": "recording", "name": "recording.mkv", "kind": "video", "recording_start_local":
                 "2026-01-01 12:00:00", "media": {"duration": 30}},
                {"id": "log", "kind": "marker", "path": str(path)}]}
            match = core.match_markers(data)
            self.assertEqual(len(match), 1)
            self.assertEqual(match[0]["asset_id"], "recording")
            self.assertEqual(match[0]["offset"], 12)
            candidate = core.candidates(data)[0]
            self.assertEqual(candidate["format"], "short")
            self.assertGreater(candidate["confidence"], 0.9)

    def test_export_dimensions_are_standard_16_by_9(self):
        for width, height, expected in [(1280, 720, (1280, 720, 30)),
                                        (1920, 1080, (1920, 1080, 60))]:
            data = {"assets": [{"kind": "video", "media": {
                "width": width, "height": height, "fps": expected[2]}}]}
            self.assertEqual(media.output_format(data), expected)

    def test_long_transcript_is_chunked(self):
        blocks = local_ai.chunks("A" * 35000, 9000)
        self.assertGreaterEqual(len(blocks), 4)
        self.assertTrue(all(len(block) <= 9000 for block in blocks))
        self.assertEqual("".join(blocks), "A" * 35000)

    def test_local_ai_retries_incomplete_json_and_caches_success(self):
        prompt = "unit-test-" + uuid.uuid4().hex
        responses = [{"done": True, "response": '{"moments":"invalid"}'},
                     {"done": True, "response": '{"moments":['},
                     {"done": True, "response": '{"moments":[]}'}]
        with (patch.object(local_ai, "selected_model", return_value="test-model"),
              patch("studio.resources.memory", return_value={"available_gb":16}),
              patch("studio.resources.vram_usage", return_value={"used_gb":0}),
              patch.object(local_ai, "_request", side_effect=responses) as request):
            self.assertEqual(local_ai.structured(prompt, ["moments"]), {"moments": []})
            self.assertEqual(request.call_count, 3)
            self.assertEqual(local_ai.structured(prompt, ["moments"]), {"moments": []})
            self.assertEqual(request.call_count, 3)

    def test_local_ai_defers_before_contacting_ollama_under_memory_pressure(self):
        with (patch("studio.resources.memory", return_value={"available_gb":4}),
              patch("studio.resources.vram_usage", return_value={"used_gb":0}),
              patch.object(local_ai,"_request") as request):
            with self.assertRaisesRegex(RuntimeError,"Insufficient free RAM"):
                local_ai.structured("memory-pressure-"+uuid.uuid4().hex,["moments"],model="test-model")
        request.assert_not_called()

    def test_large_model_is_not_selected_as_fallback(self):
        models = [{"name": "qwen3.8:27b", "size": 18_000_000_000},
                  {"name": "mimo-v2.6:9b", "size": 5_800_000_000}]
        with patch.object(local_ai, "installed_models", return_value=models), \
             patch.object(core, "settings", return_value={
                 "mode": "low_resource", "ollama_model": "qwen3.5:9b-q4_K_M"}):
            self.assertEqual(local_ai.selected_model(), "mimo-v2.6:9b")
            models.pop()
            self.assertIsNone(local_ai.selected_model())

    def test_missing_source_is_detected(self):
        data = {"assets": [{"path": str(Path(tempfile.gettempdir()) / "missing-studio-source.mkv"),
                            "media": {"size": 100}}]}
        with self.assertRaises(FileNotFoundError):
            core.check_sources(data)

    def test_interrupted_job_becomes_resumable(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(core, "DB", Path(folder) / "test.sqlite3"):
            core.init()
            with closing(sqlite3.connect(core.DB)) as db:
                db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           ("job", "project", "produce", "waiting_for_resources", "rough",
                            0.4, "Waiting", 3, None, "now", "now"))
                db.commit()
            core.init()
            with closing(sqlite3.connect(core.DB)) as db:
                state = db.execute("SELECT state FROM jobs WHERE id='job'").fetchone()[0]
            self.assertEqual(state, "paused")

    def test_watcher_does_not_import_files_present_at_start(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "old.mkv").write_bytes(b"already here")
            watcher._seen.clear()
            with patch.object(watcher.core, "probe", side_effect=AssertionError("unexpected import")):
                watcher._scan([Path(folder)], 0, False)
                watcher._scan([Path(folder)], 0, True)

    def test_watcher_imports_only_stable_valid_new_recording(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "new.mkv"
            file.write_bytes(b"closed recording")
            watcher._seen.clear()
            with patch.object(watcher.core, "probe", return_value={"duration": 10, "width": 1280}) as probe, \
                 patch.object(watcher.core, "run_capture") as decode, \
                 patch.object(watcher.core, "profiles", return_value=[{"id": "series"}]), \
                 patch.object(watcher.core, "create_project", return_value={"id": "project"}), \
                 patch.object(watcher.core, "add_paths") as imported, \
                 patch.object(watcher.jobs, "create") as launched:
                decode.return_value.returncode = 0
                watcher._scan([Path(folder)], 0, True)
                self.assertFalse(imported.called)
                watcher._scan([Path(folder)], 0, True)
                self.assertTrue(probe.called)
                imported.assert_called_once()
                launched.assert_called_once_with("project", "produce")

    def test_subtitle_cues_must_fit_video(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "captions.srt"
            path.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
            self.assertFalse(media.verify_subtitles(path, 3)["warnings"])
            self.assertTrue(media.verify_subtitles(path, 1)["warnings"])

    def test_one_timeline_does_not_repeat_overlapping_candidates(self):
        asset = {"id": "a", "path": "source.mkv", "name": "source.mkv"}
        base = {"asset_id": "a", "label": "Build", "confidence": .9, "evidence": ["Marker"]}
        candidate = {**base, "id": "first", "start": 0, "end": 12}
        duplicate = {**base, "id": "duplicate", "start": 3, "end": 15}
        another = {**base, "id": "later", "start": 18, "end": 25}
        plan = core.create_plan({"assets": [asset]}, [candidate, duplicate, another])
        self.assertEqual([clip["candidate_id"] for clip in plan["segments"]], ["first", "later"])

    def test_timestamp_link_prefers_unique_clean_source(self):
        source = {"id": "v", "kind": "video", "role": "vod",
                  "recording_start_local": "2026-01-01 12:00:04"}
        clean = {**source, "id": "g", "role": "clean", "media": {"duration": 40},
                 "recording_start_local": "2026-01-01 12:00:00"}
        data = {"assets": [source, clean], "audio_sync": {"v:g": {"offset": 3.9}}}
        self.assertEqual(core.gameplay_for(data, source, 2), (clean, 3.9))

    def test_fallback_remains_diagnostic(self):
        asset = {"id": "a", "path": "source.mkv", "name": "source.mkv"}
        clip = {"id": "clip", "asset_id": "a", "label": "Sample", "confidence": .25,
                "start": 10, "end": 15, "evidence": ["Sparse sample"]}
        self.assertEqual(core.create_plan({"assets": [asset]}, [clip])["production_quality"],
                         "diagnostic")

    def test_long_recording_prefers_marked_transcription_windows(self):
        from studio import jobs
        asset = {"media": {"duration": 36000}, "recording_start_local": "2026-01-02 12:00:00"}
        markers = [{"at_local": "2026-01-02 20:00:00", "confidence": .95},
                   {"at_local": "2026-01-02 20:00:20", "confidence": .95}]
        with patch.object(core, "match_markers", return_value=markers):
            self.assertEqual(jobs.transcription_windows({}, asset), [(28772, 28858)])

    def test_infowriter_preserves_multiple_recording_intervals(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "markers.txt"
            path.write_text("EVENT:START RECORDING @ 2026-01-02 12:00:00\n"
                            "EVENT:STOP RECORDING @ 2026-01-02 12:10:00\n"
                            "EVENT:START RECORDING @ 2026-01-02 12:15:00\n"
                            "HOTKEY:Potential Short @ 2026-01-02 12:15:07\n", encoding="utf-8")
            result = core.parse_infowriter(path)
            self.assertEqual(len(result["recording_sessions"]), 2)
            self.assertEqual(result["recording_sessions"][0]["end"], "2026-01-02 12:10:00")
            self.assertEqual(result["events"][-1]["recording_start_local"], "2026-01-02 12:15:00")

    def test_ollama_localhost_tries_ipv4_then_ipv6_without_proxy(self):
        import http.client
        from unittest.mock import Mock
        refused = Mock(sock=None)
        refused.connect.side_effect = ConnectionRefusedError()
        response = Mock(status=200)
        response.read.return_value = b'{"models":[{"name":"test:latest"}]}'
        reachable = Mock()
        reachable.getresponse.return_value = response
        with patch.object(http.client, "HTTPConnection", side_effect=[refused, reachable]) as connect:
            self.assertEqual(local_ai.installed_models(endpoint="http://localhost:11434"),
                             [{"name": "test:latest"}])
        self.assertEqual([call.args[0] for call in connect.call_args_list], ["127.0.0.1", "::1"])

    def test_ollama_response_timeout_reports_reachable_server(self):
        from unittest.mock import Mock
        connected = Mock()
        connected.getresponse.side_effect = TimeoutError()
        with patch.object(local_ai.http.client, "HTTPConnection", return_value=connected):
            status = local_ai.connection_status("http://127.0.0.1:11434")
        self.assertFalse(status["available"])
        self.assertTrue(status["reachable"])
        self.assertEqual(status["kind"], "response_timeout")

    def test_ollama_reports_load_and_generation_failures_separately(self):
        endpoint = "http://127.0.0.1:11434"
        models = {"available": True, "models": ["qwen:local"]}
        error = local_ai.OllamaError("response_timeout", "Timed out", reached=True)
        with patch.object(local_ai, "connection_status", return_value=models):
            with patch.object(local_ai, "_request", side_effect=error) as request:
                result = local_ai.test_inference(endpoint, "qwen:local", 75)
                self.assertEqual(result["phase"], "model_loading")
                self.assertEqual(request.call_args.kwargs["timeout"], 75)
            with patch.object(local_ai, "_request", side_effect=[{"done": True}, error]):
                result = local_ai.test_inference(endpoint, "qwen:local", 75)
                self.assertEqual(result["phase"], "inference")
                self.assertTrue(result["available"])
                self.assertFalse(result["passed"])

    def test_ollama_endpoint_accepts_loopback_only(self):
        self.assertEqual(local_ai.normalize_endpoint("http://[::1]:11999/"), "http://[::1]:11999")
        for bad in ("http://example.com", "http://127.0.0.1:0", "http://[::1]:11434/api/tags"):
            with self.assertRaises(ValueError):
                local_ai.normalize_endpoint(bad)

    def test_local_http_routes(self):
        import uvicorn
        from studio.server import app
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                               log_level="error"))
        worker = threading.Thread(target=server.run, daemon=True)
        worker.start()
        try:
            for _ in range(50):
                if server.started:
                    break
                time.sleep(0.1)
            self.assertTrue(server.started)
            base = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(base + "/", timeout=5) as response:
                self.assertIn(b"Dark Sc0r", response.read())
            with patch.object(local_ai, "connection_status", return_value={
                    "available": True, "reachable": True, "models": ["qwen:test"]}):
                for route in ("/api/bootstrap", "/api/diagnostics"):
                    with urllib.request.urlopen(base + route, timeout=10) as response:
                        self.assertEqual(response.status, 200)
                        self.assertIsInstance(json.load(response), dict)
                request = urllib.request.Request(base + "/api/ollama/connection", data=b"{}",
                                                 headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=5) as response:
                    self.assertEqual(json.load(response)["models"], ["qwen:test"])
            request = urllib.request.Request(
                base + "/api/projects/aaaaaaaaaaaa/revise",
                data=b'{"instruction":"Shorten the intro"}',
                headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(error.exception.code, 404)
            error.exception.close()
        finally:
            server.should_exit = True
            worker.join(5)


if __name__ == "__main__":
    unittest.main()
