from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import time
import webbrowser


def main() -> int:
    required = ("fastapi", "uvicorn", "PIL", "multipart")
    missing = [name for name in required if importlib.util.find_spec(name) is None]
    if missing:
        print("Studio needs its core Python packages. Run Setup-Studio.ps1 once.")
        print("Missing:", ", ".join(missing))
        return 2
    from . import core
    if not core.FFMPEG.is_file() or not core.FFPROBE.is_file():
        print("Install FFmpeg and FFprobe on PATH, or place them in the Tools folder. See START_HERE.md.")
        return 2
    if "--check" in sys.argv:
        core.init(recover_jobs=False)
        info = core.diagnostics()
        print("FFmpeg:", info["ffmpeg"])
        print("FFprobe:", info["ffprobe"])
        print("Ollama:", "running" if info["ollama"]["available"] else "not running")
        print("Local Whisper:", "ready" if info["whisper"]["available"] and
              info["whisper"]["local_model_exists"] else "not configured")
        return 0
    host, port = "127.0.0.1", 8765
    with socket.socket() as probe:
        if probe.connect_ex((host, port)) == 0:
            print(f"Port {port} is already in use. Studio may already be open at http://{host}:{port}")
            webbrowser.open(f"http://{host}:{port}")
            return 0
    def open_browser():
        for _ in range(50):
            with socket.socket() as check:
                if check.connect_ex((host, port)) == 0:
                    webbrowser.open(f"http://{host}:{port}")
                    return
            time.sleep(0.1)
    threading.Thread(target=open_browser, daemon=True).start()
    import uvicorn
    print(f"Dark Sc0r Studio: http://{host}:{port}")
    print("Keep this window open while Studio is processing.")
    from . import data_lock
    try:
        with data_lock.exclusive(core.DATA):
            uvicorn.run("studio.server:app", host=host, port=port, log_level="warning")
    except RuntimeError as exc:
        print(exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
