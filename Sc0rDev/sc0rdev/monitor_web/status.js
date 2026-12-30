"use strict";
const names={"/":"Overview","/queue":"Development queue","/roadmap":"Roadmap","/activity":"Live activity",
  "/checkpoints":"Checkpoints","/models":"Model performance","/resources":"System resources","/settings":"Settings"};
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
const stat=(label,value,hint)=>append(text("div","","stat"),text("small",label),text("strong",value),hint&&text("small",hint));
const clock=stamp=>stamp?new Date(stamp*1000).toLocaleString():"Unavailable";
const elapsed=seconds=>!Number.isFinite(seconds)?"Unavailable":seconds>=3600?
  Math.floor(seconds/3600)+"h "+Math.floor(seconds%3600/60)+"m":Math.floor(seconds/60)+"m "+Math.floor(seconds%60)+"s";
const link=(label,url)=>{const a=text("a",label);a.href=url;return a;};
const list=(entries,make,empty="No matching entries")=>entries.length?
  append(text("ul","","rows"),...entries.map(entry=>append(text("li",""),...make(entry)))):note(empty);
const matches=(...parts)=>parts.join(" ").toLowerCase().includes(by("search").value.trim().toLowerCase());
const badge=value=>text("span",value,"tag "+(["Checkpointed","Verified","Active"].includes(value)?"good":
  ["Set aside","Failed","Blocked","Release hold","Watcher offline"].includes(value)?"bad":""));
let latest, connected=false, pending=false, last=0;
const openMilestones=new Set();
const pages={
  "/":s=>{
    const a=s.autonomous.availability||{}, w=s.autonomous.workload||{};
    const gates=s.roadmap.filter(r=>r.kind==="gate");
    return [
      group("stats",stat("Watcher",s.session.status,s.session.watcher_online?"Worker online":"Worker offline"),
        stat("Ready tasks",a.Ready||0,w.samples?elapsed(w.estimated_ready_seconds)+" estimated":"No timing sample"),
        stat("Checkpointed",a.Checkpointed||0,"Cumulative autonomous tasks"),
        stat("Milestones verified",gates.filter(g=>g.status==="Verified").length+" / "+gates.length,"Formal roadmap")),
      group("grid",activePanel(s),panel("Session",note("Runtime · "+elapsed(s.session.runtime_seconds)),
        note("Last activity · "+clock(s.session.last_activity)),note(s.worker_detail||"See Live activity for worker stages."),
        ...blockers(s)))
    ];
  },
  "/queue":s=>{
    const a=s.autonomous, w=a.workload||{}, p=a.planning;
    const tasks=a.items.filter(x=>!["Checkpointed","Already satisfied","Set aside"].includes(x.status)&&matches(x.id,x.title,x.status));
    return [
      group("stats",stat("Ready to run",w.ready??0),stat("Estimated workload",elapsed(w.estimated_ready_seconds),
        (w.samples||0)+" measured checkpoints"),stat("Completed in current batch",s.queue_progress.completed+" / "+s.queue_progress.scoped)),
      panel("Eligible and waiting",list(tasks,t=>[text("strong",t.title),badge(t.status),
        text("small",[t.id,...(t.blocked_by||[]).map(x=>"Requires "+x)].join(" · "))])),
      p&&panel("Contract planning",note(p.contracts+" reviewed contracts · "+p.review_only+" review-only"),
        note(p.admitted+" admitted · "+p.eligible+" eligible for planning · "+p.exhausted+" planning budgets exhausted"),
        note(p.completed+" checkpointed · "+p.implementation_parked+" implementation scopes parked"),
        list(p.recent_proposals.slice().reverse(),item=>[text("strong",item.child),badge(item.status),
          text("small",item.seconds+"s · "+clock(item.at))],"No planning proposals yet")),
      ...(p?.decomposition||[]).filter(contract=>matches(contract.id,...contract.stages.map(stage=>stage.objective))).map(contract=>{
        const details=append(text("details",""),text("summary",contract.id.replaceAll("-"," ")),
          list(contract.stages,stage=>[text("strong",stage.phase),badge(stage.status),note(stage.objective),
            stage.depends_on.length&&text("small","Requires "+stage.depends_on.join(", "))]));
        details.open=openMilestones.has(contract.id);
        details.addEventListener("toggle",()=>details.open?openMilestones.add(contract.id):openMilestones.delete(contract.id));
        return details;
      }),
      panel("Root blockers",...blockers(s))
    ];
  },
  "/roadmap":s=>{
    const milestones=s.roadmap.filter(x=>x.kind==="gate");
    return milestones.map(g=>{
      const children=s.roadmap.filter(t=>t.kind==="task"&&t.version===g.version);
      const visible=children.filter(t=>matches(t.id,t.title,t.status));
      if(!matches(g.id,g.title,g.status)&&!visible.length)return null;
      const details=append(text("details",""),text("summary",g.version+" · "+g.title+" · "+g.status),
        note(children.filter(t=>t.status==="Verified").length+" / "+children.length+" features verified"),
        list(visible,t=>[text("strong",t.title),badge(t.status),text("small",[t.id,...t.blocked_by].join(" · "))]));
      details.open=openMilestones.has(g.id)||Boolean(by("search").value.trim());
      details.addEventListener("toggle",()=>{if(!by("search").value.trim())details.open?openMilestones.add(g.id):openMilestones.delete(g.id)});
      return details;
    }).filter(Boolean);
  },
  "/activity":s=>[activePanel(s),panel("Recent activity",list(s.events.filter(e=>matches(e.id,e.activity)),e=>
    [text("strong",[e.activity,e.id].filter(Boolean).join(" · ")),text("small",clock(e.at))])),
    panel("Escalations",list(s.escalations.filter(e=>matches(e.id,e.stage)),e=>[text("strong",e.id),badge(e.stage)]))],
  "/checkpoints":s=>[
    panel("Reviewed GitHub checkpoints",link("Studio development branch","https://github.com/DarkSc0r/Sc0rStudios/tree/feature/studio-production-030"),
      list((s.public_checkpoints||[]).filter(id=>/^[a-f0-9]{40}$/.test(id)),
        id=>[link(id.slice(0,12),"https://github.com/DarkSc0r/Sc0rStudios/commit/"+id)],"No verified commit links recorded"),
      note("Local checkpoints are listed below.")),
    panel("Task history",list(s.history.filter(h=>matches(h.id,h.title,h.status,h.commit,h.failure)),h=>
      [text("strong",h.title||h.id),badge(h.status),text("small",[h.id,h.commit,h.at&&clock(h.at)].filter(Boolean).join(" · ")),
      h.failure&&note(h.failure)]))
  ],
  "/models":s=>[
    group("stats",stat("Ollama",s.ollama.state,s.ollama.inference),stat("Implementation attempts",s.implementation_benchmark.attempts,
      s.implementation_benchmark.passed+" passed isolated validation"),stat("Measured inference",elapsed(s.implementation_benchmark.inference_seconds))),
    panel("Loaded models",list(s.ollama.models,m=>[text("strong",m)],"No loaded models reported")),
    panel("Recorded implementation performance",list(s.model_performance,m=>[
      text("strong",m.name),text("small",m.passed+" / "+m.attempts+" passed · "+
        elapsed(m.seconds)+" inference"+(m.output_tokens?" · "+m.output_tokens+" output tokens":""))
    ],"No model timing records available"))
  ],
  "/resources":s=>[group("grid",
    graph(s,"CPU load","cpu_percent","%",100),graph(s,"GPU busiest engine","gpu_busiest_engine_percent","%",100),
    graph(s,"RAM used","ram_percent","%",100),graph(s,"Dedicated VRAM used","vram_used_gb"," GB"),
    graph(s,"Workspace storage free","disk_free_gb"," GB"))],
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
function activePanel(s){
  const jobs=s.development_active.length?s.development_active:s.active;
  return panel("Current execution",list(jobs,j=>[text("strong",j.id),badge(j.stage),
    text("small",[j.workstream,Number.isFinite(j.elapsed_seconds)&&elapsed(j.elapsed_seconds),
      Number.isFinite(j.attempts)&&j.attempts+" attempts"].filter(Boolean).join(" · "))],s.worker_detail||"No task executing"));
}
function graph(s,label,key,unit,ceiling){
  const points=s.samples||[];
  const current=s.resources[key];
  const available=Number.isFinite(current);
  const good=points.filter(p=>Number.isFinite(p[key]));
  const scale=ceiling||Math.max(1,...good.map(p=>p[key]))*1.1;
  const start=points[0]?.at||0, end=points.at(-1)?.at||start;
  const chart=document.createElementNS("http://www.w3.org/2000/svg","svg");
  chart.setAttribute("viewBox","0 0 300 68");chart.setAttribute("class","graph");chart.setAttribute("aria-hidden","true");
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
  return panel(label,text("strong",available?current+unit:"Unavailable"),chart,
    note(good.length>1?good.length+" observed samples · range "+Math.min(...good.map(p=>p[key]))+"–"+
      Math.max(...good.map(p=>p[key]))+unit:good.length?"Waiting for another sample":"No telemetry reported"));
}
function render(){
  if(!latest)return;
  const sections=pages[route](latest);
  by("view").replaceChildren(...(sections.length?sections.filter(Boolean):[note("No matching entries")]));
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
    latest=await response.json();last=latest.updated;connected=true;
    connection("Connected",false);by("sample").textContent=clock(last);
    if(!by("view").contains(document.activeElement))render();
  }catch(_){
    connected=false;connection(navigator.onLine?"Connection lost":"Device offline",true);
    by("sample").textContent=last?"Last sample · "+clock(last):"No status sample";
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
document.querySelector('nav a[href="'+route+'"]').setAttribute("aria-current","page");
by("tools").hidden=!["/queue","/roadmap","/activity","/checkpoints"].includes(route);
by("search").addEventListener("input",render);
refresh();
