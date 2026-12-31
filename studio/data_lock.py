"""Lock the selected data directory for the life of a Studio server."""
from contextlib import contextmanager
from pathlib import Path
import os


@contextmanager
def exclusive(data: Path):
    data.mkdir(parents=True, exist_ok=True)
    with (data / ".studio-server.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Another Studio instance is using this data folder.") from exc
        else:
            import fcntl
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Another Studio instance is using this data folder.") from exc
        yield
