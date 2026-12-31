"""Private loopback server owned by the Windows Studio window."""
import json
import os
from pathlib import Path
import socket
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    import uvicorn
    from studio import core, data_lock

    if len(os.environ.get("STUDIO_DESKTOP_TOKEN", "")) != 64:
        raise SystemExit("The desktop launcher must start this service.")
    if not core.FFMPEG.is_file() or not core.FFPROBE.is_file():
        raise SystemExit("Set the FFmpeg and FFprobe folder in Launcher Settings.")

    with data_lock.exclusive(core.DATA), socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        from studio.server import app
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1",
                                               log_level="warning", timeout_graceful_shutdown=8))
        def wait_for_window():
            sys.stdin.buffer.read(1)
            server.should_exit = True
        threading.Thread(target=wait_for_window, daemon=True).start()
        print(json.dumps({"port": listener.getsockname()[1]}), flush=True)
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
