"use strict";
const names={"/":"Overview","/queue":"Development queue","/roadmap":"Roadmap","/activity":"Live activity",
  "/checkpoints":"Checkpoints","/models":"Model performance","/resources":"System resources","/settings":"Settings","/more":"More"};
const paths={
  overview:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  queue:"M8 5h13 M8 12h13 M8 19h13 M3 5h.01 M3 12h.01 M3 19h.01",
  roadmap:"M6 4h4v4H6z M14 16h4v4h-4z M8 8v8a2 2 0 0 0 2 2h4 M8 12h8l3-3",
  activity:"M2 12h5l3-7 4 14 3-7h5",
  more:"M4 12h.01 M12 12h.01 M20 12h.01",
  checkpoints:"M6 4h12v17l-6-4-6 4z M9 10l2 2 4-4",
  models:"M7 7h10v10H7z M3 8h4 M3 16h4 M17 8h4 M17 16h4 M8 3v4 M16 3v4 M8 17v4 M16 17v4 M10 10h4v4h-4z",
  resources:"M4 19V5 M4 19h16 M8 16v-4 M12 16V8 M16 16V5 M20 16v-6",
  settings:"M4 6h16 M4 12h16 M4 18h16 M8 4v4 M15 10v4 M10 16v4"
};
function icon(name){
  const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg");
  svg.setAttribute("class","icon");svg.setAttribute("viewBox","0 0 24 24");svg.setAttribute("aria-hidden","true");
  const path=document.createElementNS(ns,"path");
  path.setAttribute("d",paths[name]);svg.append(path);
  return svg;
}
const route=location.pathname;
const by=id=>document.getElementById(id);
const text=(tag,value,cls)=>{
  const node=document.createElement(tag);
  node.textContent=value;
  if(cls)node.className=cls;
  return node;
};
const append=(parent,...nodes)=>{parent.append(...nodes.filter(Boolean));return parent;};
const group=(cls,...nodes)=>append(text("div","",cls),...nodes);
const panel=(label,...nodes)=>append(text("section",""),text("h2",label),...nodes);
const note=value=>text("p",value,"muted");
const stat=(label,value,hint,tone="")=>append(text("div","","stat "+tone),text("small",label),text("strong",value),hint&&text("small",hint));
const shortClock=stamp=>stamp?new Date(stamp*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",second:"2-digit"}):"";
const clock=stamp=>stamp?new Date(stamp*1000).toLocaleString():"Unavailable";
const elapsed=seconds=>!Number.isFinite(seconds)?"Unavailable":seconds>=3600?
  Math.floor(seconds/3600)+"h "+Math.floor(seconds%3600/60)+"m":Math.floor(seconds/60)+"m "+Math.floor(seconds%60)+"s";
const link=(label,url)=>{const a=text("a",label);a.href=url;return a;};
const list=(entries,make,empty="No matching entries")=>entries.length?
  append(text("ul","","rows"),...entries.map(entry=>append(text("li",""),...make(entry)))):note(empty);
const matches=(...parts)=>parts.join(" ").toLowerCase().includes(by("search").value.trim().toLowerCase());
const tone=value=>["Checkpointed","Verified","Active","Completed"].includes(value)?"good":
  ["Set aside","Failed","Blocked","Release hold","Watcher offline"].includes(value)?"bad":
  ["Ready","Ready reserve","Preparing","Paused","Waiting for resources"].includes(value)?"warn":"";
const badge=value=>text("span",value,"tag "+tone(value));
let latest, connected=false, pending=false, last=0, rendered=0, historyLimit=16;
const openDetails=new Set();
function details(key,title,...nodes){
  const block=append(text("details",""),text("summary",title),...nodes);
  block.dataset.detail=key;block.open=openDetails.has(key);
  block.addEventListener("toggle",()=>block.open?openDetails.add(key):openDetails.delete(key));
  return block;
}
const pages={
  "/":s=>{
    const a=s.autonomous.availability||{}, w=s.autonomous.workload||{};
    const gates=s.roadmap.filter(r=>r.kind==="gate"), verified=gates.filter(g=>g.status==="Verified").length;
    const hold=s.autonomous.root_blockers?.approvals?.release_hold||[];
    const formal=append(text("section","","formal"),append(text("span",""),
      text("strong",verified+" / "+gates.length+" milestones verified"),text("small",hold.length?" · Release hold active":"")),
      link("Roadmap","/roadmap"));
    const system=panel("Resources");
    system.replaceChildren(append(text("div","","panel-head"),text("h2","Resources"),link("All resources","/resources")),
      group("mini-grid",graph(s,"CPU","cpu_percent","%",100,true),
        graph(s,"GPU engine","gpu_busiest_engine_percent","%",100,true),graph(s,"RAM","ram_percent","%",100,true)));
    const activity=panel("Recent activity");
    activity.replaceChildren(append(text("div","","panel-head"),text("h2","Recent activity"),link("View activity","/activity")),
      list(s.events.slice(0,3),e=>[text("strong",[e.activity,e.id].filter(Boolean).join(" · ")),text("small",shortClock(e.at))],"No recent activity"));
    const services=panel("Local service health",list(Object.entries(s.dependencies||{}),
      ([name,dependency])=>[text("strong",name.toUpperCase()),badge(dependency.state),note(dependency.message)],
      "Dependency status is unavailable"));
    return [execution(s),group("stats",
      stat("Checkpointed",a.Checkpointed||0,null,"cyan"),stat("Ready",(a.Ready||0)+(a["Ready reserve"]||0),
        w.samples?elapsed(w.estimated_ready_seconds)+" estimated":null,"accent"),
      stat("Parked",a["Set aside"]||0),stat("Running",(a.Running||0)+(a.Preparing||0)+(a.Reviewing||0))),
      formal,group("grid",system,activity,services)];
  },
  "/queue":s=>{
    const a=s.autonomous, w=a.workload||{}, p=a.planning;
    const tasks=a.items.filter(x=>!["Checkpointed","Already satisfied","Set aside"].includes(x.status)&&matches(x.id,x.title,x.status));
    return [
      group("stats",stat("Ready to run",w.ready??0),stat("Estimated workload",elapsed(w.estimated_ready_seconds),
        (w.samples||0)+" measured "+(w.basis||"checkpoints")),stat("Completed in current batch",s.queue_progress.completed+" / "+s.queue_progress.scoped)),
      panel("Eligible and waiting",list(tasks,t=>[details("queue-"+t.id,t.title,badge(t.status),
        note([t.id,...(t.blocked_by||[]).map(x=>"Requires "+x)].join(" · ")))])),
      p&&panel("Contract planning",note(p.contracts+" reviewed contracts · "+p.review_only+" review-only"),
        note(p.admitted+" admitted · "+p.eligible+" eligible for planning · "+p.exhausted+" planning budgets exhausted"),
        note(p.completed+" checkpointed · "+p.implementation_parked+" implementation scopes parked"),
        (p.verified_prerequisites||[]).length&&note("Verified prerequisites · "+p.verified_prerequisites.join(", ")),
        list(p.recent_proposals.slice().reverse(),item=>[text("strong",item.child),badge(item.status),
          text("small",item.seconds+"s · "+clock(item.at))],"No planning proposals yet")),
      p?.decomposition?.length&&details("reviewed-interfaces","Reviewed interfaces",...p.decomposition
        .filter(contract=>matches(contract.id,...contract.stages.map(stage=>stage.objective))).map(contract=>{
        return details("contract-"+contract.id,contract.id.replaceAll("-"," "),
          list(contract.stages,stage=>[text("strong",stage.phase),badge(stage.status),note(stage.objective),
            stage.depends_on.length&&text("small","Requires "+stage.depends_on.join(", "))]));
      })),
      a.reviewed_coverage&&Object.keys(a.reviewed_coverage).length&&panel("Reviewed roadmap coverage",
        list(Object.entries(a.reviewed_coverage),([status,total])=>[text("strong",status),text("small",total+" proposals")])),
      panel("Root blockers",...blockers(s))
    ];
  },
  "/roadmap":s=>{
    const milestones=s.roadmap.filter(x=>x.kind==="gate");
    return milestones.map(g=>{
      const children=s.roadmap.filter(t=>t.kind==="task"&&t.version===g.version);
      const visible=children.filter(t=>matches(t.id,t.title,t.status));
      if(!matches(g.id,g.title,g.status)&&!visible.length)return null;
      const block=details("milestone-"+g.id,g.version+" · "+g.title+" · "+g.status,
        note(children.filter(t=>t.status==="Verified").length+" / "+children.length+" features verified"),
        list(visible,t=>[text("strong",t.title),badge(t.status),text("small",[t.id,...t.blocked_by].join(" · "))]));
      block.className="milestone "+tone(g.status);
      return block;
    }).filter(Boolean);
  },
  "/activity":s=>[activePanel(s),panel("Recent activity",list(s.events.filter(e=>matches(e.id,e.activity)),e=>
    [text("strong",[e.activity,e.id].filter(Boolean).join(" · ")),text("small",clock(e.at))])),
    panel("Escalations",list(s.escalations.filter(e=>matches(e.id,e.stage)),e=>[text("strong",e.id),badge(e.stage)]))],
  "/checkpoints":s=>{
    const history=s.history.filter(h=>matches(h.id,h.title,h.status,h.commit,h.failure));
    const more=history.length>historyLimit?text("button","Show more checkpoints","history-more"):null;
    if(more)more.type="button";
    return [
      panel("Reviewed GitHub checkpoints",link("Studio development branch","https://github.com/DarkSc0r/Sc0rStudios/tree/feature/studio-production-030"),
        list((s.public_checkpoints||[]).filter(id=>/^[a-f0-9]{40}$/.test(id)),
          id=>[link(id.slice(0,12),"https://github.com/DarkSc0r/Sc0rStudios/commit/"+id)],"No verified commit links recorded")),
      panel("Task history",note(Math.min(historyLimit,history.length)+" of "+history.length+" matching outcomes"),
        list(history.slice(0,historyLimit),h=>[details("history-"+h.id,h.title||h.id,badge(h.status),
          note([h.id,h.commit,h.at&&clock(h.at)].filter(Boolean).join(" · ")),h.failure&&note(h.failure))]),more)
    ];
  },
  "/models":s=>[
    group("stats",stat("Ollama",s.ollama.state,s.ollama.inference),stat("Implementation attempts",s.implementation_benchmark.attempts,
      s.implementation_benchmark.passed+" passed isolated validation"),stat("Measured inference",elapsed(s.implementation_benchmark.inference_seconds))),
    panel("Loaded models",list(s.ollama.models,m=>[text("strong",m)],"No loaded models reported")),
    panel("Recorded implementation performance",list(s.model_performance,m=>[
      text("strong",m.name),text("small",m.passed+" / "+m.attempts+" passed ("+Math.round(100*m.passed/m.attempts)+"%) · "+
        elapsed(m.seconds)+" inference · "+(m.seconds/m.attempts).toFixed(1)+"s per attempt"+(m.output_tokens?" · "+m.output_tokens+" output tokens":""))
    ],"No model timing records available"))
  ],
  "/resources":s=>[group("grid",
    graph(s,"CPU load","cpu_percent","%",100),graph(s,"GPU busiest engine","gpu_busiest_engine_percent","%",100),
    graph(s,"RAM used","ram_percent","%",100),graph(s,"Dedicated VRAM used","vram_used_gb"," GB"),
    graph(s,"Workspace storage free","disk_free_gb"," GB"))],
  "/more":()=>[
    group("grid",...[["/checkpoints","checkpoints"],["/models","models"],["/resources","resources"],["/settings","settings"]]
      .map(([url,key])=>{const item=link(names[url],url);item.className="menu-link";item.prepend(icon(key));return item;}))
  ],
  "/settings":s=>[
    panel("Access",note(s.autonomous_local?"Local monitor access.":"Private monitor access."),
      note(s.controls?"Owner-authenticated pause and resume are enabled.": "Remote controls are disabled."),
      note("High-risk approvals are handled outside the monitor.")),
    panel("Install on your phone",note("Open the private HTTPS monitor in your phone browser. In Safari use Share, then Add to Home Screen. In Chrome use the browser menu and choose Add to Home screen or Install when available."),
      note("The monitor requires a live private connection for status and controls."))
  ]
};
function blockers(s){
  const roots=s.autonomous.root_blockers||{};
  const rows=[...(roots.approvals?.release_hold||[]).map(id=>["Stable release hold",id]),
    ...Object.entries(roots.development_roots||{}).map(([id,n])=>[id,n+" prepared tasks waiting"]),
    ...Object.entries(roots.verification_roots||{}).map(([id,n])=>[id,n+" formal entries waiting"])];
  return rows.length?[list(rows,r=>[text("strong",r[0]),text("small",r[1])])]:[note("No root blockers reported")];
}
function execution(s){
  const job=s.development_active[0]||s.active[0];
  const title=job&&(s.autonomous.items.find(row=>row.id===job.id)?.title||job.id);
  const model=job?(s.ollama.worker_model||s.ollama.models[0]):null;
  const root=Object.entries(s.autonomous.root_blockers?.development_roots||{})[0];
  const reason=s.worker_detail||(s.paused?"Queue paused":s.session.watcher_online?"No eligible task is executing":"Watcher offline");
  return append(text("section","","hero"),
    append(text("div","","hero-head"),text("h2","Current execution"),badge(s.session.status)),
    text("strong",title||reason,"hero-title"),
    text("p",job?[job.stage,model||"Model unavailable",Number.isFinite(job.elapsed_seconds)?elapsed(job.elapsed_seconds):null]
      .filter(Boolean).join(" · "):[model,root&&("Blocked by "+root[0]+" ("+root[1]+")")].filter(Boolean).join(" · ")||"Last activity "+clock(s.session.last_activity),"hero-meta"),
    job&&note(job.id));
}
function activePanel(s){
  const jobs=s.development_active.length?s.development_active:s.active;
  return panel("Current execution",list(jobs,j=>[text("strong",j.id),badge(j.stage),
    text("small",[j.workstream,Number.isFinite(j.elapsed_seconds)&&elapsed(j.elapsed_seconds),
      Number.isFinite(j.attempts)&&j.attempts+" attempts"].filter(Boolean).join(" · "))],s.worker_detail||"No task executing"));
}
function graph(s,label,key,unit,ceiling,mini=false){
  const points=s.samples||[];
  const current=s.resources[key];
  const available=Number.isFinite(current);
  const good=points.filter(p=>Number.isFinite(p[key]));
  const scale=ceiling||Math.max(1,...good.map(p=>p[key]))*1.1;
  const start=points[0]?.at||0, end=points.at(-1)?.at||start;
  const chart=document.createElementNS("http://www.w3.org/2000/svg","svg");
  chart.setAttribute("viewBox","0 0 300 68");chart.setAttribute("preserveAspectRatio","none");chart.setAttribute("class","graph");chart.setAttribute("aria-hidden","true");
  let path=[];
  function draw(){
    if(path.length>1){
      const line=document.createElementNS(chart.namespaceURI,"polyline");
      line.setAttribute("points",path.join(" "));chart.append(line);
    }
    path=[];
  }
  let previous;
  for(const point of points){
    if(previous&&point.at-previous>25)draw();
    if(Number.isFinite(point[key]))path.push((300*(point.at-start)/Math.max(1,end-start))+","+(66-62*point[key]/scale));
    else draw();
    previous=point.at;
  }
  draw();
  if(mini)return append(text("div","","mini"),text("small",label),text("strong",available?current+unit:"Unavailable"),chart);
  return panel(label,text("strong",available?current+unit:"Unavailable"),chart,
    note(good.length>1?good.length+" observed samples · range "+Math.min(...good.map(p=>p[key]))+"–"+
      Math.max(...good.map(p=>p[key]))+unit:good.length?"Waiting for another sample":"No telemetry reported"));
}
function render(){
  if(!latest)return;
  const sections=pages[route](latest);
  const view=by("view");
  const next=sections.filter(Boolean);
  if(!next.length)next.push(note("No matching entries"));
  if(view.children.length!==next.length)view.replaceChildren(...next);
  else next.forEach((node,index)=>{
    if(!view.children[index].isEqualNode(node))view.children[index].replaceWith(node);
  });
  rendered=latest.updated;
  const s=latest;
  by("controls").hidden=!s.controls&&!s.autonomous_local;
  by("start").hidden=!s.autonomous_local;
  by("pause").hidden=by("resume").hidden=!s.controls;
  by("start").disabled=!connected||pending||s.paused||s.autonomous.running||!s.autonomous.authorized;
  by("pause").disabled=!connected||pending||s.paused;
  by("resume").disabled=!connected||pending||!s.paused;
}
function connection(state,error){
  if(by("connection").textContent!==state)by("connection").textContent=state;
  by("connection").classList.toggle("error",error);
}
async function refresh(){
  try{
    const response=await fetch("/api/status",{cache:"no-store",signal:AbortSignal.timeout(15000)});
    if(!response.ok)throw Error("status");
    const recovered=!connected;
    latest=await response.json();last=latest.updated;connected=true;
    connection("Connected",false);by("sample").textContent=shortClock(last);
    if(recovered||(last!==rendered&&!by("view").contains(document.activeElement)))render();
  }catch(_){
    connected=false;connection(navigator.onLine?"Connection lost":"Device offline",true);
    by("sample").textContent=last?"Last · "+shortClock(last):"No status sample";
    for(const id of ["start","pause","resume"])by(id).disabled=true;
  }finally{setTimeout(refresh,5000)}
}
const actions={start:"/api/local/autonomous/start",pause:"/api/control/pause",resume:"/api/control/resume"};
for(const [id,url] of Object.entries(actions))by(id).onclick=async()=>{
  if(pending||!connected)return;
  pending=true;render();
  try{
    const response=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:"{}",signal:AbortSignal.timeout(8000)});
    if(response.ok)by("action").textContent=id==="start"?"Autonomous worker starting.":"Queue status updated.";
    else by("action").textContent=response.status===409?"Check the worker state and retry at a task boundary.":"Control request rejected.";
  }catch(_){by("action").textContent="Connection lost. Check worker status before retrying."}
  finally{pending=false;render()}
};
by("title").textContent=names[route];document.title=names[route]+" · Sc0rDev";
document.body.dataset.page=route;
const inMore=["/checkpoints","/models","/resources","/settings"].includes(route);
by("more-back").hidden=!inMore;
for(const item of document.querySelectorAll("nav a[data-icon]")){
  item.prepend(icon(item.dataset.icon));
  if(item.getAttribute("href")===route)item.setAttribute("aria-current","page");
  else if(inMore&&item.getAttribute("href")==="/more")item.setAttribute("aria-current","location");
}
by("view").addEventListener("focusout",()=>requestAnimationFrame(()=>{
  if(latest&&latest.updated!==rendered&&!by("view").contains(document.activeElement))render();
}));
by("tools").hidden=!["/queue","/roadmap","/activity","/checkpoints"].includes(route);
by("search").addEventListener("input",()=>{historyLimit=16;render()});
by("view").addEventListener("click",event=>{
  if(!event.target.closest(".history-more"))return;
  const previous=historyLimit;
  historyLimit+=16;
  render();
  by("view").querySelectorAll('[data-detail^="history-"] summary')[previous]?.focus();
});
refresh();
