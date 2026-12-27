"""Opt-in real-media smoke test. Creates a separate Studio test project."""
from __future__ import annotations

import argparse
import json
import socket
import threading
import time
import urllib.request
import uuid
from pathlib import Path

import uvicorn

from studio import core
from studio.server import app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--narration", type=Path, required=True)
    parser.add_argument("--marker", type=Path)
    parser.add_argument("--recording-start")
    parser.add_argument("--commentary", type=Path)
    parser.add_argument("--session-fixture", type=Path)
    parser.add_argument("--resume-project")
    args = parser.parse_args()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                           log_level="error"))
    worker = threading.Thread(target=server.run, daemon=True)
    worker.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    if not server.started:
        raise RuntimeError("Local test server did not start")
    base = f"http://127.0.0.1:{port}"
    def request(path: str, payload: dict | None = None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(base + path, data=data,
                                     headers={"Content-Type": "application/json"} if data else {})
        with urllib.request.urlopen(req, timeout=60) as response:
            return json.load(response)
    def wait(job_id: str):
        for _ in range(360):
            job = request("/api/jobs/" + job_id)
            if job["state"] in {"complete", "failed", "cancelled"}:
                if job["state"] != "complete":
                    raise RuntimeError("Production failed: " + str(job.get("error")))
                return job
            time.sleep(0.5)
        raise TimeoutError("Production job exceeded 180 seconds")
    try:
        fixture = core.read_json(args.session_fixture, []) if args.session_fixture else []
        if args.resume_project:
            project_id = args.resume_project
        else:
            project = request("/api/projects", {"title": "Studio HTTP end-to-end smoke",
                                                 "series_id": "ftb_neotech_hardcore"})
            project_id = project["id"]
            test_project = core.project(project_id)
            test_project["is_test"] = True
            core.save_project(test_project)
            paths = [row["video"] for row in fixture] if fixture else [str(args.video.resolve(strict=True))]
            if args.marker:
                paths.append(str(args.marker.resolve(strict=True)))
            if args.commentary:
                paths.append(str(args.commentary.resolve(strict=True)))
            starts = ({row["video"]: row["start"] for row in fixture} if fixture else
                      {path: args.recording_start for path in paths} if args.recording_start else {})
            request(f"/api/projects/{project_id}/import", {"paths": paths, "recording_starts": starts})
            if args.commentary:
                test_project = core.project(project_id)
                for asset in test_project["assets"]:
                    if asset["kind"] == "video":
                        asset["role"] = "clean"
                    if asset["kind"] == "audio":
                        asset["role"] = "microphone"
                core.save_project(test_project)
            wait(request(f"/api/projects/{project_id}/produce", {})["id"])
        project = request(f"/api/projects/{project_id}")
        blocks = project["voice_blocks"]
        if not blocks:
            raise AssertionError("No voiceover blocks were requested")
        default_narration = args.narration.read_bytes()
        narration_files = {str(Path(row["video"]).resolve()): Path(row["narration"]) for row in fixture}
        sources = {asset["id"]: asset["path"] for asset in project["assets"]}
        selected = {clip["id"]: clip["asset_id"] for clip in project["candidates"]}
        automatic_job = None
        for block in blocks:
            if block.get("recording"):
                continue
            source_path = sources.get(selected.get(block.get("candidate_id")))
            narration = narration_files[source_path].read_bytes() if source_path in narration_files else default_narration
            boundary = "studio" + uuid.uuid4().hex
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                    f"filename=\"narration.media\"\r\nContent-Type: audio/mpeg\r\n\r\n").encode() + \
                narration + (f"\r\n--{boundary}--\r\n").encode()
            req = urllib.request.Request(
                base + f"/api/projects/{project_id}/voice/{block['id']}/recording",
                data=body, headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
            with urllib.request.urlopen(req, timeout=60) as response:
                saved = json.load(response)
            automatic_job = saved.get("production_job") or automatic_job
            if not Path(saved["recording"]).is_file():
                raise AssertionError("Voiceover upload did not create a playable file")
        wait((automatic_job or request(f"/api/projects/{project_id}/continue", {}))["id"])
        project = request(f"/api/projects/{project_id}")
        qa = project["qa"]["episode"]
        assert qa["full_decode_passed"] and (qa["media"]["width"], qa["media"]["height"]) \
            in {(1280, 720), (1920, 1080)}
        report = {"project_id": project_id, "status": project["status"],
                  "voiceover_blocks": len(blocks), "episode": {
                      "path": project["final_video"], "duration": qa["media"]["duration"],
                      "size": [qa["media"]["width"], qa["media"]["height"]],
                      "decoded": qa["full_decode_passed"],
                      "warnings": qa["technical_warnings"]},
                  "subtitles": project.get("subtitle_status"),
                  "shorts": len(project.get("shorts", [])),
                  "thumbnail_count": len(project.get("thumbnails", [])),
                  "started_final_automatically": bool(automatic_job),
                  "narration_generated": project["plan"].get("narration_generated", False),
                  "analysis_warnings": project.get("warnings", []),
                  "short_qa": project["qa"]["shorts"]}
        if args.recording_start or fixture:
            assert project["status"] == "ready_for_review", report
            assert project["shorts"] and all(clip["full_decode_passed"] for clip in project["qa"]["shorts"])
            assert project.get("subtitle_file") and all(clip.get("subtitle_file") for clip in project["shorts"])
        results = core.APP_ROOT / "tests" / "results"
        results.mkdir(exist_ok=True)
        core.atomic_json(results / ("e2e-multiclip.json" if fixture else "e2e-smoke.json"), report)
        print(json.dumps(report, indent=2))
    finally:
        server.should_exit = True
        worker.join(5)


if __name__ == "__main__":
    main()
