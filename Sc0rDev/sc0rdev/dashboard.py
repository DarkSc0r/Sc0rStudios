"""Read-only local Sc0rDev status. Future remote transport can reuse snapshot()."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import shutil
import time
from pathlib import Path

from . import expansion
from .roadmap import Queue
from .resources import windows_metrics
from .review_batch import SCOPES

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sc0rDev dashboard</title>
<style>
body{font:16px system-ui;background:#202222;color:#fff4dc;margin:auto;max-width:68rem;padding:2rem}
h1{color:#ff9000}h2{font-size:1.05rem;color:#63d8eb}
section{background:#292c2d;border:1px solid #4a4d4d;border-radius:.4rem;margin:1rem 0;padding:.5rem 1rem}
pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;color:inherit}small{color:#c7c7bc}
</style><h1>Sc0rDev dashboard</h1><small id="stamp" role="status">Loading local status</small>
<section><h2>Queue availability</h2><pre id="availability"></pre></section>
<section><h2>Active and recent work</h2><pre id="work"></pre></section>
<section><h2>Resources</h2><pre id="resources"></pre></section>
<section><h2>Checkpoints and blockers</h2><pre id="checkpoints"></pre></section>
<script src="/status.js" defer></script></html>"""
SCRIPT = r"""
const put=(id,text)=>document.getElementById(id).textContent=text;
const lines=(items,format,empty)=>items.length?items.map(format).join('\n'):empty;
async function refresh(){
  try{
    const response=await fetch('/api/status',{cache:'no-store'});
    if(!response.ok)throw Error('Status unavailable');
    const s=await response.json();
    put('stamp','Updated '+new Date(s.updated*1000).toLocaleTimeString());
    put('availability',[s.paused?'Original watcher paused':'Original watcher enabled',s.availability,
      ...s.holds.map(h=>h.id+': '+h.reason)].join('\n'));
    put('work',lines(s.tasks,t=>t.id+' · '+t.stage+' · '+t.attempts+' attempts','No task records'));
    put('resources',Object.entries(s.resources).map(([k,v])=>k.replaceAll('_',' ')+': '+v).join('\n'));
    put('checkpoints',lines(s.checkpoints,t=>t.id+' · '+t.status+(t.commit?' · '+t.commit:'')+(t.reason?' · '+t.reason:''),'No checkpoints'));
  }catch(error){put('stamp',error.message);}
  setTimeout(refresh,5000);
}
refresh();
"""


def read(path):
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else {}


def snapshot(base):
    queue = Queue(base)
    standing = read(base/"unattended-s01"/"state.json").get("items",{})
    active_states = {"Planning","Implementing","Repairing","Testing","Reviewing","Deferred"}
    tasks = []
    for folder in (base,base/"unattended-s01",base/"review-v020"):
        if not folder.is_dir():
            continue
        for path in folder.glob("*/state.json"):
            if path.is_symlink() or not path.resolve().is_relative_to(base):
                continue
            state = read(path)
            if "id" in state:
                tasks.append({"id":state["id"],"stage":state.get("state","Unknown"),
                              "attempts":len(state.get("attempts",[])),"updated":path.stat().st_mtime})
    tasks.sort(key=lambda item:(item["stage"] in active_states,item["updated"]),reverse=True)
    ready = [key for key,entry in queue.entries.items() if entry.get("state") in {"Authorized","Running"}
             and not queue.dispatch_blockers(key,entry)]
    availability = f"{len(ready)} roadmap scopes ready"
    if (base/expansion.CATALOG).is_file():
        plan = expansion.preview(base)
        groups = plan["other_children"]
        pending = sum(item["status"] == "Pending" for item in plan["review_packets"])
        availability += f" · {pending} review packets pending · {groups['parent_dependencies']} expansion children blocked by dependencies"
    review_state = read(base/"review-v020"/"state.json")
    review_items = review_state.get("items",{})
    if review_state:
        availability += f" · {len(set(SCOPES)-set(review_items))} approved implementation drafts remaining"
    return {"updated":int(time.time()),"paused":queue.state["paused"],"availability":availability,
            "holds":[{"id":k,"reason":v} for k,v in queue.state.get("release_holds",{}).items()],
            "resources":{"disk_free_gb":round(shutil.disk_usage(base).free/1e9,2),**windows_metrics()},
            "tasks":tasks[:15],"checkpoints":[{"id":k,"status":v["status"],"commit":v.get("commit","")[:8],
                                              "reason":"Scope or validation blocked; inspect the local task report" if v["status"] == "Set aside" else ""}
                                             for k,v in {**standing,**review_items}.items()]}


def serve(base: Path, port: int):
    if not 1024 <= port <= 65535:
        raise ValueError("Dashboard port must be 1024–65535")
    address = f"127.0.0.1:{port}"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if (self.headers.get("Host") != address
                    or self.headers.get("Origin") not in {None,"http://"+address}
                    or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                self.send_error(403)
                return
            if self.path == "/":
                content, mime = PAGE,"text/html"
            elif self.path == "/status.js":
                content, mime = SCRIPT,"text/javascript"
            elif self.path == "/api/status":
                try:
                    content, mime = json.dumps(snapshot(base)),"application/json"
                except (OSError,ValueError,KeyError):
                    self.send_error(503,"Queue state is temporarily unavailable")
                    return
            else:
                self.send_error(404)
                return
            payload = content.encode("utf8")
            self.send_response(200)
            self.send_header("Content-Type",mime+"; charset=utf-8")
            self.send_header("Content-Length",str(len(payload)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1",port),Handler) as server:
        print("Sc0rDev dashboard at http://"+address,flush=True)
        server.serve_forever()
