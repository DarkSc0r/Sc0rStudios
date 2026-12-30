"""Loopback monitoring with optional authenticated Tailscale Serve access."""
from collections import deque
from functools import lru_cache
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import re
from struct import pack
from threading import Lock
import time
import zlib

from . import autonomous_policy
from .monitor_status import snapshot
from .resources import LockBusy, lock
from .roadmap import Queue

ASSETS = Path(__file__).with_name("monitor_web")
PAGES = {"/", "/queue", "/roadmap", "/activity", "/checkpoints", "/models", "/resources", "/settings", "/more"}
STATIC = {"/status.js": ("status.js", "text/javascript"),
          "/monitor.css": ("monitor.css", "text/css"),
          "/monitor.webmanifest": ("manifest.json", "application/manifest+json")}

ICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-label="Sc0rDev">\n<rect width="512" height="512" rx="32" fill="#141618"/>\n<path d="M172 139h222l-28 93H144zm-33 126h222l-28 93H111z" fill="#FF9000"/>\n</svg>'


@lru_cache(maxsize=2)
def home_icon(size):
    """Render the existing monitor mark to the two fixed home-screen sizes."""
    def chunk(tag, content):
        return pack(">I",len(content))+tag+content+pack(">I",zlib.crc32(tag+content))

    pixels = bytearray()
    for y in range(size):
        sy = (y+.5)*512/size
        pixels.append(0)
        for x in range(size):
            sx = (x+.5)*512/size
            offset = sy-139 if sy<250 else sy-265
            origin = 172 if sy<250 else 139
            left = origin-offset*28/93
            inside = 0<=offset<93 and left<=sx<left+222
            pixels.extend((255,144,0) if inside else (20,22,24))
    header = pack(">IIBBBBB",size,size,8,2,0,0,0)
    return bytes.fromhex("89504e470d0a1a0a")+chunk(b"IHDR",header)+chunk(b"IDAT",zlib.compress(pixels))+chunk(b"IEND",b"")


def remote_settings(config):
    remote = config.get("monitor_remote",{})
    host, login = remote.get("host",""), remote.get("owner_login","")
    if not host and not login:
        return None
    if (not isinstance(host,str) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,238}[a-z0-9])?[.]ts[.]net",host)
            or not isinstance(login,str) or not 3 <= len(login) <= 160
            or any(c.isspace() or c == "," for c in login)):
        raise ValueError("Set the exact Tailscale HTTPS host and owner login in private configuration")
    return host,login


def request_identity(headers, address, remote):
    if hasattr(headers,"get_all") and any(len(headers.get_all(key,[])) > 1
                                          for key in ("Host","Origin","Tailscale-User-Login")):
        return None
    host = headers.get("Host")
    origin = headers.get("Origin")
    if headers.get("Sec-Fetch-Site") == "cross-site":
        return None
    if host == address:
        if any(headers.get(key) for key in ("Tailscale-User-Login","X-Forwarded-Host","X-Forwarded-Proto")):
            return None
        return "local" if origin in {None,"http://"+address} else None
    if remote and host == remote[0] and origin in {None,"https://"+host}:
        login = headers.get("Tailscale-User-Login","")
        if hmac.compare_digest(login.encode("utf8"),remote[1].encode("utf8")):
            return "private"
    return None


def serve(base, port, config, *, controls=False, config_path=None):
    if not 1024 <= port <= 65535:
        raise ValueError("Dashboard port must be 1024–65535")
    address = f"127.0.0.1:{port}"
    remote = remote_settings(config)
    if controls and not remote:
        raise ValueError("Remote controls require an authenticated private-network owner")
    cache_guard = Lock()
    cached = None
    sampled = 0.0
    samples = deque(maxlen=90)
    launch_guard = Lock()
    worker = None

    def launch():
        nonlocal worker
        with launch_guard:
            current = autonomous_policy.plan(base)
            if (not config_path or current["paused"] or not current["authorized"]
                    or (worker and worker.poll() is None)):
                return False
            try:
                with lock(base/"autonomous-session.lock"):
                    pass
            except LockBusy:
                return False
            root = Path(Queue(base).state["repository"]).resolve()
            if not (root/".git").exists() or base.is_relative_to(root):
                return False
            argv = [sys.executable,"-m","sc0rdev","--config",str(config_path),"--state",str(base),
                    "autonomous","start","--repo",str(root),"--watch"]
            settings = {"creationflags":subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session":True}
            with (base/"autonomous-worker.log").open("a",encoding="utf8") as output:
                worker = subprocess.Popen(argv,cwd=Path(__file__).resolve().parents[1],stdin=subprocess.DEVNULL,
                                          stdout=output,stderr=subprocess.STDOUT,**settings)
            return True

    def status():
        nonlocal cached, sampled
        with cache_guard:
            if cached is None or time.monotonic() - sampled > 8:
                cached = snapshot(base,config["endpoint"])
                sampled = time.monotonic()
                if not samples or cached["updated"] > samples[-1]["at"]:
                    keys = ("cpu_percent", "gpu_busiest_engine_percent", "ram_percent", "vram_used_gb", "disk_free_gb")
                    samples.append({"at": cached["updated"], **{key: cached["resources"].get(key) for key in keys}})
            return {**cached, "samples": list(samples)}

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(20)
            super().setup()

        def send(self, content, mime):
            payload = content.encode("utf8") if isinstance(content,str) else content
            self.send_response(200)
            self.send_header("Content-Type",mime+"; charset=utf-8" if isinstance(content,str) else mime)
            self.send_header("Content-Length",str(len(payload)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            identity = request_identity(self.headers,address,remote)
            if not identity:
                self.send_error(403)
            elif self.path == "/monitor-icon.svg":
                self.send(ICON,"image/svg+xml")
            elif self.path in {"/monitor-icon-192.png","/monitor-icon-512.png"}:
                self.send(home_icon(192 if self.path.endswith("192.png") else 512),"image/png")
            elif self.path in PAGES or self.path in STATIC:
                name, mime = STATIC.get(self.path, ("index.html", "text/html"))
                try:
                    self.send((ASSETS / name).read_text(encoding="utf8"), mime)
                except OSError:
                    self.send_error(503, "Monitor files unavailable")
            elif self.path == "/api/status":
                try:
                    self.send(json.dumps({**status(),"controls":controls and identity=="private",
                                          "autonomous_local":bool(config_path) and identity=="local"}),"application/json")
                except (OSError,ValueError,KeyError):
                    self.send_error(503,"Queue status temporarily unavailable")
            else:
                self.send_error(404)

        def do_POST(self):
            nonlocal cached
            if self.path == "/api/local/autonomous/start":
                if (request_identity(self.headers,address,remote) != "local"
                        or self.headers.get("Origin") != "http://"+address
                        or self.headers.get("Content-Type") != "application/json"):
                    self.send_error(403)
                    return
                if self.headers.get("Content-Length") != "2" or self.rfile.read(2) != b"{}":
                    self.send_error(400)
                    return
                try:
                    if not launch():
                        self.send_error(409,"Autonomous policy, pause state or worker needs review")
                    else:
                        with cache_guard:
                            cached = None
                        self.send('{"started":true}',"application/json")
                except (ValueError,KeyError,OSError):
                    self.send_error(503,"Autonomous worker unavailable")
                return
            actions = {"/api/control/pause":True,"/api/control/resume":False}
            if (not controls or request_identity(self.headers,address,remote) != "private"
                    or self.headers.get("Origin") != "https://"+remote[0]
                    or self.path not in actions or self.headers.get("Content-Type") != "application/json"):
                self.send_error(403)
                return
            if self.headers.get("Content-Length") != "2" or self.rfile.read(2) != b"{}":
                self.send_error(400)
                return
            try:
                with lock():
                    queue = Queue(base)
                    paused = actions[self.path]
                    if queue.state["paused"] != paused:
                        queue.state["paused"] = paused
                        queue.save("pause" if paused else "resume",source="private-monitor")
                with cache_guard:
                    cached = None
                self.send(json.dumps({"paused":paused}),"application/json")
            except LockBusy:
                self.send_error(409,"Wait for the current task boundary")
            except (OSError,ValueError,KeyError):
                self.send_error(503,"Queue control temporarily unavailable")

        def log_message(self,*_):
            pass

    with ThreadingHTTPServer(("127.0.0.1",port),Handler) as server:
        print("Sc0rDev dashboard at http://"+address,flush=True)
        server.serve_forever()
