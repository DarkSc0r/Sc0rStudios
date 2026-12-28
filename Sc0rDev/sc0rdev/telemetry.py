"""Local watcher heartbeat, including long Docker and Ollama steps."""
from contextlib import contextmanager
from threading import Event, Lock, Thread
import time

from .tasks import write_json


@contextmanager
def session(base, mode):
    base.mkdir(parents=True,exist_ok=True)
    state = {"mode":mode,"started":int(time.time()),"last_activity":int(time.time()),
             "status":"Starting"}
    path = base/("monitor-"+mode+".json")
    stop, guard = Event(), Lock()

    def save(status=None):
        with guard:
            now = int(time.time())
            if status is not None and status != state["status"]:
                state.update(status=status,last_activity=now)
            state["heartbeat"] = now
            write_json(path,state)

    def beat():
        while not stop.wait(8):
            try:
                save()
            except OSError:
                pass  # Monitoring must not stop development.

    try:
        save()
    except OSError:
        pass
    thread = Thread(target=beat,daemon=True)
    thread.start()
    try:
        def update(status):
            try:
                save(status)
            except OSError:
                pass
        yield update
    finally:
        stop.set()
        thread.join()
        try:
            save("Stopped")
        except OSError:
            pass
