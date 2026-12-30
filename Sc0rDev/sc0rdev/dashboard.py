"""Loopback monitoring with optional authenticated Tailscale Serve access."""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import re
from threading import Lock
import time

from . import autonomous_policy
from .monitor_status import snapshot
from .resources import LockBusy, lock
from .roadmap import Queue

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sc0rDev monitoring</title>
<style>
:root{color-scheme:dark}body{font:16px system-ui;background:#202222;color:#fff4dc;margin:auto;max-width:70rem;padding:clamp(.8rem,4vw,2rem)}
h1{color:#ff9000;margin-bottom:.3rem}h2{font-size:1.05rem;color:#63d8eb;margin-top:.25rem}
main{display:grid;gap:.75rem;grid-template-columns:repeat(auto-fit,minmax(min(100%,20rem),1fr));margin-top:1rem}
section{background:#292c2d;border:1px solid #4a4d4d;border-radius:.4rem;padding:.75rem;min-width:0}
pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere;margin-bottom:.3rem}
small{color:#c7c7bc}button,select{font:inherit;padding:.6rem;margin:.3rem;border-radius:.3rem;max-width:100%;min-height:44px}
progress{display:block;width:100%;height:1rem;accent-color:#63d8eb;margin:.55rem 0}
summary{cursor:pointer;padding:.4rem 0;color:#63d8eb}
#task-history{margin:.4rem 0;padding-inline-start:1.25rem;overflow-wrap:anywhere}
#task-history li{padding:.4rem 0;border-top:1px solid #4a4d4d}
@media(max-width:500px){main{display:flex;flex-direction:column}section{padding:.65rem}pre{margin-top:.5rem}}
:focus-visible{outline:2px solid #63d8eb}.error{color:#ffac98}
</style><h1>Sc0rDev</h1><small id="stamp" role="status">Connecting to the monitor</small>
<div id="autonomous-launch" hidden><button type="button" id="start-autonomous">Start Autonomous Development</button><span id="launch-result" role="status"></span></div>
<div id="controls" hidden><button type="button" id="pause">Pause</button>
<button type="button" id="resume">Resume</button><span id="action" role="status"></span></div>
<main>
<section><h2>Development session</h2><pre id="session"></pre></section>
<section><h2>Current task</h2><pre id="active"></pre>
<label for="queue-progress">Prepared batch progress</label><progress id="queue-progress" max="1"></progress>
<small id="queue-counts"></small></section>
<section><h2>Autonomous roadmap</h2><pre id="upcoming"></pre>
<details open><summary>Root blockers</summary><pre id="policy-blocks"></pre></details></section>
<section><h2>Overall roadmap verification</h2><pre id="availability"></pre>
<details><summary>Browse formal roadmap</summary>
<label for="filter">Show status</label><select id="filter"><option>All</option></select><pre id="roadmap"></pre></details></section>
<section><h2>Resources</h2><pre id="resources"></pre></section>
<section><h2>Local Ollama</h2><pre id="ollama"></pre></section>
<section><h2>Recent activity</h2><pre id="activity"></pre></section>
<section><h2>Completed and parked work</h2>
<label for="history-filter">Task history</label><select id="history-filter">
<option value="all">All outcomes</option><option>Checkpointed</option><option>Set aside</option></select>
<ol id="task-history"></ol><small id="history-empty"></small>
<details><summary>Earlier checkpoints and job failures</summary><pre id="checkpoints"></pre></details></section>
<section><h2>Codex escalation requests</h2><pre id="escalations"></pre></section>
</main><script src="/status.js" defer></script></html>"""
SCRIPT = r"""
const by=id=>document.getElementById(id);
const put=(id,text)=>by(id).textContent=text;
const joined=items=>items.join(String.fromCharCode(10));
const lines=(items,format,empty)=>items.length?joined(items.map(format)):empty;
const when=t=>t?new Date(t*1000).toLocaleString():'Unavailable';
const runtime=t=>t===null?'Unavailable':Math.floor(t/3600)+'h '+Math.floor(t/60)%60+'m '+t%60+'s';
let latest, last=null, pending=false;
function linkState(text,error=false){
  put('stamp',text);by('stamp').classList.toggle('error',error);
}
function roadmap(){
  if(!latest)return;
  const status=by('filter').value;
  put('roadmap',lines(latest.roadmap.filter(t=>status==='All'||t.status===status),
    t=>t.id+' · '+t.status+(t.blocked_by.length?' ← '+t.blocked_by.join(', '):''),'No items'));
}
function taskHistory(){
  if(!latest)return;
  const filter=by('history-filter').value;
  const entries=latest.history.filter(t=>filter==='all'||t.status===filter);
  const nodes=entries.map(t=>{
    const item=document.createElement('li');
    const body=document.createElement('small');
    item.textContent=t.id+' · '+t.status;
    body.textContent=[t.at?when(t.at):'',t.commit||''].filter(Boolean).join(' · ');
    if(body.textContent)item.append(document.createElement('br'),body);
    return item;
  });
  by('task-history').replaceChildren(...nodes);
  put('history-empty',entries.length?'':'No matching task outcomes');
}
by('filter').onchange=roadmap;
by('history-filter').onchange=taskHistory;
async function refresh(){
  try{
    const response=await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(15000)});
    if(!response.ok)throw Error('Monitor unavailable');
    const s=await response.json();latest=s;last=Date.now()/1000;
    linkState('Connected · updated '+when(s.updated));
    put('session',joined([s.session.status,s.session.watcher_online?'Watcher online':'Watcher offline','Runtime '+runtime(s.session.runtime_seconds),'Last activity '+when(s.session.last_activity)]));
    put('active',lines(s.active,t=>t.id+' · '+t.stage+' · '+t.attempts+' attempts',s.worker_detail||'No active task'));
    const current=s.development_active||[];
    if(current.length)put('active',lines(current,t=>t.workstream+' · '+t.id+' · '+t.stage+
      ' · '+runtime(t.elapsed_seconds),'No active development'));
    const progress=s.queue_progress;
    by('queue-progress').max=Math.max(progress.scoped,1);
    by('queue-progress').value=progress.finished;
    by('queue-progress').hidden=!progress.scoped;
    by('queue-progress').previousElementSibling.hidden=!progress.scoped;
    put('queue-counts',progress.scoped?progress.completed+' checkpointed · '+progress.parked+
        ' parked · '+progress.scoped+' in this batch · '+progress.eligible+' eligible to prepare':'No bound tasks');
    taskHistory();
    put('availability',joined([(s.counts.Verified||0)+' / '+s.roadmap.length+' roadmap entries verified',
      Object.entries(s.counts).map(([k,v])=>k+' '+v).join(' · '),
      s.ready.length+' dispatch-ready · '+s.review_remaining+' approved drafts remaining',
      ...s.roadmap.filter(t=>t.status==='Release hold').map(t=>t.id+' release hold active')]));
    const selected=by('filter').value;
    by('filter').replaceChildren(...['All',...Object.keys(s.counts)].map(k=>new Option(k,k)));
    by('filter').value=[...by('filter').options].some(o=>o.value===selected)?selected:'All';
    roadmap();
    put('resources',joined(Object.entries(s.resources).map(([k,v])=>k.replaceAll('_',' ')+': '+v))||'Telemetry unavailable');
    const bench=s.implementation_benchmark;
    put('ollama',joined([s.ollama.state,s.ollama.inference,...s.ollama.models,
        bench?bench.passed+' / '+bench.attempts+' implementation attempts passed · '+bench.inference_seconds+'s measured inference':'']));
    put('activity',lines(s.events,e=>when(e.at)+' · '+e.activity+(e.id?' · '+e.id:''),'No recent activity'));
    put('checkpoints',lines([...s.checkpoints,...s.tasks.filter(t=>['Failed','Blocked','Escalated'].includes(t.stage))],
       t=>t.id+' · '+(t.status||t.stage)+(t.commit?' · '+t.commit:''),'No recent outcomes'));
    put('escalations',lines(s.escalations,t=>t.id+' · '+t.stage+' · Review in Sc0rDev','No requests'));
    const auto=s.autonomous;
    by('autonomous-launch').hidden=!s.autonomous_local;
    by('start-autonomous').disabled=pending||s.paused||auto.running||!auto.authorized;
    const ready=auto.availability||{};
    const estimate=auto.workload;
    put('upcoming',joined([estimate?.samples?Math.ceil(estimate.estimated_ready_seconds/60)+
      ' min estimated ready work from '+estimate.samples+' checkpoints':'',
      Object.entries(ready).map(([status,count])=>status+' '+count).join(' · '),
      lines(auto.items.filter(t=>!['Checkpointed','Set aside'].includes(t.status)).slice(0,8),t=>t.id+' · '+t.title+' · '+t.status+
        ((t.blocked_by||[]).length?' ← '+t.blocked_by.join(', '):''),'No outstanding autonomous work')]));
    const roots=auto.root_blockers||{};
    const release=roots.approvals?.release_hold||[];
    put('policy-blocks',joined([
      roots.approvals?.s01_development?'S01 development evidence accepted':'S01 development evidence pending',
      ...release.map(id=>id+' · stable release hold'),
      ...Object.entries(roots.development_roots||{}).map(([id,count])=>id+' · '+count+' prepared tasks waiting'),
      ...Object.entries(roots.verification_roots||{}).filter(([id])=>!release.includes(id)).map(([id,count])=>id+' · '+count+' formal entries')
    ]));
    by('controls').hidden=!s.controls;
    by('pause').disabled=pending||s.paused;
    by('resume').disabled=pending||!s.paused;
  } catch(_){
    linkState((navigator.onLine?'Connection lost':'Phone offline')+(last?' · last update '+when(last):''),true);
    by('pause').disabled=true;by('resume').disabled=true;by('start-autonomous').disabled=true;
  }
  setTimeout(refresh,5000);
}
for(const verb of ['pause','resume'])by(verb).onclick=async()=>{
  if(pending)return;
  pending=true;by('pause').disabled=true;by('resume').disabled=true;
  try{
    const response=await fetch('/api/control/'+verb,{method:'POST',headers:{'Content-Type':'application/json'},
      body:'{}',signal:AbortSignal.timeout(5000)});
    put('action',response.ok?'Queue status updated.':
        response.status===409?'A task is running. Retry after it reaches a task boundary.':'Control request rejected.');
  }catch(_){put('action','Connection lost. Check status before retrying.');}
  finally{pending=false;}
};
by('start-autonomous').onclick=async()=>{
  if(pending)return;
  pending=true;by('start-autonomous').disabled=true;
  try{
    const response=await fetch('/api/local/autonomous/start',{method:'POST',headers:{'Content-Type':'application/json'},
      body:'{}',signal:AbortSignal.timeout(8000)});
    put('launch-result',response.ok?'Autonomous worker started.':
        response.status===409?'Check the policy, pause state, and existing worker.':'Start request rejected.');
  }catch(_){put('launch-result','Connection lost. Check autonomous status before retrying.');}
  finally{pending=false;}
};
refresh();
"""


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
            return cached

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(20)
            super().setup()

        def send(self, content, mime):
            payload = content.encode("utf8")
            self.send_response(200)
            self.send_header("Content-Type",mime+"; charset=utf-8")
            self.send_header("Content-Length",str(len(payload)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            identity = request_identity(self.headers,address,remote)
            if not identity:
                self.send_error(403)
            elif self.path == "/":
                self.send(PAGE,"text/html")
            elif self.path == "/status.js":
                self.send(SCRIPT,"text/javascript")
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
