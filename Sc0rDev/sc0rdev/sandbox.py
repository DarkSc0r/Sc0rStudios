"""Fail-closed Docker Linux validation; no shell, credential or writable host mount."""
from __future__ import annotations

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import uuid

from . import repository
from .browser_checks import RUN_BROWSER

POLICY = ("--network=none", "--read-only", "--cap-drop=ALL",
          "--security-opt=no-new-privileges=true", "--user=65532:65532",
          "--pids-limit=128", "--memory=1024m", "--memory-swap=1024m", "--cpus=2",
          "--log-driver=none", "--ipc=private",
          "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=256m,mode=1777")
CHECKS = {"studio-unittest","studio-browser"}
MONITOR_BROWSER_FILES = ("index.html", "status.js", "monitor.css")
MAX_SNAPSHOT = 16 * 1024 * 1024
PROBE = r"""
import os, pathlib, socket
from pathlib import Path
assert os.getuid() == 65532
status = dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
assert int(status['CapEff'].strip(), 16) == 0 and status['NoNewPrivs'].strip() == '1'
assert set(os.listdir('/sys/class/net')) == {'lo'}
assert not Path('/var/run/docker.sock').exists()
assert not Path('/run/desktop/mnt/host').exists()
path = Path('/sc0r-input/canary.txt')
assert path.read_text() == 'sc0rdev readonly probe'
for target in (path, Path('/sc0rdev-root-write')):
    try:
        target.write_text('failed')
    except OSError:
        pass
    else:
        raise AssertionError('write unexpectedly allowed')
Path('/tmp/writable').write_text('ok')
print('SC0RDEV_ISOLATION_OK')
"""
RUN_TESTS = r"""
import os, shutil, sys, unittest
from pathlib import Path
shutil.copytree('/sc0r-input', '/tmp/work')
os.chdir('/tmp/work')
sys.path.insert(0, '/tmp/work')
suite = unittest.defaultTestLoader.discover('tests')
if suite.countTestCases() < 1:
    raise SystemExit('No tests discovered')
raise SystemExit(not unittest.TextTestRunner().run(suite).wasSuccessful())
"""


class Blocked(RuntimeError):
    """A host isolation control is missing or failed. Never retry as a model error."""


class TestFailure(RuntimeError):
    """The sandbox worked, but the guest command failed."""


class Docker:
    def __init__(self, config):
        cfg = config.get("sandbox", {})
        if cfg.get("backend") != "docker-linux":
            raise Blocked("Configure the docker-linux backend before executing generated code")
        default = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Docker/Docker/resources/bin/docker.exe"
        cli = cfg.get("executable") or (str(default) if os.name == "nt" and default.is_file() else shutil.which("docker"))
        if not cli or not Path(cli).is_absolute() or not Path(cli).is_file():
            raise Blocked("Docker CLI is unavailable. No generated code was executed.")
        self.cli = str(Path(cli).resolve())
        self.endpoint = "npipe:////./pipe/dockerDesktopLinuxEngine" if os.name == "nt" else "unix:///var/run/docker.sock"
        image = cfg.get("image_id", "")
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
            raise Blocked("Set sandbox.image_id to an explicitly approved, already-installed image ID")
        self.image = image
        self.timeout = cfg.get("timeout_seconds", 120)
        if type(self.timeout) is not int or not 10 <= self.timeout <= 600:
            raise Blocked("Sandbox timeout must be between 10 and 600 seconds")
        self.base = [self.cli, "--host", self.endpoint]
        self.python = "/usr/local/bin/python"

    def _env(self, directory):
        env = {key: val for key,val in os.environ.items() if key.upper() in
               {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "TEMP", "TMP"}}
        env["DOCKER_CONFIG"] = str(directory)
        return env

    def _call(self, args, directory, timeout=20):
        try:
            result = subprocess.run([*self.base,*args], env=self._env(directory), cwd=directory,
                                    capture_output=True, timeout=timeout, text=True,
                                    encoding="utf-8", errors="replace")
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Blocked("The local Docker engine did not respond") from exc
        if result.returncode:
            raise Blocked("Docker refused the operation: " + result.stderr[-1400:])
        return result.stdout.strip()

    def _prepare(self, directory):
        engine = self._call(["info","--format","{{.OSType}}"],directory)
        if engine != "linux":
            raise Blocked("The sandbox requires a local Linux Docker engine")
        raw = self._call(["image","inspect",self.image],directory)
        image = json.loads(raw)[0]
        if image.get("Id") != self.image or image.get("Os") != "linux":
            raise Blocked("Local image identity or platform did not match")
        if image.get("Config",{}).get("Volumes"):
            raise Blocked("Use a validation image without declared volumes")

    def _execute(self, directory, script, timeout):
        source = directory/"input"
        if "," in str(source):
            raise Blocked("Sandbox staging directory cannot contain commas")
        name = "sc0rdev-" + uuid.uuid4().hex
        argv = ["create","--pull=never","--name",name,*POLICY,
                "--mount",f"type=bind,source={source},target=/sc0r-input,readonly",
                "--workdir=/tmp","--env=HOME=/tmp","--entrypoint="+self.python,
                self.image,"-IB","-c",script]
        identifier = self._call(argv,directory)
        if not re.fullmatch(r"[a-f0-9]{64}",identifier):
            self._call(["rm","-f",name],directory)
            raise Blocked("Docker returned an invalid container ID")
        result = None
        try:
            settings = json.loads(self._call(["inspect",identifier],directory))[0]
            host = settings["HostConfig"]
            mounts = settings["Mounts"]
            if (host["NetworkMode"] != "none" or not host["ReadonlyRootfs"] or host["Privileged"]
                    or host.get("Devices") or host.get("DeviceRequests")
                    or host.get("PidMode") == "host" or host.get("IpcMode") != "private"
                    or host.get("CapDrop") != ["ALL"] or host.get("CapAdd")
                    or not any(option in {"no-new-privileges", "no-new-privileges=true"}
                               for option in host.get("SecurityOpt", []))
                    or settings["Config"]["User"] != "65532:65532"
                    or host["Memory"] != 1073741824 or host["PidsLimit"] != 128
                    or host.get("NanoCpus") != 2000000000 or host["LogConfig"]["Type"] != "none"
                    or len([m for m in mounts if m["Type"] == "bind"]) != 1
                    or any(m["Destination"] not in {"/sc0r-input","/tmp"} or
                           m["Type"] not in {"bind","tmpfs"} or
                           (m["Type"] == "bind" and (m["RW"] or m["Destination"] != "/sc0r-input"))
                           for m in mounts)):
                raise Blocked("Docker did not report the required isolation controls")
            # Drain output but retain only its tail. No writable host volume or persistent container logging.
            proc = subprocess.Popen([*self.base,"start","-a",identifier],cwd=directory,
                                    env=self._env(directory),stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            tail = deque(maxlen=8)
            def drain():
                with proc.stdout as stream:
                    for chunk in iter(lambda: stream.read(4096),b""):
                        tail.append(chunk)
            reader = threading.Thread(target=drain,daemon=True)
            reader.start()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.wait(timeout=5)
                raise TestFailure("Sandbox check timed out") from exc
            except KeyboardInterrupt:
                proc.kill()
                proc.wait(timeout=5)
                raise
            reader.join(timeout=5)
            exited = json.loads(self._call(["inspect",identifier],directory))[0]["State"]
            if exited.get("Status") != "exited" or proc.returncode != exited.get("ExitCode"):
                raise Blocked("Could not verify the container exit status")
            result = (exited["ExitCode"], b"".join(tail).decode("utf-8","replace"))
        finally:
            self._call(["rm","-f",identifier],directory)
        return result

    def probe(self):
        with tempfile.TemporaryDirectory(prefix="sc0rdev-probe-") as tmp:
            directory = Path(tmp)
            self._prepare(directory)
            source = directory/"input"
            source.mkdir()
            (source/"canary.txt").write_text("sc0rdev readonly probe",encoding="ascii")
            outside = directory/"host-canary.txt"
            outside.write_text("unchanged",encoding="ascii")
            code,out = self._execute(directory,PROBE,30)
            if code or "SC0RDEV_ISOLATION_OK" not in out.splitlines() or outside.read_text() != "unchanged":
                raise Blocked("Live sandbox probe failed: " + out[-1000:])
        return {"backend":"docker-linux","image_id":self.image,
                "checks":["non-root","no capabilities","no new privileges","loopback only",
                          "readonly source","readonly root","guest-only temporary writes","no Docker socket"]}

    def invariant_status(self, tree, invariant):
        """Inspect the reviewed acceptance condition on the unmodified baseline."""
        from .development_checks import CHECKS as cases
        if invariant not in cases:
            raise Blocked("Unknown baseline invariant")
        self.probe()
        with tempfile.TemporaryDirectory(prefix="sc0rdev-invariant-") as tmp:
            directory = Path(tmp)
            source = directory/"input"
            source.mkdir()
            revision = snapshot(tree,source)
            script = ("import sys\nsys.path.insert(0, '/sc0r-input')\ntry:\n"
                      + " exec(" + repr(cases[invariant]) + ")\n"
                      + "except (AssertionError, KeyError, TypeError, ValueError):\n print('SC0R_BASELINE_GAP')\n"
                      + "else:\n print('SC0R_BASELINE_SATISFIED')\n")
            code,out = self._execute(directory,script,self.timeout)
        result = out.strip().splitlines()[-1:]
        if code or result not in (["SC0R_BASELINE_GAP"],["SC0R_BASELINE_SATISFIED"]):
            raise Blocked("Could not verify the development invariant on the baseline")
        return {"snapshot_sha256":revision,"satisfied":result==["SC0R_BASELINE_SATISFIED"]}

    def validate(self, tree, check, *, evidence=None, invariant=None):
        if check not in CHECKS:
            raise Blocked("No fixed sandbox adapter for " + check)
        proof = self.probe()
        with tempfile.TemporaryDirectory(prefix="sc0rdev-job-") as tmp:
            directory = Path(tmp)
            source = directory/"input"
            source.mkdir()
            proof["snapshot_sha256"] = snapshot(tree,source)
            if check == "studio-browser":
                # Only the monitor shipped with the trusted runner is checked here.
                # Do not copy any files from the candidate toolkit or private state.
                monitor = Path(__file__).with_name("monitor_web")
                if monitor.is_dir():
                    target = source / "monitor-ui"
                    target.mkdir()
                    for name in MONITOR_BROWSER_FILES:
                        (target / name).write_text(repository.read(monitor / name), encoding="utf8")
            if invariant and check != "studio-unittest":
                raise Blocked("Only the isolated unit runner accepts development invariants")
            code,out = self._execute(directory,RUN_BROWSER if check == "studio-browser" else RUN_TESTS,self.timeout)
            if code == 0 and invariant:
                from .development_checks import CHECKS as development_checks
                if invariant not in development_checks:
                    raise Blocked("No reviewed invariant for " + invariant)
                script = "import sys; sys.path.insert(0, '/sc0r-input')\n" + development_checks[invariant]
                code,details = self._execute(directory,script,self.timeout)
                out += details if code else "\nDevelopment invariant passed: " + invariant
        if evidence is not None:
            evidence.write_text(json.dumps({**proof,"exit_code":code,"output":out},indent=2),encoding="utf-8")
        if code != 0:
            raise TestFailure(out[-2500:] or f"Sandbox tests exited with status {code}")
        return proof



def engine_for(config, test):
    if test == "studio-browser":
        image = config.get("browser",{}).get("image_id")
        if not image:
            raise Blocked("The pinned browser validation image is unavailable")
        config = {**config,"sandbox":{**config["sandbox"],"image_id":image}}
        engine = Docker(config)
        engine.python = "/usr/bin/python3"
        return engine
    return Docker(config)

def snapshot(tree: Path, destination: Path) -> str:
    """Export a text-only subset of tracked files, with no Git internals or local files."""
    tracked = repository.git(tree,"ls-files","-z").split("\0")
    total = 0
    digest = hashlib.sha256()
    for name in sorted(filter(None,tracked)):
        top = name.split("/",1)[0]
        if top not in {"studio","tests","web","requirements.txt"}:
            continue
        if name == "tests/fixtures/episode00-review-markers.txt":
            continue  # Optional real-media smoke input is outside the standard test snapshot.
        path = repository.safe(tree,name,include_tests=True)
        if path.suffix not in {".py",".js",".css",".html",".txt",".json"}:
            raise Blocked("Unexpected file type in sandbox source")
        payload = path.read_bytes()
        repository.read(path)  # Reject apparent secrets, reparse points already checked above.
        total += len(payload)
        if total > MAX_SNAPSHOT:
            raise Blocked("Sandbox snapshot exceeds the size limit")
        target = destination/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(payload)
        digest.update(name.encode()+b"\0"+hashlib.sha256(payload).digest())
    if total == 0:
        raise Blocked("No eligible tracked files for sandbox validation")
    return digest.hexdigest()
