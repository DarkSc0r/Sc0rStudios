const state = {view:"dashboard", projectId:null, bootstrap:null, project:null,
               recorder:null, stream:null, voiceIndex:0, jobStates:null};
const titles = {dashboard:"Dashboard",import:"Import Stream",queue:"Production Queue",
  episodes:"Episodes",editor:"Editing Workspace",shorts:"Shorts",voice:"Voiceover Studio",thumbnails:"Thumbnails",
  publishing:"Publishing",library:"Project Library",settings:"Settings",diagnostics:"Diagnostics",music:"Music Library",scripts:"Script Studio",style:"Style DNA"};
const $ = id => document.getElementById(id);
const esc = value => String(value == null ? "" : value).replace(/[&<>"']/g,
  char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
const pct = n => Math.round(Math.max(0,Math.min(1,Number(n)||0))*100);
const sec = n => {n=Math.round(Number(n||0));return Math.floor(n/60)+":"+String(n%60).padStart(2,"0")};

async function api(path, options={}) {
  const res = await fetch(path, options);
  let data;
  try { data = await res.json(); } catch (_) { data = {}; }
  if (!res.ok) throw new Error(typeof data.detail==="string"?data.detail:(data.error||("Request failed ("+res.status+")")));
  return data;
}
async function post(path, body) {
  return api(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})});
}
let noticeTimer;
let busyCount=0;
let dirty=false;
const dirtyControls=new Set();
function notice(message,error=false) {
  clearTimeout(noticeTimer);
  $("notice").innerHTML='<div class="notice'+(error?" error":"")+'">'+esc(message)+'</div>';
  noticeTimer=setTimeout(()=>{$("notice").innerHTML=""},error?15000:7500);
}
function setDirty(value){
  dirty=value;
  if(!value)dirtyControls.clear();
  const indicator=$("unsaved");
  if(indicator)indicator.hidden=!value;
  const save = document.querySelector('button[onclick="saveAllSettings()"]');
  if(save){
    if(value)save.setAttribute("aria-describedby","unsaved");
    else save.removeAttribute("aria-describedby");
  }
}
async function act(task,{preserve=false}={}) {
  if(busyCount)return false;
  busyCount++;
  $("busy").hidden=false;
  try {
    await task();
    if(!preserve)setDirty(false);
    if(!preserve)await refresh();
    return true;
  } catch(err){notice(err.message,true);return false}
  finally{
    if(--busyCount===0)$("busy").hidden=true;
  }
}

function connectedEvents(project) {
  const review=project.connected_events;
  const moments=project.connected_event_moments||[];
  if(!review || new Set(moments.map(item=>item.asset_id)).size<2)return "";
  const names=new Map(project.assets.map(asset=>[asset.id,asset.name||"Recording"]));
  const byId=new Map(moments.map(item=>[item.id,item]));
  const momentLabel=item=>names.get(item.asset_id)+" · "+Number(item.start).toFixed(3)+" s · "+item.label;
  const describe=id=>{
    const item=byId.get(id);
    if(!item)return "";
    const evidence=[item.marker && "Marker · "+item.marker,item.commentary && "Commentary · "+item.commentary,
      ...item.visual_leads.map(lead=>"Visual suggestion · "+lead.subject+" at "+Number(lead.at).toFixed(3)+" s")].filter(Boolean);
    return '<p><strong>'+esc(momentLabel(item))+'</strong> to '+esc(Number(item.end).toFixed(3))+' s '+
      '<button type="button" class="secondary" data-moment="'+esc(id)+'" onclick="inspectConnected(this)">Inspect source</button>'+
      (evidence.length?'<br><small>'+esc(evidence.join(" · "))+'</small>':"")+'</p>';
  };
  const section=(key,title)=>{
    const links=review[key];
    return '<h3>'+title+' ('+links.length+')</h3>'+
      (links.length?links.map((link,index)=>{
        const target=project.id+"-"+key+"-"+index;
        return '<details class="field"><summary>'+esc(link.subject||link.shared_subjects.join(", ")||link.kind)+
          ' · '+esc(link.kind)+'</summary>'+describe(link.from)+describe(link.to)+
          '<p>'+esc(link.clock+' · '+link.basis)+'</p>'+
          (key==="rejected"?"":'<label>Shared subject <input id="subject-'+target+'" maxlength="100" value="'+
            esc(link.subject||link.shared_subjects.join(" ").slice(0,100))+'"></label>'+
            '<div class="button-row">'+["confirm","reject","correct"].map(action=>
              '<button type="button" class="secondary" data-link-list="'+key+'" data-link-index="'+index+
              '" data-link-action="'+action+'" onclick="reviewConnected(this)">'+
              ({confirm:"Confirm link",reject:"Reject link",correct:"Correct endpoints"})[action]+'</button>'
            ).join("")+'</div>')+'</details>';
      }).join(""):'<p class="muted">No links in this list.</p>');
  };
  const correction=state.connectedCorrection;
  let form="";
  if(correction?.project===project.id){
    const options=selected=>moments.map(item=>'<option value="'+esc(item.id)+'" '+(item.id===selected?'selected':'')+
      '>'+esc(momentLabel(item))+'</option>').join("");
    form='<section class="panel" aria-label="Correct a Connected Events link"><h3>Correct link</h3>'+
      '<label>Earlier moment <select id="connected-from">'+options(correction.from)+'</select></label>'+
      '<label>Later moment <select id="connected-to">'+options(correction.to)+'</select></label>'+
      '<label>Shared subject <input id="connected-subject" maxlength="100" value="'+esc(correction.subject)+'"></label>'+
      '<div class="button-row"><button onclick="finishConnectedCorrection()">Save corrected link</button>'+
      '<button class="secondary" onclick="state.connectedCorrection=null;render()">Cancel correction</button></div></section>';
  }
  return '<details '+(state.connectedOpen===project.id?'open ':'')+'ontoggle="trackConnectedOpen(this)">'+
    '<summary>Connected Events across recordings</summary><p>Review each proposed connection before building a draft. Confirming a link does not verify a visual claim.</p>'+
    (review.unavailable?'<p>'+review.unavailable+' saved decisions refer to changed or unavailable moments.</p>':'')+
    form+section("suggested","Suggestions requiring review")+section("verified","Creator-verified links")+
    section("rejected","Rejected links")+'<div class="button-row">'+
    (review.can_undo?'<button class="secondary" onclick="saveConnected({action:&quot;undo&quot;})">Undo last link edit</button>':'')+
    (review.verified.length?'<button class="primary" onclick="buildConnectedDraft()">Build connected episode draft</button>':'')+
    '</div></details>';
}
function trackConnectedOpen(details){if(details.isConnected)state.connectedOpen=details.open?state.projectId:null;}
function inspectConnected(button){
  const moment=state.project.connected_event_moments.find(item=>item.id===button.dataset.moment);
  if(!moment)return;
  state.connectedSource=moment;
  if(nav("editor")===false)state.connectedSource=null;
}
function reviewConnected(button) {
  const key=button.dataset.linkList;
  const index=Number(button.dataset.linkIndex);
  const link=state.project.connected_events[key][index];
  const action=button.dataset.linkAction;
  const subject=$("subject-"+state.projectId+"-"+key+"-"+index).value;
  if(action==="correct"){
    state.connectedCorrection={project:state.projectId,revision:state.project.connected_events.revision,
      from:link.from,to:link.to,subject};render();$("connected-from")?.focus();return;
  }
  saveConnected({from:link.from,to:link.to,action,subject});
}
async function finishConnectedCorrection(){
  const edit=state.connectedCorrection;
  if(!edit || edit.project!==state.projectId)return;
  await saveConnected({action:"correct",from:edit.from,to:edit.to,revision:edit.revision,
    new_from:$("connected-from").value,new_to:$("connected-to").value,subject:$("connected-subject").value});
}
async function saveConnected(change){
  await act(async()=>{
    await post("/api/projects/"+state.projectId+"/connected-events",{revision:state.project.connected_events.revision,...change});
    state.connectedCorrection=null;
    state.connectedOpen=state.projectId;
    notice(change.action==="undo"?"Last link edit undone":"Link review saved");
  });
}
async function buildConnectedDraft(){
  await act(async()=>{
    const path="/api/projects/"+state.projectId+"/timeline-drafts/episode";
    const prior=await api(path);
    if(prior && !confirm("Replace the current episode edit with a connected draft? Timeline Undo restores your current edit."))return;
    await post(path,{action:"apply-connected-events",revision:prior?.revision??null,
      link_revision:state.project.connected_events.revision});
    notice("Connected episode draft saved");
    nav("editor");
  });
}

function activeJob() {
  return (state.project && state.project.jobs || []).find(j =>
    ["queued","running","waiting_for_resources","pausing","cancelling"].includes(j.state));
}
function mediaUrl(path) {
  if (!path || !state.projectId) return "";
  const parts=String(path).replaceAll("\\","/").split("/");
  const name=parts.at(-1), folder=parts.at(-2);
  return "/files/"+state.projectId+"/"+encodeURIComponent(folder)+"/"+encodeURIComponent(name);
}
function previewVideo(path, captions=""){
  return '<video class="media" controls src="'+mediaUrl(path)+'">'+
    (captions?'<track kind="captions" srclang="en" label="English" src="'+mediaUrl(captions)+'">':"")+
    '</video>';
}
function projectOption(p) {return '<option value="'+esc(p.id)+'">'+esc(p.title)+" · "+esc(p.status)+"</option>"}
async function refresh() {
  state.bootstrap=await api("/api/bootstrap");
  const projects=state.bootstrap.projects;
  const currentJobs=new Map(state.bootstrap.jobs.map(job=>[job.id,job.state]));
  if(state.jobStates) {
    const sent=new Set();
    for(const job of state.bootstrap.jobs) {
      if(state.jobStates.get(job.id)===job.state || !["complete","failed","needs_evidence"].includes(job.state))continue;
      const topic=job.state==="needs_evidence"?"Footage evidence needs review":job.state==="failed"?
        "Operation failed":({produce:"First cut ready",import:"Files imported",script:"Script generated",
          music_import:"Music imported"})[job.kind]||"Production completed";
      notice(job.message||topic,job.state!=="complete");
      const key=job.project_id+topic;
      if(sent.has(key))continue;
      sent.add(key);
      const project=projects.find(item=>item.id===job.project_id);
      if(globalThis.Notification?.permission==="granted"){
        const notification=new Notification(topic,{body:project?.title||job.message,tag:key});
        if(project)notification.onclick=()=>{window.focus();openProject(job.project_id)};
      }
    }
  }
  state.jobStates=currentJobs;
  if (!state.projectId || !projects.some(p=>p.id===state.projectId)) state.projectId=projects[0]?.id||null;
  state.project=state.projectId?await api("/api/projects/"+state.projectId):null;
  const selector=$("project-select");
  selector.innerHTML=projects.map(projectOption).join("")||'<option value="">No project</option>';
  selector.value=state.projectId||"";
  $("produce-button").disabled=!state.project || !state.project.assets.some(a=>a.kind==="video") || !!activeJob();
  render();
}
function nav(view) {
  if(dirty && !confirm("Discard changes you have not saved?"))return false;
  setDirty(false);
  state.view=view;
  document.querySelectorAll("#nav button").forEach(b=>{
    const current = b.dataset.view === view;
    b.classList.toggle("active", current);
    if (current) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  $("view-title").textContent=titles[view];
  render();
}
function flow(status) {
  const steps=["Import","Process","Record voiceovers","Finish","Review"];
  let index=({importing:0,imported:1,awaiting_voiceover:2,ready_for_review:4,
              approved_locally:4,needs_evidence:1})[status]||0;
  if(activeJob())index=state.project.status==="awaiting_voiceover"?3:1;
  return '<div class="flow">'+steps.map((s,i)=>'<span class="'+(i===index?"current":"")+'">'+s+'</span>').join("")+'</div>';
}
function render() {
  const c=$("content");
  const p=state.project;
  if(state.view==="dashboard") return dashboard(c,p);
  if(state.view==="import") return importView(c,p);
  if(state.view==="queue") return queueView(c,p);
  if(state.view==="episodes") return episodesView(c,p);
  if(state.view==="editor") {
    const moment=state.connectedSource;
    state.connectedSource=null;
    return editWorkspace(c,p,moment);
  }
  if(state.view==="shorts") return shortsView(c,p);
  if(state.view==="voice") return voiceView(c,p);
  if(state.view==="thumbnails") return thumbnailView(c,p);
  if(state.view==="publishing") return publishingView(c,p);
  if(state.view==="library") return manageLibraryView(c);
  if(state.view==="settings") return settingsView(c);
  if(state.view==="music") return musicView(c);
  if(state.view==="scripts") return scriptView(c);
  if(state.view==="style") return styleDNAView(c,p);
  if(state.view==="diagnostics") return diagnosticsView(c);
}
function emptyProject() {
  return '<div class="panel highlight"><h2>Start with a recording</h2><p class="muted">Create an episode, then reference your finished recording and marker files. Originals stay where they are.</p><button class="primary" onclick="nav(\'import\')">Import Stream</button></div>';
}
const creativeFields=["audience","purpose","narrative","pacing","emotion","visual","audio","preserve","avoid"];
const creativeWeights=["entertainment","story_progression","information","emotional_impact","visual_quality","originality"];
function creativeControls(project){
  const generated=project.plan?.creative_brief || {};
  const saved=project.creative_brief_overrides || {};
  const brief={...generated,...saved};
  const select=(key,choices)=>'<select id="brief-'+key+'"><option value="">Automatic</option>'+
    choices.map(value=>'<option value="'+value+'" '+(saved[key]===value?"selected":"")+'>'+value+'</option>').join("")+'</select>';
  return '<details class="panel" style="margin-top:12px"><summary>Creative Brief</summary>'+
    (generated.content_type?'<p>'+esc(generated.content_type)+' · '+sec(generated.target)+' planned duration · '+esc(generated.intensity)+' intensity</p>':
      '<p>Produce Episode will generate a brief from your source evidence. Set overrides here first if you prefer.</p>')+
    '<div class="field"><label for="brief-content_type">Content type</label>'+select("content_type",["gameplay","tutorial","development","highlights","recap","short"])+'</div>'+
    '<div class="field"><label for="brief-intensity">Editing intensity</label>'+select("intensity",["restrained","balanced","energetic"])+'</div>'+
    creativeFields.map(key=>'<div class="field"><label for="brief-'+key+'">'+key+'</label><input id="brief-'+key+
      '" maxlength="320" placeholder="'+esc(generated[key]||"")+'" value="'+esc(saved[key]||"")+'"></div>').join("")+
    '<div class="field"><label for="brief-editors">Approved editor combination (comma separated)</label><input id="brief-editors" value="'+
      esc(saved.editors?.join(", ")||"")+'"></div>'+
    '<p>Enter all six weights to override automatic priorities. Leave them blank to adapt per video.</p>'+
    creativeWeights.map(key=>'<div class="field"><label for="brief-'+key+'">'+key.replaceAll("_"," ")+'</label><input id="brief-'+key+
      '" type="number" min="0" max="100" step="any" value="'+esc(saved.priorities?.[key]??"")+'" placeholder="'+
      esc(generated.priorities?.[key]==null?"":(generated.priorities[key]*100).toFixed(1))+'"></div>').join("")+
    '<button class="secondary" onclick="saveCreativeBrief()">Save Creative Brief</button>'+
    (project.creative_techniques?'<details><summary>Technique library</summary><ul>'+
      Object.entries(project.creative_techniques).map(([key,row])=>'<li><strong>'+esc(key.replaceAll("_"," "))+
      '</strong> · '+esc(row.status)+' · '+esc(row.purpose)+' · '+esc(row.suitable_when)+' · '+
      esc(row.requires)+' · '+esc(row.quality_check)+'</li>').join("")+'</ul></details>':"")+'</details>';
}
async function saveCreativeBrief(){
  await act(async()=>{
    const values={};
    for(const key of [...creativeFields,"content_type","intensity"]){
      const value=$("brief-"+key).value.trim();
      if(value)values[key]=value;
    }
    const editors=$("brief-editors").value.split(",").map(name=>name.trim()).filter(Boolean);
    if(editors.length)values.editors=editors;
    const weights=creativeWeights.map(key=>$("brief-"+key).value);
    if(weights.some(value=>value!=="")){
      if(weights.some(value=>value===""))throw new Error("Enter all six editorial priorities.");
      values.priorities=Object.fromEntries(creativeWeights.map((key,index)=>[key,Number(weights[index])]));
    }
    await api("/api/projects/"+state.projectId+"/creative-brief",{method:"PUT",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(values)});
    notice("Creative Brief saved for the next production");
  });
}
async function editorialFeedback(candidate,action){
  await act(async()=>{
    await api("/api/projects/"+state.projectId+"/editorial-feedback",{method:"POST",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({candidate_id:candidate,action})});
    notice("Feedback saved for this project");
  });
}
function editorialControls(project){
  const options=project.editorial_options || {};
  return '<details class="panel" style="margin-top:12px"><summary>Episode objective and duration</summary>'+
    '<div class="field"><label for="episode-objective">Episode objective</label><input id="episode-objective" maxlength="180" value="'+
    esc(options.objective || "")+'"></div><div class="field"><label for="episode-target">Target minutes</label>'+
    '<input type="number" id="episode-target" min="1" max="60" value="'+esc(options.target_minutes ?? "")+'"></div>'+
    '<button class="secondary" onclick="saveEditorialControls()">Save planning settings</button></details>';
}
async function saveEditorialControls(){
  const project=state.project;
  await act(async()=>{
    const settings={...project.editorial_options,objective:$("episode-objective").value,
      target_minutes:$("episode-target").value ? Number($("episode-target").value) : null};
    await api("/api/projects/"+state.projectId+"/editorial",{method:"PATCH",
      headers:{"Content-Type":"application/json"},body:JSON.stringify(settings)});
    notice("Planning settings saved");
  });
}
function dashboard(c,p) {
  if(!p){c.innerHTML=emptyProject();return}
  const job=activeJob();
  let title="Ready to produce",detail="Your recordings are referenced. Produce Episode will analyze them and prepare one voiceover session.";
  let button='<button class="primary" onclick="startProduce()">Produce Episode</button>';
  if(p.status==="importing"){title="Import a recording";detail="Choose finished video files and any InfoWriter logs.";button='<button class="primary" onclick="nav(\'import\')">Import Stream</button>'}
  if(job){title="Production is running";detail=job.message;button='<button class="secondary" onclick="nav(\'queue\')">View queue</button>'}
  if(p.status==="needs_evidence"){title="Studio needs stronger footage evidence";
    detail="Review the analysis for rejected windows. Check recording clocks, add the matching InfoWriter log, or select a commentary track if one exists.";
    button='<div class="button-row"><button class="primary" onclick="startProduce()">Retry analysis</button><button class="secondary" onclick="nav(\'episodes\')">Review evidence</button><button class="secondary" onclick="nav(\'editor\')">Finish manually in Editing Workspace</button></div>'}
  if(p.status==="awaiting_voiceover"){title="Record your voiceovers";detail="All narration blocks are gathered in one session.";button='<button class="primary" onclick="nav(\'voice\')">Open Voiceover Studio</button>'}
  if(p.status==="ready_for_manual_edit"){title="Ready for manual editing";detail="Analysis and an editable timeline are ready. Your edits remain in the timeline draft.";button='<button class="primary" onclick="nav(\'editor\')">Open Editing Workspace</button>'}
  if(["ready_for_review","approved_locally","diagnostic_review"].includes(p.status)){title=p.status==="diagnostic_review"?"Review diagnostic export":"Review finished content";detail="Watch the export, inspect QA, thumbnails, and publishing text together.";button='<button class="primary" onclick="nav(\'episodes\')">Review episode</button>'}
  const productionControls=!job&&p.assets.some(a=>a.kind==="video")?'<div class="panel" style="margin-top:12px"><h2>Choose how Studio works</h2><div class="field"><label for="workflow-mode">Production mode</label><select id="workflow-mode">'+
    '<option value="automatic">Automatic draft, then review</option><option value="collaborative" selected>Collaborative, with voiceover review</option><option value="manual_assist">Manual editing with AI assistance</option></select></div>'+
    '<p class="muted small">The main action above uses this mode. Individual stages can be rerun below after their prerequisites are ready.</p><hr><div class="field"><label for="production-stage">Run one stage</label><select id="production-stage">'+
    [["transcribe","Transcribe selected commentary"],["analyze","Analyze footage and markers"],["plan","Build a story plan"],["rough","Create a rough preview"],["thumbnails","Create thumbnail options"],["final","Render the episode"],["shorts","Create Shorts"],["subtitles","Create captions"],["music","Mix approved music"],["qa","Run export checks"],["publishing","Prepare publishing details"]].map(([id,label])=>'<option value="'+id+'">'+label+'</option>').join("")+
    '</select></div><button class="secondary" onclick="runProductionStage()">Run selected stage</button></div>':'';
  const videos=p.assets.filter(a=>a.kind==="video").length;
  c.innerHTML=flow(p.status)+'<div class="panel highlight"><p class="eyebrow">NEXT ACTION</p><h2>'+esc(title)+'</h2><p class="muted">'+esc(detail)+'</p>'+button+'</div>'+productionControls+editorialControls(p)+creativeControls(p)+
    '<div class="grid" style="margin-top:16px"><div class="panel"><p class="muted small">SOURCE VIDEOS</p><div class="metric">'+videos+'</div></div>'+
    '<div class="panel"><p class="muted small">CANDIDATES</p><div class="metric">'+(p.candidate_count||0)+'</div></div>'+
    '<div class="panel"><p class="muted small">STATUS</p><div class="metric" style="font-size:20px">'+esc(p.status.replaceAll("_"," "))+'</div></div></div>'+
    (p.warnings?.length?'<div class="panel" style="margin-top:16px"><h2>Needs review</h2>'+p.warnings.map(w=>'<p class="qa-warn">'+esc(w)+'</p>').join("")+'</div>':"")+
    ((["ready_for_review","approved_locally","diagnostic_review"].includes(p.status))?reviewPanel(p):"");
}
function reviewPanel(p) {
  const segments=p.plan?.segments||[];
  const q=p.qa||{}, issues=[...(q.episode?.technical_warnings||[])];
  (q.shorts||[]).forEach(s=>issues.push(...s.technical_warnings));
  if(p.final_video&&p.subtitle_status!=="Ready for review")issues.push("Subtitles: "+(p.subtitle_status||"not generated"));
  issues.push(...(q.subtitles?.warnings||[]));
  issues.push(...(q.creative_review||[]));
  (q.shorts||[]).forEach(short=>issues.push(...(short.subtitles?.warnings||[])));
  return '<div class="review-box" style="margin-top:18px"><h2>Final review</h2>'+
    '<p class="muted">Automated checks cannot judge story truth, music rights, or pacing. Watch the exports before approval.</p>'+
    (p.final_video?previewVideo(p.final_video,p.subtitle_file?.replace(/\.srt$/,".vtt")):"")+
    '<p class="'+(issues.length?"qa-warn":"qa-good")+'">'+(issues.length?esc(issues.join(" Â· ")):"No technical warnings reported")+'</p>'+
    (p.status==="ready_for_review"?'<div class="field"><label for="continuity-note">Confirmed milestones or unfinished goals (optional)</label><textarea id="continuity-note"></textarea></div>':"")+
    '<div class="button-row"><button class="secondary" onclick="nav(\'publishing\')">Review publishing</button>'+
    '<button class="secondary" onclick="nav(\'thumbnails\')">Review thumbnails</button>'+
    '<button class="secondary" onclick="nav(\'shorts\')">Review Shorts</button>'+
    (p.status==="ready_for_review"?'<button class="primary" onclick="approve()">Approve locally</button>':"")+'</div>'+
    (segments.length?'<div class="field"><label for="revision-clip">Clip to revise (optional)</label><select id="revision-clip"><option value="">Whole edit</option>'+
      segments.map((clip,index)=>'<option value="'+index+'">'+(index+1)+'. '+esc(clip.label)+'</option>').join("")+'</select></div>':"")+
    '<div class="field"><label>Request a change</label><input id="revision-text" placeholder="Shorten the introduction"></div>'+
    '<button class="secondary" onclick="requestRevision()">Apply revision</button> '+
    (p.versions?.length?'<div class="field"><label for="revision-version">Restore an earlier edit</label>'+
      '<select id="revision-version">'+p.versions.map(version=>'<option value="'+esc(version)+'">'+esc(version)+'</option>').join("")+'</select>'+
      '<button class="secondary" onclick="restoreVersion()">Restore selected version</button></div>':"")+'</div>';
}
function recordingTracks(asset) {
  const count=asset.media?.audio_streams||0;
  if(count<2)return "";
  return [["analysis","Transcription track"],["sync","Synchronization track"]].map(([purpose,label])=>{
    const id="recording-"+purpose+"-track-"+asset.id;
    const selected=asset[purpose+"_audio_track"]??(purpose==="analysis"?null:0);
    const options=Array.from({length:count},(_,ordinal)=>{
      const title=asset.media.audio_tracks?.[ordinal]?.title;
      return '<option value="'+ordinal+'" '+(ordinal===selected?"selected":"")+'>Track '+(ordinal+1)+
        (title?' Â· '+esc(title):"")+'</option>';
    });
    const automatic=purpose==="analysis"?'<option value="" '+(selected===null?"selected":"")+'>Automatic</option>':"";
    return '<label for="'+esc(id)+'">'+label+'</label><select id="'+esc(id)+'">'+automatic+options.join("")+'</select>';
  }).join("");
}
function importView(c,p) {
  const options=state.bootstrap.profiles.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name)+'</option>').join("");
  let html='<div class="grid two"><div class="panel"><h2>New episode</h2>'+
    '<div class="field"><label for="new-series">Series</label><select id="new-series">'+options+'</select></div>'+
    '<div class="field"><label for="new-mode">Production mode</label><select id="new-mode">'+
    [["full_package","Full production package"],["episode","Full episode"],["shorts","Shorts and TikTok"],
     ["recap","Stream recap"],["funny","Funny moments"],["progression","Progression"],
     ["repurpose","Repurpose a finished video"],["automatic","Automatic"]].map(([id,label])=>
       '<option value="'+id+'">'+label+'</option>').join("")+'</select></div>'+
    '<div class="field"><label for="new-title">Episode title</label><input id="new-title" value="New episode"></div>'+
    '<div class="form-actions"><label class="check-row"><input id="new-music" type="checkbox"> Use music from my approved library</label>'+
    '<button class="primary" onclick="newProject()">Create episode</button></div></div>'+
    '<div class="panel"><h2>Import finished files</h2><p id="import-reference-hint" class="muted small">Choose files to reference the originals. Studio imports them in the background. Drag-and-drop creates a working copy.</p>'+
    '<div class="button-row"><button class="primary" '+(!p?"disabled":"")+' aria-describedby="import-reference-hint" onclick="pickFiles()">Choose files</button>'+
    '<button class="secondary" '+(!p?"disabled":"")+' onclick="importPaths()">Add paths below</button></div>'+
    '<div class="field"><label for="path-list">Or paste one absolute file path per line</label><textarea id="path-list" spellcheck="false" autocapitalize="off" autocomplete="off" placeholder="C:\\Recordings\\My stream.mkv"></textarea></div></div></div>';
  if(p) html+='<div id="dropzone" class="dropzone" style="margin-top:16px"><strong>Drop finished files here</strong><p class="muted small">Large recordings are copied into this project. Use Choose files to avoid the copy.</p></div>'+
    '<div class="panel" style="margin-top:16px"><h2>Imported references</h2><div class="list">'+
    (p.assets.map(a=>'<div class="list-item"><strong>'+esc(a.name)+'</strong><div class="meta">'+
      esc(a.kind)+' Â· '+(a.media?sec(a.media.duration)+" Â· "+a.media.width+" Ã— "+a.media.height+" Â· "+a.media.video_codec:"marker or text")+
      '<br>'+esc(a.path)+'</div>'+
      (["video","audio"].includes(a.kind)&&["importing","imported","needs_evidence"].includes(p.status)?
        '<div class="field"><label for="recording-start-'+esc(a.id)+'">Recording start, local time (for InfoWriter)</label><input id="recording-start-'+a.id+'" placeholder="YYYY-MM-DD HH:MM:SS" value="'+esc(a.recording_start_local||"")+'"></div>'+
        '<label for="recording-role-'+a.id+'">Media role</label><select id="recording-role-'+a.id+'">'+
        (a.kind==="video"?["gameplay","clean","vod","vertical","replay","clip"]:["audio","microphone","game_audio","desktop"]).map(role=>
          '<option value="'+role+'" '+(a.role===role?"selected":"")+'>'+role.replaceAll("_"," ")+'</option>').join("")+'</select> '+recordingTracks(a)+
        '<button class="secondary" onclick="saveRecordingStart(\''+a.id+'\')">Save recording details</button>':"")+
      '</div>').join("")||'<p class="muted">No files yet.</p>')+'</div></div>';
  c.innerHTML=html;
  const zone=$("dropzone");
  if(zone){zone.ondragover=e=>{e.preventDefault();zone.classList.add("drag")};
    zone.ondragleave=()=>zone.classList.remove("drag");
    zone.ondrop=async e=>{e.preventDefault();zone.classList.remove("drag");await uploadFiles(e.dataTransfer.files)}}
}
async function newProject(){await act(async()=>{const p=await post("/api/projects",{series_id:$("new-series").value,title:$("new-title").value,mode:$("new-mode").value,music_enabled:$("new-music").checked});state.projectId=p.id;notice("Episode created")})}
function queued(result){if(result.job){setDirty(false);nav("queue");notice(result.job.message||"Queued")} }
async function pickFiles(){
  await act(async()=>{
    const button=document.querySelector('button[onclick="pickFiles()"]');
    if(button){button.disabled=true;button.setAttribute("aria-busy","true");button.textContent="Opening file pickerâ€¦"}
    try{
      const result=await post("/api/projects/"+state.projectId+"/pick");
      if(result.cancelled)notice("No files selected");
      else queued(result);
    }finally{
      if(button){button.removeAttribute("aria-busy");button.disabled=false;button.textContent="Choose files"}
    }
  });
}
async function importPaths(){await act(async()=>{
  const paths=[...new Set($("path-list").value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean))];
  if(!paths.length)throw new Error("Enter at least one file path.");
  queued(await post("/api/projects/"+state.projectId+"/import",{paths,background:true}));
})}
async function saveRecordingStart(id){
  await act(async()=>{
    const data={timestamp:$("recording-start-"+id).value,role:$("recording-role-"+id)?.value};
    for(const purpose of ["analysis","sync"]){
      const selection=$("recording-"+purpose+"-track-"+id);
      if(selection)data[purpose+"_audio_track"]=selection.value===""?null:Number(selection.value);
    }
    await post("/api/projects/"+state.projectId+"/assets/"+id+"/start",data);
    notice("Recording details saved");
  });
}
async function uploadFiles(files){
  if(!files?.length){notice("Drop at least one recording file",true);return}
  await act(async()=>queued(await uploadWithProgress("/api/projects/"+state.projectId+"/upload",files)));
}
async function startProduce(){await act(async()=>{await post("/api/projects/"+state.projectId+"/produce",{workflow_mode:$("workflow-mode")?.value||"collaborative"});nav("queue")})}
async function runProductionStage(){await act(async()=>{const stage=$("production-stage")?.value;if(!stage)throw new Error("Choose a production stage first.");queued({job:await post("/api/projects/"+state.projectId+"/stages/"+encodeURIComponent(stage),{})})})}
function queueView(c,p){
  const jobs=state.bootstrap.jobs||[];
  const items=p&&sessionStorage.getItem("studio-active-project-jobs")==="1"?jobs.filter(job=>job.project_id===p.id):jobs;
  c.innerHTML='<div class="panel"><h2>Background jobs</h2>'+(p?'<label class="check-row"><input type="checkbox" '+(sessionStorage.getItem("studio-active-project-jobs")==="1"?"checked":"")+' onchange="sessionStorage.setItem(\'studio-active-project-jobs\',this.checked?\'1\':\'0\');render()">Active project only</label>':'')+'<p class="muted small">Pause takes effect after the current operation. Cancel stops active FFmpeg work safely.</p>'+
    (items.map(j=>'<div class="list-item"><div class="row"><strong>'+esc(j.kind.toUpperCase())+' Â· '+esc(j.stage)+'</strong><span class="pill '+(["failed","needs_evidence"].includes(j.state)?"warn":"")+'">'+
      esc(j.state==="needs_evidence"?"Needs footage evidence":j.state)+'</span></div>'+
      '<div class="progress"><span style="width:'+pct(j.progress)+'%"></span></div>'+
      '<div class="row"><span class="small muted">'+esc(j.message)+'</span><span class="small">'+pct(j.progress)+'%</span></div>'+
      (j.estimated_remaining_seconds!==null&&j.estimated_remaining_seconds!==undefined?'<p class="small muted">Estimated remaining: '+esc(sec(j.estimated_remaining_seconds))+' · '+esc(j.estimate_note||"")+'</p>':'')+
      (j.stage_history?.length?'<details><summary>Stage history · '+j.stage_history.length+' attempt(s)</summary><ul class="small">'+j.stage_history.slice(-12).map(s=>'<li>'+esc(s.stage)+' · '+esc(s.state)+' · attempt '+esc(s.attempt)+(s.duration_seconds!==null&&s.duration_seconds!==undefined?' · '+esc(sec(s.duration_seconds)):"")+(s.error?' · '+esc(s.error):"")+'</li>').join("")+'</ul></details>':'')+
      (j.error?'<p class="qa-warn small">'+esc(j.error)+'</p>':"")+
      '<div class="button-row" style="margin-top:12px">'+
      (["running","queued","waiting_for_resources"].includes(j.state)?'<button class="secondary" onclick="controlJob(\''+j.id+'\',\'pause\')">Pause</button><button class="danger" onclick="controlJob(\''+j.id+'\',\'cancel\')">Cancel</button>':"")+
      (["paused","failed","cancelled"].includes(j.state)?'<button class="secondary" onclick="controlJob(\''+j.id+'\',\'resume\')">'+ (j.state==="paused"?"Resume job":"Retry job") +'</button>':"")+
      (["failed","cancelled"].includes(j.state)?'<button class="danger" data-remove-job="'+esc(j.id)+'">Remove job</button>':"")+
      '</div></div>').join("")||(jobs.length?'<p class="muted">No jobs for the active project. Clear the filter to see all jobs.</p>':'<p class="muted">No jobs yet.</p>'))+'</div>';
}
async function controlJob(id,action){await act(async()=>{await post("/api/jobs/"+id+"/"+action);notice(({pause:"Pause requested",resume:"Resume requested",cancel:"Cancellation requested"})[action]||"Job action requested")})}
function episodeEvidence(project){
  const summary=project.analysis_summary;
  if(!summary)return "";
  const deep=summary.deep_screen||{};
  const events=deep.events||[], rejected=deep.rejected||[];
  const discoveries=Array.isArray(deep.discovery)?deep.discovery:null;
  const evidenceState={pending:"Awaiting model review",error:"Review interrupted",review:"Needs inspection",
    no_change:"No visible change",supporting_clip:"Draft supporting clip",outcome_to_review:"Proposed outcome"};
  const rows=(items,format)=>items.slice(0,50).map(item=>'<li>'+format(item)+'</li>').join("")+
    (items.length>50?'<li>Showing the first 50 of '+items.length+' items.</li>':"");
  const location=item=>esc(item.source)+' Â· '+sec(item.at);
  const indexed=(summary.footage_index||[]).filter(item=>item.status==="indexed");
  const samples=indexed.reduce((total,item)=>total+(Number(item.samples)||0),0);
  const logs=(summary.discovered_logs||[]).map(esc).join(", ");
  const markers=project.marker_matches||[];
  return '<section class="panel" style="margin-top:16px"><h2>Footage evidence</h2><p>'+
    esc(summary.markers_matched||0)+' matched markers Â· '+esc(summary.transcribed_segments||0)+' speech segments'+
    (indexed.length?' Â· '+esc(samples)+' indexed frames':"")+
    (deep.ran?' Â· '+esc(deep.reviewed_windows??deep.windows??0)+' windows reviewed':"")+'</p>'+
    (logs?'<p>Matched InfoWriter logs: '+logs+'</p>':"")+
    (deep.context_sequences?.length?'<details><summary>'+esc(deep.context_selected||0)+' retained visual sequences · '+esc(deep.context_rejected||0)+' rejected</summary><ul>'+
      rows(deep.context_sequences,item=>sec(item.start)+'–'+sec(item.end)+' · '+esc(item.reason))+'</ul></details>':"")+
    connectedEvents(project)+
    (project.plan?.event_context?'<details><summary>Links in the saved plan</summary><p>'+
      esc(project.plan.event_context.selected_links)+' links among selected moments · '+
      esc(project.plan.event_context.unlinked_withheld.length)+' unlinked ranges held for review</p>'+
      (project.plan.event_context.reserved_arc?.length?'<p>The draft preserves a connected three-part sequence.</p>':'')+'<ul>'+
      rows(project.plan.event_context.edges.filter(link=>!link.cross_recording),link=>esc(link.kind+' · '+link.basis+' · '+link.shared_subjects.join(", ")))+
      rows(project.plan.event_context.nodes.flatMap(node=>(node.visual_leads||[]).map(lead=>({...lead,source:node.asset_id}))).slice(0,24),
        lead=>esc('Visual suggestion · '+lead.subject+' · '+Number(lead.at).toFixed(1)+'s'+' · source '+lead.source))+'</ul></details>':"")+
    (project.plan?.editorial_decisions?.length?'<details><summary>Editorial decisions</summary><ul>'+
      rows(project.plan.editorial_decisions.filter(item=>/^[a-zA-Z0-9_-]+$/.test(item.candidate_id)),item=>
        esc(sec(item.start)+'–'+sec(item.end)+' · '+item.technique+' · '+item.intensity)+' · '+esc(item.reason)+
        ' · '+(item.selected?"Selected":"Unused")+
        ' <button class="secondary" onclick="editorialFeedback(\''+esc(item.candidate_id)+'\',\'keep\')">Keep next draft</button>'+
        ' <button class="secondary" onclick="editorialFeedback(\''+esc(item.candidate_id)+'\',\'reject\')">Exclude next draft</button>'+
        ' <button class="secondary" onclick="editorialFeedback(\''+esc(item.candidate_id)+'\',\'reject_technique\')">Simplify technique</button>')+'</ul></details>':"")+
    (project.plan?.creative_review?.findings?.length?'<details><summary>Creative review</summary><ul>'+
      rows(project.plan.creative_review.findings,esc)+'</ul></details>':"")+
    (markers.length?'<details><summary>'+markers.length+' InfoWriter events</summary><ul>'+
      rows(markers,item=>esc(item.label)+' Â· '+(item.asset_id?sec(item.offset):'Unmatched')+' Â· '+esc(item.reason))+
      '</ul></details>':"")+
    (discoveries?.length?'<details><summary>'+discoveries.length+' visual candidates to review</summary><ul>'+
      rows(discoveries,item=>location(item)+' · '+esc(evidenceState[item.selection]||'Needs inspection')+
        ' · '+esc(item.reason||'')+(item.subject?' · '+esc(item.subject):'')+
        (item.before&&item.during&&item.after?'<dl><dt>Before</dt><dd>'+esc(item.before)+
          '</dd><dt>During</dt><dd>'+esc(item.during)+'</dd><dt>After</dt><dd>'+esc(item.after)+'</dd></dl>':''))+
      '</ul></details>':"")+
    (!discoveries&&events.length?'<details><summary>'+events.length+' unverified visual leads</summary><ul>'+
      rows(events,item=>location(item)+' Â· '+esc(item.subject)+' Â· '+esc(item.before)+' â†’ '+esc(item.after))+'</ul></details>':"")+
    (!discoveries&&rejected.length?'<details><summary>'+rejected.length+' rejected windows</summary><ul>'+
      rows(rejected,item=>location(item)+' Â· '+esc(item.reason))+'</ul></details>':"")+
    '</section>';
}
function pictureIndexView(index){
  if(!index?.shots?.length)return "";
  return '<details class="panel" style="margin-top:16px"><summary>Timeline and source markers</summary>'+
    '<p>'+index.sources.map(item=>esc(item.name)+' · '+sec(item.unique_seconds)+' used').join(' / ')+'</p>'+
    '<label for="shot-filter">Find a shot or marker</label> <input id="shot-filter" type="search">'+
    '<ol id="shot-results">'+index.shots.map(shot=>'<li><button type="button" class="secondary" data-edit-time="'+
      esc(shot.edit_start)+'">'+sec(shot.edit_start)+' · '+esc(shot.label)+'</button> '+
      esc(shot.source)+' · '+sec(shot.source_start)+'–'+sec(shot.source_end)+
      (shot.markers.length?'<ul>'+shot.markers.map(mark=>'<li>'+sec(mark.edit_time)+' · '+esc(mark.label)+'</li>').join('')+'</ul>':'')+
      '</li>').join('')+'</ol></details>';
}
function draftEditor(container,project){
  const node=container.querySelector("[data-cut-editor]");
  if(!node)return;
  const kind=node.querySelector("select");
  const body=node.querySelector("[data-cut-body]");
  const note=node.querySelector("[data-cut-note]");
  let draft=null, busy=false, request=0;
  const route=()=>"/api/projects/"+encodeURIComponent(project.id)+"/timeline-drafts/"+kind.value;
  const sourceName=id=>project.assets?.find(asset=>asset.id===id)?.name||id;
  function draw(){
    if(!draft){
      const candidates=(project.candidates||[]).filter(clip=>clip.format==="short");
      body.innerHTML=(kind.value==="short"&&candidates.length?'<label>Start with a candidate<select data-cut-seed>'+
        '<option value="">Empty draft</option>'+candidates.map(clip=>'<option value="'+esc(clip.id)+'">'+
        esc(clip.label||clip.id)+'</option>').join("")+'</select></label>':'')+
        '<button type="button" data-cut-action="initialize">Create draft</button>';
      return;
    }
    const cut=draft.cut;
    const review=draft.review;
    body.innerHTML='<p class="muted">'+cut.fps+' fps · Edits autosave to this draft.</p>'+
      (review?'<p class="muted">'+review.duration_frames+' frames · '+review.active_audio_clips+' active audio clips · '+
        review.picture_gaps.length+' picture gaps</p><p class="muted">'+esc(review.render_blocker)+'</p>':'')+
      '<div class="button-row"><button type="button" data-cut-action="undo" '+(draft.can_undo?"":"disabled")+'>Undo</button>'+
      '<button type="button" data-cut-action="redo" '+(draft.can_redo?"":"disabled")+'>Redo</button>'+
      '<button type="button" data-cut-action="picture">Add picture track</button>'+
      '<button type="button" data-cut-action="audio">Add audio track</button></div>'+
      cut.tracks.map(track=>'<details open><summary>'+esc(track.id)+' · '+esc(track.kind)+' · '+track.clips.length+' clips</summary>'+
        '<form data-track="'+esc(track.id)+'" class="fields">'+
        '<label>Source<select name="asset" required><option value="">Select media</option>'+
        (project.assets||[]).filter(asset=>track.kind==="picture"?asset.kind==="video":asset.kind==="audio"||
          (asset.kind==="video"&&asset.media?.audio_streams)).map(asset=>'<option value="'+esc(asset.id)+'">'+esc(asset.name)+'</option>').join("")+
        '</select></label><label>Edit start (frames)<input name="at" type="number" value="0" min="0" required></label>'+
        '<label>Source in (frames)<input name="in" type="number" value="0" min="0" required></label>'+
        '<label>Source out (frames)<input name="out" type="number" min="1" required></label>'+
        '<button type="submit">Insert clip</button></form>'+
        track.clips.map(clip=>'<form data-track="'+esc(track.id)+'" data-clip="'+esc(clip.id)+'" class="fields">'+
          '<p>'+esc(sourceName(clip.asset))+'</p>'+
          '<label>Edit start or split point<input name="at" type="number" min="0" value="'+clip.at+'" required></label>'+
          '<label>Source in<input name="in" type="number" min="0" value="'+clip.in+'" required></label>'+
          '<label>Source out<input name="out" type="number" min="1" value="'+clip.out+'" required></label>'+
          '<button type="submit" value="trim">Apply range</button><button type="submit" value="split">Split</button>'+
          '<button type="submit" value="remove">Remove clip</button></form>').join("")+'</details>').join("");
  }
  async function load(){
    const version=++request;
    body.replaceChildren();
    note.textContent="Loading draft…";
    try{
      const current=await api(route());
      if(version!==request)return;
      draft=current;
      draw();
      note.textContent=current?.recovered?"Recovered the previous autosave.":"";
    }catch(error){if(version===request)note.textContent=error.message;}
  }
  async function change(payload){
    if(busy)return;
    busy=true;kind.disabled=true;
    try{
      draft=await post(route(),{...payload,revision:draft?.revision??null});
      draw();note.textContent="Draft saved.";
    }catch(error){
      note.textContent=error.message;
      if(error.message.startsWith("Draft changed."))await load();
    }
    finally{busy=false;kind.disabled=false;}
  }
  const id=prefix=>prefix+"-"+Array.from(crypto.getRandomValues(new Uint8Array(8)),
    byte=>byte.toString(16).padStart(2,"0")).join("");
  node.addEventListener("toggle",()=>{if(node.open)load();});
  kind.addEventListener("change",load);
  body.addEventListener("click",event=>{
    const action=event.target.closest("[data-cut-action]")?.dataset.cutAction;
    if(!action)return;
    if(action==="picture"||action==="audio"){
      change({action:"edit",command:{action:"add-track",kind:action,track:id(action)}});
    }else{
      const seed=action==="initialize"?body.querySelector("[data-cut-seed]")?.value:null;
      change(seed?{action,candidate_id:seed}:{action});
    }
  });
  body.addEventListener("submit",event=>{
    event.preventDefault();
    const form=event.target,values=new FormData(form);
    const action=form.dataset.clip?event.submitter?.value||"trim":"insert";
    change({action:"edit",command:{action,track:form.dataset.track,id:form.dataset.clip||id("clip"),
      asset:values.get("asset"),at:Number(values.get("at")),in:Number(values.get("in")),out:Number(values.get("out")),
      new_id:id("clip")}});
  });
}
function episodesView(c,p){
  if(!p){c.innerHTML=emptyProject();return}
  const segs=p.plan?.segments||[];
  const footageSeconds=segs.reduce((total,segment)=>total+Math.max(0,(Number(segment.end)||0)-(Number(segment.start)||0)),0);
  const sourceSeconds=(p.assets||[]).filter(asset=>asset.kind==="video"&&["clean","gameplay"].includes(asset.role)).reduce((total,asset)=>total+(Number(asset.media?.duration)||0),0);
  c.innerHTML='<div class="grid two"><div class="panel"><h2>'+ (p.status==="needs_evidence"?"Diagnostic preview":"First cut")+'</h2>'+
    (p.rough_preview?'<video class="media" controls src="'+mediaUrl(p.rough_preview)+'"></video>':
      '<p class="muted">'+(p.status==="needs_evidence"?"No first cut was created. Review the footage evidence before retrying.":"Produce Episode to make a preview.")+'</p>')+
    '</div><div class="panel"><h2>Final review export</h2>'+
    (p.final_video?previewVideo(p.final_video,p.subtitle_file?.replace(/\.srt$/,".vtt")):'<p class="muted">Record all voiceovers, then Continue Production.</p>')+
    (p.music_free_video?'<p><a class="ghost" href="'+mediaUrl(p.music_free_video)+'" download>Download music-free episode</a></p>':"")+
    (p.subtitle_file?'<p><a class="ghost" href="'+mediaUrl(p.subtitle_file)+'" download>Download subtitles (SRT)</a></p>':'<p class="qa-warn small">Subtitles: '+esc(p.subtitle_status||"not generated")+'</p>')+
    '</div></div>'+episodeEvidence(p)+pictureIndexView(p.picture_index)+'<details class="panel" data-cut-editor><summary>Editable drafts</summary><p>These drafts are separate from production exports.</p><label>Draft<select><option value="episode">Episode</option><option value="short">Short</option></select></label><p role="status" data-cut-note></p><div data-cut-body></div></details><div class="panel" style="margin-top:16px"><h2>Selected footage</h2>'+
    (segs.length?'<p class="muted">'+segs.length+' segments Â· '+sec(footageSeconds)+' of selected gameplay'+(sourceSeconds?' Â· '+sec(sourceSeconds)+' imported':'')+'</p>':"")+
    (p.plan?.story_summary?'<p class="muted">'+esc(p.plan.story_summary)+'</p>':"")+'<div class="list">'+
    (segs.map((s,i)=>'<div class="list-item segment"><div class="number">'+String(i+1).padStart(2,"0")+'</div><div><strong>'+esc(s.label)+'</strong>'+
      '<div class="meta">'+esc(s.source_path)+' Â· '+sec(s.start)+'â€“'+sec(s.end)+'</div>'+
      '<div class="meta">'+esc(s.evidence.join("; "))+'</div></div><span class="pill '+(s.confidence<.5?"warn":"")+'">'+Math.round(s.confidence*100)+'% evidence</span></div>').join("")||'<p class="muted">No first cut yet.</p>')+
    '</div></div>';
  draftEditor(c,p);
  const filter=c.querySelector('#shot-filter'),list=c.querySelector('#shot-results');
  if(filter&&list){
    filter.addEventListener('input',()=>{for(const row of list.children)row.hidden=!row.textContent.toLowerCase().includes(filter.value.trim().toLowerCase())});
    list.addEventListener('click',event=>{
      const button=event.target.closest('button[data-edit-time]'),video=c.querySelector('video');
      if(button&&video){video.currentTime=Number(button.dataset.editTime);video.focus()}
    });
  }
}

function voiceView(c,p){
  if(!p?.voice_blocks?.length||p.status==="needs_evidence"){c.innerHTML='<div class="panel"><h2>No voiceover session yet</h2><p class="muted">Produce Episode first. All narration requests will appear here together.</p></div>';return}
  const complete=p.voice_blocks.filter(b=>b.recording).length;
  const linked=Object.entries(p.attached_scripts||{}).map(([id,title])=>
    '<li><a href="/api/scripts/'+esc(id)+'/export/md">'+esc(title)+'</a></li>').join("");

  const segs=p.plan?.segments||[];
  c.innerHTML=(linked?'<section class="panel"><h2>Attached scripts</h2><ul>'+linked+'</ul></section>':"")+'<div class="grid two"><div class="panel"><h2>Record all voiceovers</h2>'+
    '<p class="muted">'+complete+' of '+p.voice_blocks.length+' blocks recorded. Your microphone stays local; each take is saved to this project.</p>'+
    '<div class="field"><label>Microphone</label><select id="mic-select"><option value="">Default microphone</option></select></div>'+
    '<div class="button-row"><button class="secondary" onclick="loadMics()">Refresh microphones</button>'+
    '<button class="primary" onclick="guidedVoice()">Start guided session</button></div></div>'+
    '<div class="panel"><h2>Relevant footage</h2>'+
    (p.rough_preview?'<video id="voice-preview" class="media" controls src="'+mediaUrl(p.rough_preview)+'"></video>':'<p class="muted">First-cut preview unavailable.</p>')+
    '</div></div><div class="stack" style="margin-top:16px">'+
    p.voice_blocks.map((b,i)=>'<div class="panel voice-card '+(state.voiceIndex===i?"current":"")+'" id="voice-'+i+'">'+
      '<div class="row"><h2>'+(i+1)+'. '+esc(b.screen)+'</h2><span class="pill '+(b.recording?"":"warn")+'">'+(b.recording?"RECORDED":"NEEDS VO")+'</span></div>'+
      '<p class="meta">Target '+sec(b.target_seconds)+' Â· '+esc(b.note)+'</p>'+
      '<textarea id="script-'+i+'" aria-label="Narration text for block '+(i+1)+'">'+esc(b.suggested)+'</textarea>'+
      '<div class="button-row" style="margin-top:12px"><button class="secondary" onclick="previewBlock('+i+')">Play footage</button>'+
      '<button class="secondary" onclick="saveScript('+i+')">Save text</button>'+
      '<button class="primary" id="record-'+i+'" onclick="toggleRecord('+i+')">Record / rerecord</button>'+
      '<label class="small-button">Import WAV or audio<input type="file" accept="audio/*" style="display:none" onchange="voiceUpload('+i+',this.files[0])"></label>'+
      (b.recording?'<audio controls src="/files/'+state.projectId+'/Voiceovers/'+encodeURIComponent(b.recording.split(/[\\/]/).pop())+'"></audio>':"")+
      '</div>'+
      ((b.takes||[]).length?'<label>Saved take <select id="take-'+i+'">'+b.takes.map((take,j)=>
        '<option value="'+esc(take.id)+'" '+(take.id===b.active_take?'selected':'')+'>Take '+(j+1)+' · '+sec(take.duration)+'</option>').join("")+
        '</select></label><button class="secondary" onclick="editVoiceTake('+i+',&quot;select&quot;)">Use selected take</button>':"")+
      '<label>Timeline placement in seconds (blank uses matching shot) <input type="number" min="0" step="any" id="voice-at-'+i+
      '" value="'+esc(b.timeline_at??"")+'"></label><button class="secondary" onclick="editVoiceTake('+i+',&quot;place&quot;)">Save placement</button>'+
      (b.take_undo?.length?'<button class="secondary" onclick="editVoiceTake('+i+',&quot;undo&quot;)">Undo narration change</button>':"")+
      '</div>').join("")+'</div>'+
    '<div class="panel" style="margin-top:16px"><p class="muted small">To hear an explicit placement, render the Editing Workspace draft with matching recorded voiceover enabled. A take that does not fit stays available for review.</p>'+
    '<button class="primary" '+(complete===p.voice_blocks.length?"":"disabled")+' onclick="continueProduction()">Continue Production</button></div>';
  loadMics(false);
}
async function editVoiceTake(index,action){
  const block=state.project.voice_blocks[index];
  const raw=$("voice-at-"+index).value;
  await act(async()=>{
    await post("/api/projects/"+state.projectId+"/voice/"+block.id+"/take",{action,
      id:$("take-"+index)?.value,at:raw===""?null:Number(raw)});
    notice("Narration changes saved");
  });
}
async function loadMics(request=true){
  try{
    if(request){const stream=await navigator.mediaDevices.getUserMedia({audio:true});stream.getTracks().forEach(t=>t.stop())}
    const devices=await navigator.mediaDevices.enumerateDevices();
    const options=devices.filter(x=>x.kind==="audioinput").map(x=>'<option value="'+esc(x.deviceId)+'">'+esc(x.label||"Microphone")+'</option>');
    if($("mic-select"))$("mic-select").innerHTML='<option value="">Default microphone</option>'+options.join("");
  }catch(err){if(request)notice("Microphone access: "+err.message,true)}
}
function guidedVoice(){state.voiceIndex=state.project.voice_blocks.findIndex(b=>!b.recording);if(state.voiceIndex<0)state.voiceIndex=0;render();$("voice-"+state.voiceIndex)?.scrollIntoView({behavior:"smooth",block:"center"})}
function previewBlock(index){
  const video=$("voice-preview"),segment=state.project.plan?.segments[index];
  if(video&&segment){video.muted=!!state.recorder;video.currentTime=segment.timeline_start||0;video.play()}
}
async function saveScript(index){
  const block=state.project.voice_blocks[index];
  await act(async()=>{await post("/api/projects/"+state.projectId+"/voice/"+block.id+"/text",{text:$("script-"+index).value});notice("Narration saved")})
}
async function toggleRecord(index){
  if(state.recorder){state.recorder.stop();return}
  const block=state.project.voice_blocks[index];
  try{
    const device=$("mic-select")?.value;
    state.stream=await navigator.mediaDevices.getUserMedia({audio:device?{deviceId:{exact:device}}:true});
    let format=MediaRecorder.isTypeSupported("audio/webm;codecs=opus")?"audio/webm;codecs=opus":"";
    const chunks=[];
    state.recorder=new MediaRecorder(state.stream,format?{mimeType:format}:{});
    state.recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
    state.recorder.onstop=async()=>{
      const blob=new Blob(chunks,{type:state.recorder.mimeType||"audio/webm"});
      state.stream.getTracks().forEach(t=>t.stop());
      state.recorder=null;state.stream=null;
      await voiceUpload(index,new File([blob],block.id+".webm",{type:blob.type}));
    };
    state.recorder.start();
    $("record-"+index).textContent="Stop recording";
    $("record-"+index).classList.add("danger");
    previewBlock(index);
  }catch(err){notice("Could not record: "+err.message,true)}
}
async function voiceUpload(index,file){
  if(!file)return;
  const block=state.project.voice_blocks[index];
  await act(async()=>{
    const form=new FormData();form.append("file",file);
    const result=await api("/api/projects/"+state.projectId+"/voice/"+block.id+"/recording",
      {method:"POST",body:form});
    if(result.production_job){nav("queue");notice("Voiceovers saved. Final editing started.");return}
    state.voiceIndex=Math.min(index+1,state.project.voice_blocks.length-1);
    notice("Voiceover saved");
  });
  $("voice-"+state.voiceIndex)?.scrollIntoView({behavior:"smooth",block:"center"});
}
async function continueProduction(){await act(async()=>{await post("/api/projects/"+state.projectId+"/continue");nav("queue")})}
function thumbnailView(c,p){
  if(!p?.thumbnails?.length){c.innerHTML='<div class="panel"><h2>No thumbnails yet</h2><p class="muted">Produce Episode to extract actual gameplay frames and create three options.</p></div>';return}
  c.innerHTML='<div class="grid">'+p.thumbnails.map((t,i)=>'<div class="panel"><h2>Option '+(i+1)+'</h2>'+
    '<img class="thumb" src="'+mediaUrl(t.png)+'" alt="Actual gameplay thumbnail option '+(i+1)+'">'+
    '<p class="muted small">Built from a frame in your imported recording. Editable layout data and source frame are saved in the project.</p>'+
    '<a class="ghost" href="'+mediaUrl(t.png)+'" download>Download PNG</a></div>').join("")+'</div>';
}
function shortsView(c,p){
  const shorts=p?.shorts||[];
  const analysis=p?.analysis_summary;
  const visualCounts=analysis?.visual_screen||{};
  const summary=analysis?'<div class="panel"><h2>Candidate evidence</h2><p>'+
    esc(analysis.shorts_candidates)+' Short candidates Â· '+esc(analysis.markers_matched)+' matched markers Â· '+
    esc(analysis.markers_unmatched)+' unmatched markers</p><p class="muted small">'+
    esc(analysis.audio_streams)+' audio streams Â· '+esc(analysis.microphone_sources)+' explicit microphone sources Â· '+
    esc(analysis.transcribed_segments)+' transcript segments</p><p class="muted small">'+
    esc(visualCounts["visual review candidates"]||0)+' visual review leads Â· '+
    esc(visualCounts.static||0)+' static samples Â· '+esc(visualCounts["program away windows skipped"]||0)+' away windows skipped</p></div>':"";
  c.innerHTML='<div class="panel"><h2>Vertical exports</h2>'+
    '<p class="muted small">Candidates can come from markers, transcripts or visual transitions. Review visual leads before publishing. Source audio requires approval.</p></div>'+summary+
    (shorts.length?'<div class="grid" style="margin-top:16px">'+shorts.map((s,i)=>
      '<div class="panel"><h2>Short '+(i+1)+'</h2>'+previewVideo(s.captioned_video||s.video,s.captioned_video?"":s.caption_track)+
      (s.captioned_video?'<a class="ghost" href="'+mediaUrl(s.captioned_video)+'" download>Download captioned Short</a> <a class="ghost" href="'+mediaUrl(s.video)+'" download>Clean video</a> ':"")+
      (s.subtitle_file?'<a class="ghost" href="'+mediaUrl(s.subtitle_file)+'" download>Download captions</a>':"")+
      (s.cover?'<a class="ghost" href="'+mediaUrl(s.cover)+'" download>Download cover</a>':"")+
      '<p class="muted small">'+(s.requires_visual_review?'Visual lead: verify the event before publishing. ':'')+
      esc(s.status==="needs_audio"?"Needs approved audio before publishing. ":"")+esc(s.audio_note)+'<br>'+esc(s.source)+' Â· '+sec(s.start)+'â€“'+sec(s.end)+'</p></div>').join("")+'</div>':
      '<div class="panel" style="margin-top:16px"><p class="muted">No qualifying Short was found or final production has not run yet. The app does not fill slots with weak clips.</p></div>');
}
function copyField(value){
  if(!value.trim()){notice("This publishing field is empty",true);return}
  if(!navigator.clipboard?.writeText){notice("Clipboard unavailable. Select and copy the text directly.",true);return}
  navigator.clipboard.writeText(value).then(()=>notice("Copied")).catch(e=>notice(e.message,true));
}
function publishingView(c,p){
  if(!p?.publishing){c.innerHTML='<div class="panel"><h2>Publishing package pending</h2><p class="muted">Produce Episode to generate a draft, then finish voiceovers for final timings.</p></div>';return}
  const d=p.publishing;
  const fields=[["title","Publication title"],["description","Description"],["pinned_comment","Pinned comment"],
    ["discord","Discord post"],["tiktok","TikTok caption"],["youtube_shorts","Shorts caption"]];
  c.innerHTML='<div class="panel highlight"><h2>Manual upload package</h2><p class="muted">Drafts require final creative review. Nothing is uploaded automatically.</p>'+
    '<span class="pill warn">'+esc(d.status)+'</span></div>'+
    '<div class="stack" style="margin-top:16px">'+fields.map(([key,label])=>
      '<div class="panel"><div class="row"><h2>'+label+'</h2><button class="secondary" data-copy="'+key+'" aria-label="Copy '+esc(label.toLowerCase())+'">Copy</button></div>'+
      '<textarea id="publish-'+key+'" aria-label="'+esc(label)+'">'+esc(d[key])+'</textarea></div>').join("")+
    '<div class="panel"><h2>Chapters</h2><p class="muted small">'+esc(d.chapters_note)+'</p><pre>'+
    esc((d.chapters||[]).filter(x=>x?.time&&x?.label).map(x=>x.time+" "+x.label).join("\n")||"No chapters yet")+'</pre><p class="muted">Tags: '+esc((d.tags||[]).join(", "))+'</p></div>'+
    '<div class="panel"><button class="primary" onclick="savePublishing()">Save publishing edits</button></div></div>';
  c.querySelectorAll("[data-copy]").forEach(b=>b.onclick=()=>copyField($("publish-"+b.dataset.copy).value));
}
async function savePublishing(){await act(async()=>{let changes={};for(const key of ["title","description","pinned_comment","discord","tiktok","youtube_shorts"])changes[key]=$("publish-"+key).value;await post("/api/projects/"+state.projectId+"/publishing",changes);notice("Publishing draft saved")})}
function libraryView(c){
  c.innerHTML='<div class="panel"><h2>Find gameplay clips</h2><input id="clip-query" aria-label="Search gameplay clips"> '+
    '<button class="secondary" onclick="findClips()">Search</button><div id="clip-results"></div></div>'+
    '<div class="panel"><h2>Projects</h2><div class="list">'+
    (state.bootstrap.projects.map(p=>'<button class="list-item" style="text-align:left;color:inherit" onclick="openProject(\''+p.id+'\')"><strong>'+
      esc(p.title)+'</strong><div class="meta">'+esc(p.series_id)+' Â· '+esc(p.status)+' Â· '+esc(p.created_at)+'</div></button>').join("")||
      '<p class="muted">No projects yet.</p>')+'</div></div>';
}
async function findClips(){
  try {
    const query=$("clip-query").value.trim();
    if(!query){$("clip-results").textContent="Enter a gameplay search term.";return}
    const clips=await api("/api/clips?q="+encodeURIComponent(query));
    $("clip-results").innerHTML=clips.map(clip=>'<div class="list-item"><strong>'+esc(clip.label)+'</strong>'+
      '<div class="meta">'+esc(clip.source_path)+' Â· '+sec(clip.start)+'â€“'+sec(clip.end)+'</div>'+
      '<div class="meta">'+esc([...clip.evidence,clip.visual_description].filter(Boolean).join(" Â· "))+'</div></div>').join("")||'<p>No matching clips.</p>';
  } catch(error){notice(error.message,true)}
}
function openProject(id){state.projectId=id;nav("dashboard");refresh()}
function settingsView(c){
  const s=state.bootstrap.settings, prefs=state.bootstrap.preferences;
  c.innerHTML='<div class="grid two"><div class="panel"><h2>Processing</h2>'+
    '<div class="field"><label>Mode</label><select id="setting-mode">'+
    ["low_resource","fast","balanced","high_quality"].map(v=>'<option '+(s.mode===v?"selected":"")+' value="'+v+'">'+v.replaceAll("_"," ")+'</option>').join("")+
    '</select></div><div class="field"><label>When to process</label><select id="setting-schedule">'+
    [["anytime","Any time"],["idle","After three idle minutes"],["overnight","Overnight (11 PMâ€“7 AM)"]].map(([id,label])=>
      '<option value="'+id+'" '+((s.processing_schedule||"anytime")===id?"selected":"")+'>'+label+'</option>').join("")+'</select></div>'+
    '<label><input type="checkbox" id="setting-finish-voice" '+(s.finish_after_voiceover!==false?"checked":"")+'> Finish production after the last voiceover</label><br>'+
    '<button class="secondary" onclick="enableNotifications()">Enable desktop notifications</button>'+
    '<div class="field"><label>CPU threads</label><input id="setting-threads" type="number" min="1" max="16" value="'+esc(s.cpu_threads)+'"></div>'+
    '<div class="field"><label>Hardware encoder</label><select id="setting-encoder">'+
    ["auto","cpu","amf"].map(v=>'<option '+(s.hardware_encoder===v?"selected":"")+' value="'+v+'">'+v+'</option>').join("")+'</select></div>'+
    '<label><input id="setting-audio-rights" type="checkbox" '+(s.source_audio_rights_confirmed?"checked":"")+'> I have confirmed rights to the source audio</label><br>'+
    '<label><input id="setting-source-audio" type="checkbox" '+(s.use_source_audio?"checked":"")+'> Mix source audio beneath narration</label></div>'+
    '<div class="panel"><h2>Local AI</h2>'+
    '<div class="field"><label for="setting-ollama-url">Ollama endpoint</label>'+
    '<input id="setting-ollama-url" value="'+esc(s.ollama_url||"http://127.0.0.1:11434")+'"></div>'+
    '<div class="field"><label for="setting-model">Installed Ollama model</label>'+
    '<select id="setting-model"><option value="'+esc(s.ollama_model||"")+'">'+esc(s.ollama_model||"Connect to list models")+'</option></select></div>'+
    '<div class="field"><label for="setting-inference-timeout">Inference timeout (seconds)</label>'+
    '<input id="setting-inference-timeout" type="number" min="5" max="900" value="'+esc(s.ollama_inference_timeout||120)+'"></div>'+
    '<div class="button-row"><button class="secondary" onclick="probeOllama(false)">Test connection</button>'+
    '<button class="secondary" onclick="probeOllama(true)">Test inference</button></div>'+
    '<p id="ollama-status" role="status" aria-live="polite" class="small muted"></p>'+
    '<div class="field"><label>Context window</label><input id="setting-context" type="number" value="'+esc(s.ollama_context)+'"></div>'+
    '<div class="field"><label>Local Whisper model folder</label><input id="setting-whisper" value="'+esc(s.whisper_model_path)+'"></div>'+
    '<label><input id="setting-burn-captions" type="checkbox" '+(s.burn_short_captions!==false?"checked":"")+'> Render captions into an additional Short upload copy</label><br>'+
    '<label><input id="setting-visual" type="checkbox" '+(s.visual_analysis?"checked":"")+'> Describe selected frames with an installed local vision model</label>'+
    '<p class="muted small">No model download or paid service starts automatically.</p></div></div>'+
    '<div class="panel" style="margin-top:16px"><h2>Completed recording folders</h2>'+
    '<div class="field"><label>One folder per line. Optionally prefix it with a role such as clean | or microphone |.</label><textarea id="setting-watch">'+esc((s.watch_directories||[]).map(folder=>s.watch_roles?.[folder]?s.watch_roles[folder]+" | "+folder:folder).join("\n"))+'</textarea></div>'+
    '<div class="field"><label>InfoWriter marker folder</label><input id="setting-markers" value="'+esc(s.marker_directory||"")+'"></div>'+
    '<div class="field"><label>Wait after the file stops changing (seconds)</label><input id="setting-stable" type="number" min="30" value="'+esc(s.stable_recording_seconds||90)+'"></div>'+
    '<label><input id="setting-auto-produce" type="checkbox" '+(s.auto_start_production!==false?"checked":"")+'> Start producing after import</label><br>'+
    '<label><input id="setting-auto-resume" type="checkbox" '+(s.resume_interrupted_jobs?"checked":"")+'> Resume interrupted jobs when Studio opens</label><br>'+
    '<label><input id="setting-watch-on" type="checkbox" '+(s.auto_prepare_completed_recordings?"checked":"")+'> Detect stable, finished files automatically</label></div>'+
    '<label><input id="setting-broll" type="checkbox" '+(s.allow_archive_broll?"checked":"")+'> Allow clearly labeled B-roll from previously approved episodes</label>'+
    '<div class="panel" style="margin-top:16px"><h2>Series profiles</h2>'+
    '<div class="field"><label>Series</label><select id="series-select" onchange="seriesChanged()"><option value="">New series</option>'+
    state.bootstrap.profiles.map(p=>'<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>').join("")+'</select></div>'+
    '<div class="field"><label>Series name</label><input id="series-name"></div>'+
    '<div class="field"><label>Game</label><input id="series-game"></div>'+
    '<div class="field"><label>Long-term goal</label><input id="series-goal"></div>'+
    '<div class="field"><label>YouTube description template</label><textarea id="series-description"></textarea>'+
    '<label class="small-button">Import TXT or Markdown<input type="file" accept=".txt,.md" style="display:none" onchange="importDescription(this.files[0])"></label></div>'+
    '<div class="field"><label>Preferred release times</label><input id="series-release"></div>'+
    '<div class="field"><label>Confirmed context</label><textarea id="series-context"></textarea></div>'+
    '<div class="field"><label>Rules, one per line</label><textarea id="series-rules"></textarea></div>'+
    '<button class="secondary" onclick="saveSeries()">Save series profile</button></div>'+
    '<div class="panel" style="margin-top:16px"><h2>Creator preferences</h2>'+
    ["pacing","narration_style","music","subtitles","thumbnails","episode_structure","transitions","episode_duration","humor"].map(k=>
      '<div class="field"><label>'+k.replaceAll("_"," ")+'</label><input id="pref-'+k+'" value="'+esc(prefs[k]||"")+'"></div>').join("")+
    '<label><input type="checkbox" id="pref-reset"> Reset previous approval and revision history when saving</label></div>'+
    '<button class="primary" style="margin-top:16px" onclick="saveAllSettings()">Save settings</button>';
  $("series-select").value=state.bootstrap.profiles[0]?.id||"";
  seriesChanged();
  probeOllama(false);
}
async function importDescription(file){
  if(file)$("series-description").value=(await file.text()).slice(0,20000);
}
function seriesChanged(){
  const p=state.bootstrap.profiles.find(x=>x.id===$("series-select").value)||{};
  $("series-name").value=p.name||"";
  $("series-game").value=p.game||"";
  $("series-goal").value=p.long_term_goal||"";
  $("series-context").value=p.confirmed_context||"";
  $("series-description").value=p.description_template||"";
  $("series-release").value=p.release_preference||"";
  $("series-rules").value=(p.rules||[]).join("\n");
}
async function saveSeries(){
  await act(async()=>{
    const existing=state.bootstrap.profiles.find(x=>x.id===$("series-select").value)||{};
    const payload={...existing,name:$("series-name").value,game:$("series-game").value,
      long_term_goal:$("series-goal").value,confirmed_context:$("series-context").value,
      rules:$("series-rules").value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean),
      description_template:$("series-description").value,release_preference:$("series-release").value,
      creator:existing.creator||"Dark Sc0r"};
    const result=await post("/api/profiles",payload);
    const profiles=state.bootstrap.profiles.filter(profile=>profile.id!==result.id);
    state.bootstrap.profiles=[...profiles,result];
    const selector=$("series-select");
    if(![...selector.options].some(option=>option.value===result.id))selector.add(new Option(result.name,result.id));
    selector.value=result.id;
    selector.selectedOptions[0].textContent=result.name;
    for(const key of [...dirtyControls])if(key.startsWith("series-"))dirtyControls.delete(key);
    if(!dirtyControls.size)setDirty(false);
    notice("Series profile saved");
  },{preserve:true});
}
async function enableNotifications(){
  if(!globalThis.Notification){notice("This browser does not offer desktop notifications",true);return}
  const permission=await Notification.requestPermission();
  notice(permission==="granted"?"Studio notifications enabled":"Notifications are unavailable");
}
async function probeOllama(inference){
  const output=$("ollama-status"), endpoint=$("setting-ollama-url");
  const model=$("setting-model"), timeout=$("setting-inference-timeout");
  if(!output||!endpoint||!model||!timeout)return;
  const value=endpoint.value.trim();
  const selected=model.value;
  if(inference&&(!timeout.checkValidity()||!timeout.value)){
    output.className="small qa-warn";
    output.textContent="Enter a timeout from 5 to 900 seconds.";
    return;
  }
  const token=String(Number(output.dataset.probe||0)+1);
  output.dataset.probe=token;
  output.className="small muted";
  output.textContent=inference?"Checking connection, loading the model, then testing inferenceâ€¦":"Checking the Ollama endpointâ€¦";
  try{
    const result=await post("/api/ollama/"+(inference?"inference":"connection"),
      {endpoint:value,model:selected,inference_timeout:Number(timeout.value)});
    if($("ollama-status")!==output||endpoint.value.trim()!==value||output.dataset.probe!==token)return;
    if(result.available){
      const names=result.models||[];
      const active=names.includes(selected)?selected:(result.selected_model||"");
      model.innerHTML='<option value="">'+(names.length?"Choose an installed model":"No installed models")+'</option>'+
        names.map(name=>'<option value="'+esc(name)+'">'+esc(name)+'</option>').join("");
      model.value=active;
      if(!inference){
        output.textContent="Connected to "+result.endpoint+" Â· "+names.length+" installed model(s)."+
          (active&&selected&&active!==selected?" Save settings to use the current selection.":"");
        output.className="small qa-good";
        return;
      }
    }
    const phases={connection:"Connection check",model_selection:"Model selection",model_loading:"Model load",inference:"Inference"};
    output.className=result.passed?"small qa-good":"small qa-warn";
    output.textContent=result.passed?
      result.model+" responded: "+result.sample+" Â· Load "+result.load_seconds+"s Â· Inference "+result.inference_seconds+"s":
      (result.available?"Server connected. ":"")+(phases[result.phase]||"Ollama")+" failed. "+(result.reason||"");
  }catch(error){
    if($("ollama-status")===output&&output.dataset.probe===token){
      output.className="small qa-warn";
      output.textContent=error.message;
    }
  }
}
async function saveAllSettings(){
  await act(async()=>{
    const watchFolders=$("setting-watch").value.split(/\r?\n/).map(line=>line.trim()).filter(Boolean);
    const roles={};
    const folders=watchFolders.map(line=>{
      const parts=line.split("|").map(part=>part.trim());
      if(parts.length===2){roles[parts[1]]=parts[0];return parts[1]}
      return line;
    });
    await post("/api/settings",{changes:{mode:$("setting-mode").value,cpu_threads:Number($("setting-threads").value),
      finish_after_voiceover:$("setting-finish-voice").checked,hardware_encoder:$("setting-encoder").value,processing_schedule:$("setting-schedule").value,
      source_audio_rights_confirmed:$("setting-audio-rights").checked,
      use_source_audio:$("setting-source-audio").checked,
      ollama_url:$("setting-ollama-url").value,ollama_inference_timeout:Number($("setting-inference-timeout").value),
      ollama_model:$("setting-model").value,ollama_context:Number($("setting-context").value),
      whisper_model_path:$("setting-whisper").value,visual_analysis:$("setting-visual").checked,burn_short_captions:$("setting-burn-captions").checked,
      marker_directory:$("setting-markers").value,
      stable_recording_seconds:Number($("setting-stable").value),
      watch_directories:folders,watch_roles:roles,allow_archive_broll:$("setting-broll").checked,
      auto_start_production:$("setting-auto-produce").checked,resume_interrupted_jobs:$("setting-auto-resume").checked,
      auto_prepare_completed_recordings:$("setting-watch-on").checked}});
    const prefs={};for(const key of ["pacing","narration_style","music","subtitles","thumbnails","episode_structure","transitions","episode_duration","humor"])prefs[key]=$("pref-"+key).value;
    prefs.reset_history=$("pref-reset").checked;
    try {
      await post("/api/preferences",prefs);
    } catch(error) {
      throw new Error("Studio settings were saved, but creator preferences were not. " + error.message);
    }
    notice("Settings saved")
  });
}
async function diagnosticsView(c){
  c.innerHTML='<div class="panel" role="status"><h2>Checking local tools...</h2></div>';
  try{
    const d=await api("/api/diagnostics");
    if(state.view!=="diagnostics")return;
    c.innerHTML='<div class="grid two">'+
      '<div class="panel"><h2>Media</h2><p>FFmpeg: <span class="'+(d.ffmpeg?"qa-good":"qa-warn")+'">'+(d.ffmpeg?"Found":"Missing")+'</span></p>'+
      '<p>FFprobe: '+(d.ffprobe?"Found":"Missing")+'</p><p>AMD H.264: '+(d.amf_tested?.passed?"Test passed":d.amf_compiled?"Available, test required":"Unavailable")+'</p>'+
      '<button class="secondary" onclick="testAmf()">Run 1-second hardware test</button></div>'+
      '<div class="panel"><h2>Local AI and transcription</h2><p>Ollama: '+(d.ollama.available?"Connected":d.ollama.reachable?"Server reachable, API check failed":"Endpoint unreachable")+'</p>'+
      '<p class="small muted">'+esc(d.ollama.endpoint||"")+'</p>'+
      '<p class="small muted">'+esc((d.ollama.models||[]).join(", ")||d.ollama.reason||"")+'</p>'+
      '<p>Whisper: '+(d.whisper.available&&d.whisper.local_model_exists?"Ready":"Requires local package and model")+'</p></div>'+
      '<div class="panel"><h2>Computer</h2><p>CPU: '+esc(d.resources.cpu_percent)+'%</p>'+
      '<p>RAM free: '+esc(d.resources.ram.available_gb)+' GB</p>'+
      '<p>Disk free: '+esc(d.resources.disk_free_gb)+' GB</p>'+
      '<p>VRAM used: '+esc(d.resources.vram.used_gb??"Unavailable")+' GB</p></div></div>';
  }catch(err){notice(err.message,true)}
}
async function testAmf(){await act(async()=>{const r=await post("/api/diagnostics/test-amf");notice(r.passed?"AMD hardware encode passed":"AMD hardware encode failed; CPU remains available",!r.passed)})}
async function approve(){await act(async()=>{await post("/api/projects/"+state.projectId+"/approve",{note:"Approved after local review",confirmed_continuity:$("continuity-note")?.value||""});notice("Approved locally. Publishing remains manual.")})}
async function requestRevision(){
  const instruction=$("revision-text")?.value.trim();
  if(!instruction)return;
  const index=$("revision-clip")?.value;
  await runRevision(instruction,index===""||index==null?null:Number(index))
}
async function restoreVersion(){
  const version=$("revision-version")?.value;
  if(version)await runRevision("Restore version "+version);
}
async function runRevision(instruction,segment_index=null){
  await act(async()=>{const result=await post("/api/projects/"+state.projectId+"/revise",{instruction,segment_index});notice(result.action);if(result.job)nav("queue")})
}
$("nav").addEventListener("click",e=>{const button=e.target.closest("button[data-view]");if(button)nav(button.dataset.view)});
$("project-select").addEventListener("change",e=>{if(dirty&&!confirm("Discard changes you have not saved?")){e.target.value=state.projectId||"";return}setDirty(false);state.projectId=e.target.value||null;refresh()});
$("produce-button").addEventListener("click",startProduce);
window.addEventListener("beforeunload",event=>{if(dirty){event.preventDefault();event.returnValue=""}});
$("content").addEventListener("input",event=>{
  if(event.target.matches("input,select,textarea")&&event.target.type!=="file"&&
     ["settings","scripts","music","publishing","voice"].includes(state.view)&&
     !event.target.matches("[data-filter],#mic-select")){
    dirtyControls.add(event.target.id||event.target.name||"editor");
    setDirty(true);
  }
});
setInterval(async()=>{
  if(!state.bootstrap||busyCount)return;
  if(!activeJob()&&!state.bootstrap.jobs.some(job=>["queued","running","waiting_for_resources"].includes(job.state))
      &&!state.bootstrap.settings.auto_prepare_completed_recordings)return;
  try{
    const ids=state.bootstrap.projects.map(project=>project.id).join(",");
    const next=await api("/api/job-list?visible="+encodeURIComponent(ids));
    const finished=next.filter(job=>state.jobStates?.get(job.id)!==job.state&&["complete","failed"].includes(job.state));
    if(state.view==="dashboard"&&!dirty&&(finished.length||state.bootstrap.settings.auto_prepare_completed_recordings)){
      await refresh();
      return;
    }
    for(const job of finished)notice(job.message,job.state==="failed");
    state.bootstrap.jobs=next;
    state.jobStates=new Map(next.map(job=>[job.id,job.state]));
    if(state.project)state.project.jobs=next.filter(job=>job.project_id===state.projectId);
    if(state.view==="queue"&&!dirty)queueView($("content"),state.project);
  }catch(_){}
},2500);
refresh().catch(err=>notice(err.message,true));

function styleDNAView(container, project) {
  const projectId=project?.id||"";
  if(state.styleDNA?.project!==projectId){
    container.innerHTML='<p role="status">Loading local Style DNA…</p>';
    loadStyleDNA(projectId);
    return;
  }
  const {data}=state.styleDNA;
  const fields={note:"Observation",pacing:"Pacing",shot_seconds:"Shot length",narrative:"Narrative",
    audio:"Audio direction",caption:"Caption style",visual:"Visual treatment",technique:"Technique",duck_music:"Music ducking"};
  const choices=(values,selected)=>values.map(([key,label])=>'<option value="'+esc(key)+'" '+(key===selected?'selected':'')+'>'+esc(label)+'</option>').join("");
  const names=data.editors.map(row=>[row.name,row.name]);
  const editorOptions=choices(names,"");
  const filters=state.styleDNA.filters;
  const correction=state.styleCorrection?.project===projectId?state.styleCorrection:null;
  const formValue=correction?.entry||{};
  container.innerHTML='<section class="panel"><h2>Editorial knowledge</h2>'+
    '<div class="button-row"><label>Search knowledge <input id="style-query" type="search" value="'+esc(filters.q||"")+'"></label>'+
    '<label>Editor filter <select id="style-filter-editor"><option value="">All editors</option>'+choices(names,filters.editor)+'</select></label>'+
    '<label>Review status <select id="style-filter-status">'+choices([["","All"],["suggested","Suggested"],["approved","Approved"],["rejected","Rejected"],["disabled","Disabled"]],filters.status)+'</select></label>'+
    '<button class="secondary" onclick="filterStyleDNA()">Search</button>'+
    '<a class="small-button" download href="/api/editorial-knowledge/export?project='+encodeURIComponent(projectId)+'">Export feedback JSON</a></div>'+
    '<ul>'+data.entries.slice(0,100).map(row=>'<li class="field"><strong>'+esc(fields[row.field]||row.field)+
      ' · '+esc(row.value)+'</strong> · '+esc(row.status)+' · '+esc(row.editor||"Creator")+
      '<p class="muted">'+esc(row.content_types.join(", "))+(row.context?' · '+esc(row.context):'')+
      ' · '+esc(row.source.kind)+' · '+esc(row.confidence)+'</p>'+(row.note?'<p>'+esc(row.note)+'</p>':"")+
      '<div class="button-row">'+["approved","rejected","disabled","correct",...(row.history?.length?["undo"]:[])].map(action=>
        '<button class="secondary" data-knowledge-id="'+esc(row.id)+'" data-knowledge-action="'+action+
        '" onclick="reviewStyleEntry(this)">'+({approved:"Approve",rejected:"Reject",disabled:"Disable",correct:"Correct",undo:"Undo review change"})[action]+'</button>').join("")+'</div></li>').join("")+
    '</ul>'+(!data.entries.length?'<p>No matching knowledge entries.</p>':"")+'</section>'+
    '<section class="panel"><h2>'+ (formValue.id?'Correct knowledge':correction?.change?'Learn from a correction':'Add knowledge')+'</h2>'+
    '<div class="grid two"><label>Category <select id="style-field">'+choices(Object.entries(fields),formValue.field)+'</select></label>'+
    '<label>Value <input id="style-value" maxlength="320" value="'+esc(formValue.value??"")+'" placeholder="Technique ID, shot seconds, or preference text"></label>'+
    '<label>Direction <select id="style-direction">'+choices([["prefer","Prefer"],["avoid","Avoid"]],formValue.direction)+'</select></label>'+
    '<label>Editor <select id="style-entry-editor"><option value="">Creator</option>'+choices(names,formValue.editor)+'</select></label>'+
    '<label>Context words <input id="style-context" maxlength="100" value="'+esc(formValue.context||"")+'"></label>'+
    '<label>Why this applies <input id="style-note" maxlength="320" value="'+esc(formValue.note||"")+'"></label></div>'+
    '<fieldset><legend>Applicable content</legend>'+["gameplay","tutorial","development","highlights","recap","short"].map(kind=>
      '<label><input type="checkbox" name="style-content" value="'+kind+'" '+(formValue.content_types?.includes(kind)?'checked':'')+'>'+kind+'</label>').join("")+'</fieldset>'+
    '<button class="primary" onclick="saveStyleEntry()">Save for review</button></section>'+
    '<section class="panel"><h2>Human editor profiles</h2>'+
    '<div class="button-row"><label>Editor name <input id="style-new-editor" maxlength="100"></label>'+
    '<button class="secondary" onclick="addStyleEditor()">Add editor</button></div>'+
    data.editors.map(row=>'<details><summary>'+esc(row.name)+' · '+row.references.length+' references</summary>'+
      row.references.map((reference,index)=>'<details><summary>'+esc(reference.source.label||reference.source.kind)+
        ' · '+esc(reference.observations.evidence)+'</summary><pre class="style-observation">'+esc(JSON.stringify(reference.observations,null,2))+'</pre>'+
        (reference.observations.median_shot_seconds>=2 && reference.observations.median_shot_seconds<=75?
          '<button class="secondary" data-reference="'+index+'" data-editor="'+esc(row.name)+
          '" onclick="useStyleReference(this)">Suggest this measured shot length</button>':'')+'</details>').join("")+'</details>').join("")+
    (project?'<fieldset><legend>Editor profiles for this production</legend>'+names.map(([name])=>
      '<label><input type="checkbox" name="style-project-editor" value="'+esc(name)+'" '+
      (project.knowledge_editors?.includes(name)?'checked':'')+'>'+esc(name)+'</label>').join("")+
      '</fieldset><button class="secondary" onclick="saveStyleEditors()">Save editor selection</button>'+
      '<details><summary>Import a reference</summary><label>Editor profile <select id="style-reference-editor">'+editorOptions+'</select></label>'+
      '<label>Finished video <select id="style-reference-asset">'+choices(project.assets.filter(a=>a.kind==="video").map(a=>[a.id,a.name]),"")+'</select></label>'+
      '<button class="secondary" onclick="styleReferenceImport(&quot;video&quot;)">Analyze finished video</button>'+
      '<label>Studio draft JSON or cuts-only CMX EDL <input type="file" id="style-reference-file" accept=".json,.edl"></label>'+
      '<label>EDL frame rate <input id="style-reference-fps" type="number" value="30"></label>'+
      '<label>EDL reel map (JSON reel → imported asset ID) <textarea id="style-reference-reels">{}</textarea></label>'+
      '<details><summary>Imported asset IDs</summary><ul>'+project.assets.filter(a=>a.kind==="video").map(a=>'<li>'+esc(a.name)+' · '+esc(a.id)+'</li>').join("")+'</ul></details>'+
      '<button class="secondary" onclick="styleReferenceImport()">Import timeline</button></details>':"")+'</section>'+
    '<section class="panel"><h2>Production influence</h2><ul>'+data.applied.map(row=>'<li>'+esc(row.field)+' · '+esc(row.value)+
      ' · '+esc(row.direction)+' · '+esc(row.editor||"Creator")+'</li>').join("")+'</ul>'+
    '<h3>Recent corrections and experiment decisions</h3><ol>'+
    data.changes.map((row,index)=>'<li><strong>'+esc(row.action)+'</strong> · '+esc(row.at)+' '+
      '<button class="secondary" data-index="'+index+'" onclick="learnFromChange(this)">Learn from this change</button>'+
      '<details><summary>Source and edit details</summary><pre class="style-observation">'+esc(JSON.stringify(row,null,2))+'</pre></details></li>').join("")+
    '</ol></section>';
}
async function loadStyleDNA(project=state.projectId||"", filters={}) {
  if(state.styleDNARequest===project)return;
  state.styleDNARequest=project;
  try{
    const query=new URLSearchParams({project,...filters});
    const data=await api("/api/editorial-knowledge?"+query);
    if((state.projectId||"")===project){
      state.styleDNA={project,data,filters};
      if(state.view==="style")render();
    }
  }catch(error){
    notice(error.message,true);
    if(state.view==="style")$("content").innerHTML='<button onclick="loadStyleDNA()">Retry loading Style DNA</button>';
  }finally{
    state.styleDNARequest=null;
  }
}
function filterStyleDNA(){
  return loadStyleDNA(state.projectId||"",{q:$("style-query").value,editor:$("style-filter-editor").value,
    status:$("style-filter-status").value});
}
async function changeStyleDNA(change){
  await act(async()=>{
    await post("/api/editorial-knowledge",{...change,revision:state.styleDNA.data.revision,project:state.projectId});
    state.styleCorrection=null;
    await loadStyleDNA(state.projectId||"",state.styleDNA.filters);
    notice("Style DNA saved");
  },{preserve:true});
}
function addStyleEditor(){return changeStyleDNA({action:"editor",name:$("style-new-editor").value});}
function reviewStyleEntry(button){
  const {knowledgeId:id,knowledgeAction:action}=button.dataset;
  if(action==="undo")return changeStyleDNA({id,action:"undo"});
  if(action!=="correct")return changeStyleDNA({id,action:"status",status:action});
  state.styleCorrection={project:state.projectId||"",entry:state.styleDNA.data.entries.find(row=>row.id===id)};
  render();$("style-field").focus();
}
function learnFromChange(button){
  const row=state.styleDNA.data.changes[Number(button.dataset.index)];
  state.styleCorrection={project:state.projectId||"",change:row.id,entry:{field:"note",value:row.action}};
  render();$("style-field").focus();
}
function useStyleReference(button){
  const editor=button.dataset.editor;
  const reference=Number(button.dataset.reference);
  const source=state.styleDNA.data.editors.find(row=>row.name===editor).references[reference];
  state.styleCorrection={project:state.projectId||"",reference,referenceEditor:editor,
    entry:{field:"shot_seconds",value:source.observations.median_shot_seconds,editor}};
  render();$("style-field").focus();
}
function saveStyleEntry(){
  const draft=state.styleCorrection||{};
  const field=$("style-field").value;
  const raw=$("style-value").value;
  const value=field==="shot_seconds"?Number(raw):field==="duck_music"?(raw.trim().toLowerCase()==="true"?true:raw.trim().toLowerCase()==="false"?false:raw):raw;
  return changeStyleDNA({action:draft.entry?.id?"correct":"add",id:draft.entry?.id,field,value,
    direction:$("style-direction").value,editor:$("style-entry-editor").value,context:$("style-context").value,
    note:$("style-note").value,change:draft.change,reference:draft.reference,reference_editor:draft.referenceEditor,
    content_types:[...document.querySelectorAll('input[name="style-content"]:checked')].map(input=>input.value)});
}
async function saveStyleEditors(){
  await act(async()=>{
    await api("/api/projects/"+state.projectId+"/knowledge-editors",{method:"PUT",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({editors:
        [...document.querySelectorAll('input[name="style-project-editor"]:checked')].map(input=>input.value)})});
    notice("Editor selection saved");
  });
}
async function styleReferenceImport(format){
  await act(async()=>{
    const editor=$("style-reference-editor").value;
    let input={editor,format,asset:$("style-reference-asset").value};
    if(format!=="video"){
      const file=$("style-reference-file").files[0];
      if(!file || file.size>2500000)throw new Error("Choose a timeline file under 2.5 MB");
      const content=await file.text();
      input=file.name.toLowerCase().endsWith(".edl")?
        {editor,format:"edl",edl:content,reels:JSON.parse($("style-reference-reels").value),fps:Number($("style-reference-fps").value)}:
        {editor,format:"studio",timeline:JSON.parse(content)};
    }
    const result=await post("/api/projects/"+state.projectId+"/style-reference",input);
    if(result.job){state.styleDNA=null;nav("queue");notice("Reference analysis queued");}
    else {await loadStyleDNA();notice("Reference saved for review");}
  },{preserve:true});
}
