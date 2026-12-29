function uploadWithProgress(url, files){
  if(!files?.length)return Promise.resolve({cancelled:true});
  return new Promise((resolve,reject)=>{
    const form=new FormData(), request=new XMLHttpRequest();
    for(const file of files)form.append("files",file);
    request.open("POST",url);
    request.upload.onprogress=event=>{
      if(event.lengthComputable&&event.total>0)$("busy").textContent="Transferring files · "+Math.min(100,Math.max(0,Math.round(100*event.loaded/event.total)))+"%";
    };
    request.onerror=()=>reject(new Error("The file transfer failed. Check that Studio is open, then try the transfer again."));
    request.onabort=()=>reject(new Error("Transfer cancelled. You can retry the import."));
    request.onload=()=>{
      $("busy").textContent="Working…";
      let result;
      try{result=JSON.parse(request.responseText)}catch(_){return reject(new Error(request.status>=400?"Upload failed (HTTP "+request.status+")":"Unexpected upload response"))}
      if(!result||typeof result!=="object"||Array.isArray(result)){
        reject(new Error("Studio returned an invalid upload response. Check the queue before retrying."));
        return;
      }
      if(request.status>=200&&request.status<300)resolve(result);
      else reject(new Error(typeof result.detail==="string"?result.detail:(result.detail?.[0]?.msg||"File upload failed")));
    };
    request.send(form);
  });
}

document.addEventListener("click",event=>{
  const remove=event.target.closest("[data-remove-job]");
  if(remove)act(async()=>{
    await api("/api/jobs/"+encodeURIComponent(remove.dataset.removeJob),{method:"DELETE"});
    notice("Job removed from the queue");
  });
});

async function manageLibraryView(container){
  container.innerHTML='<section class="panel"><h2>Find gameplay clips</h2><div class="button-row"><input id="clip-query" type="search" enterkeyhint="search" aria-label="Search gameplay clips"><button class="secondary" onclick="findClips()">Search</button></div><div id="clip-results" role="status"></div></section>'+
    '<section class="panel"><h2>Projects</h2><div id="managed-projects" role="status">Loading projects…</div></section>'+
    '<dialog id="project-dialog" aria-labelledby="manage-title"><form id="project-management" class="stack"></form></dialog>';
  try{
    const projects=await api("/api/project-library");
    if(state.view!=="library")return;
    $("managed-projects").innerHTML=projects.map(p=>{
      const flags=[p.archived?"Archived":"",p.is_test?"Test":""].filter(Boolean).join(" · ");
      const actions=[["rename","Rename"],["duplicate","Duplicate settings"],
        p.archived?["restore","Restore"]:["archive","Archive"],["preview-clean","Clean cache"],
        ["preview-delete","Delete project"]];
      return '<article class="list-item"><h3>'+esc(p.title)+'</h3><p class="meta">'+
        esc(flags||p.status.replaceAll("_"," "))+'</p><div class="button-row">'+
        (!p.archived&&!p.is_test?'<button class="secondary" onclick="openProject(\''+p.id+'\')">Open</button>':"")+
        actions.map(([action,label])=>'<button class="'+(action==="preview-delete"?"danger":"secondary")+
          '" data-manage="'+action+'" data-project="'+esc(p.id)+'">'+label+'</button>').join("")+
        '</div></article>';
    }).join("")||'<p>No projects yet.</p>';
    $("managed-projects").onclick=event=>{
      const button=event.target.closest("[data-manage]");
      if(button)manageProject(projects.find(p=>p.id===button.dataset.project),button.dataset.manage);
    };
  }catch(err){
    if(state.view==="library"&&$("managed-projects"))$("managed-projects").textContent="Projects could not be loaded. "+err.message;
    notice(err.message,true);
  }
}

async function manageProject(project,action){
  const url="/api/projects/"+project.id+"/manage";
  if(action==="restore"||action==="archive"){
    await act(async()=>{await post(url,{action});notice(action==="archive"?"Project archived":"Project restored")});
    return;
  }
  const dialog=$("project-dialog"), form=$("project-management");
  let inventory;
  try{if(action.startsWith("preview-"))inventory=await post(url,{action})}
  catch(error){notice(error.message,true);return}
  if(!dialog.isConnected)return;
  const deleting=action==="preview-delete";
  if(inventory){
    const protectedFiles=inventory.protected||[];
    form.innerHTML='<h2 id="manage-title">'+(deleting?"Permanently remove project data":"Clean generated cache")+'</h2>'+
      '<p>'+esc(project.title)+' · '+inventory.count+' generated file(s) · '+(inventory.bytes/1048576).toFixed(1)+' MiB</p>'+
      '<p>Original recording references are kept. Imported media and voiceovers stored inside this project prevent permanent deletion.</p>'+
      (protectedFiles.length?'<p class="qa-warn">'+esc(protectedFiles.length)+' protected file(s) in project storage.</p>':"")+
      '<details><summary>Show files targeted for removal</summary><ul>'+inventory.files.map(file=>'<li>'+esc(file)+'</li>').join("")+'</ul>'+
      (inventory.count>inventory.files.length?'<p>Showing first '+inventory.files.length+' files.</p>':"")+'</details>'+
      '<div class="button-row"><button type="button" class="secondary" data-close autofocus>Cancel</button>'+
      '<button class="danger" '+(deleting&&protectedFiles.length?"disabled":"")+'>'+
      (deleting?"Delete project data":"Remove generated cache")+'</button></div>';
  }else{
    form.innerHTML='<h2 id="manage-title">'+(action==="rename"?"Rename project":"Duplicate settings")+'</h2>'+
      '<label for="manage-name">Project name</label><input id="manage-name" required maxlength="150" value="'+esc(project.title+(action==="duplicate"?" copy":""))+'">'+
      '<div class="button-row"><button type="button" class="secondary" data-close>Cancel</button><button class="primary">Save project</button></div>';
  }
  form.querySelector("[data-close]").onclick=()=>dialog.close();
  form.onsubmit=async event=>{
    event.preventDefault();
    const payload=inventory?{action:deleting?"delete":"clean",confirm:inventory.confirmation}:
                            {action,title:$("manage-name").value.trim()};
    if(!inventory&&!payload.title){
      notice("Enter a project name",true);
      $("manage-name").focus();
      return;
    }
    dialog.close();
    await act(async()=>{await post(url,payload);notice(({delete:"Project removed",clean:"Generated cache cleaned",
      rename:"Project renamed",duplicate:"Project settings duplicated"})[payload.action])});
  };
  dialog.showModal();
}

const musicState={query:"",filter:"all"};
async function musicView(container){
  container.innerHTML='<section class="panel"><h2>Import music tracks</h2>'+
    '<div class="button-row"><button class="secondary" onclick="pickMusic(\'files\')">Choose files</button>'+
    '<button class="secondary" onclick="pickMusic(\'folder\')">Choose folder</button></div>'+
    '<div id="music-drop" class="dropzone">Drop audio files here to copy them into Studio</div>'+
    '<form id="music-paths" class="field"><label for="music-local">Reference file or folder paths, one per line</label><textarea id="music-local" spellcheck="false" autocapitalize="off" autocomplete="off" data-filter></textarea><button class="secondary">Queue import</button></form></section>'+
    '<section class="panel"><h2>Tracks</h2><div class="button-row"><label>Search <input id="track-search" data-filter></label>'+
    '<label>Filter <select id="track-filter" data-filter><option value="all">All tracks</option><option value="approved">Approved</option><option value="favorite">Favorites</option><option value="excluded">Excluded</option><option value="unreviewed">Needs review</option></select></label></div>'+
    '<p id="track-summary" class="muted small" role="status"></p><div id="track-list">Loading tracks…</div></section>';
  const drop=$("music-drop");
  drop.ondragover=event=>{event.preventDefault();drop.classList.add("drag")};
  drop.ondragleave=()=>drop.classList.remove("drag");
  drop.ondrop=event=>{event.preventDefault();drop.classList.remove("drag");
    const files=event.dataTransfer?.files;
    if(!files?.length){notice("Drop at least one music file",true);return}
    act(async()=>queued(await uploadWithProgress("/api/music/uploads",files)))};
  $("music-paths").onsubmit=event=>{
    event.preventDefault();
    const paths=[...new Set($("music-local").value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean))];
    if(!paths.length){notice("Enter a file or folder path",true);return}
    act(async()=>queued(await post("/api/music/import",{paths})));
  };
  try{
    const tracks=await api("/api/music");
    if(state.view!=="music")return;
    $("track-search").value=musicState.query;
    $("track-filter").value=musicState.filter;
    function present(){
      if(dirty)return;
      musicState.query=$("track-search").value;
      musicState.filter=$("track-filter").value;
      const query=musicState.query.trim().toLowerCase();
      const filter=musicState.filter;
      const matching=tracks.filter(track=>{
        const metadata=[track.title,track.artist,track.mood,track.suggested_mood,track.license,track.attribution].join(" ").toLowerCase();
        const match=query.split(/\s+/).every(word=>metadata.includes(word));
        return match&&(filter==="all"||(filter==="unreviewed"?!track.approved:filter==="approved"?track.approved&&!track.excluded:track[filter]));
      });
      $("track-summary").textContent=matching.length+" of "+tracks.length+" tracks";
      $("track-list").innerHTML=matching.map(track=>musicCard(track)).join("")||(tracks.length?'<p>No matching tracks.</p>':'<p>No tracks imported yet.</p>');
      $("track-list").querySelectorAll("form").forEach(form=>form.onsubmit=event=>{
        event.preventDefault();
        const values=new FormData(form);
        const changes=Object.fromEntries(values);
        for(const key of ["approved","favorite","excluded"])changes[key]=values.has(key);
        for(const field of ["license","attribution"])changes[field]=String(changes[field]||"").trim();
        changes.platforms=values.getAll("platforms");
        act(async()=>{await api("/api/music/"+form.dataset.track,{method:"PATCH",
          headers:{"Content-Type":"application/json"},body:JSON.stringify(changes)});notice("Track details saved")});
      });
    }
    $("track-search").oninput=present;
    $("track-filter").onchange=present;
    present();
  }catch(error){notice(error.message,true)}
}
function pickMusic(picker){act(async()=>{
  const result=await post("/api/music/import",{picker});
  if(result.cancelled){notice("No music selected");return}
  queued(result);
})}
function musicCard(track){
  const options=["title","artist","mood","license","attribution"].map(key=>
    '<label class="field">'+esc(({license:"Track license",attribution:"Required attribution"})[key]||key[0].toUpperCase()+key.slice(1))+
    '<input name="'+key+'" value="'+esc(track[key]||"")+'"></label>').join("");
  const checks=["approved","favorite","excluded"].map(key=>'<label class="check-row"><input type="checkbox" name="'+key+
    '" '+(track[key]?"checked":"")+'>'+({approved:"Approve for automatic production",favorite:"Favorite",excluded:"Exclude from selection"})[key]+'</label>').join("");
  const platforms=["youtube","tiktok","twitch","instagram"].map(key=>'<label class="check-row"><input type="checkbox" name="platforms" value="'+key+'" '+
    (track.platforms?.includes(key)?"checked":"")+'>'+key+'</label>').join("");
  return '<details class="list-item"><summary>'+esc(track.title)+' · '+esc(track.artist||"Unknown artist")+
    ' · '+sec(track.duration)+(track.excluded?" · Excluded":track.approved?" · Approved":" · Needs review")+'</summary>'+
    '<audio controls preload="none" aria-label="Preview '+esc(track.title)+'" src="/api/music/'+esc(track.id)+'/audio"></audio>'+
    '<p class="meta">'+esc(track.path)+'</p><p>Suggested mood: '+esc(track.suggested_mood||"Unavailable")+
    ' · Energy: '+esc(track.energy||"Unknown")+' · Tempo: '+esc(track.tempo_bpm?track.tempo_bpm+" BPM":"No reliable estimate")+
    ' · Used in '+(track.usage||[]).length+' project(s)</p>'+
    ((track.usage||[]).length?'<ul>'+track.usage.map(use=>'<li>'+esc(use.title)+' · '+esc(use.at.slice(0,10))+'</li>').join("")+'</ul>':"")+
    '<form data-track="'+esc(track.id)+'" class="stack"><div class="grid two">'+options+'</div>'+
    '<div class="button-row">'+platforms+'</div><div class="button-row">'+checks+'</div>'+
    '<button class="secondary">Save track</button></form></details>';
}

const scriptState={id:null};
const scriptFormats=["YouTube long-form","Shorts","TikTok","Voiceover","Game development update","Channel announcement","Custom"];
async function scriptView(container){
  container.innerHTML='<section class="panel" id="script-loading" role="status">Loading Script Studio…</section>';
  try{
    const all=await api("/api/scripts");
    if(state.view!=="scripts")return;
    const draft=all.find(item=>item.id===scriptState.id);
    const brief=draft?.brief||{};
    const labels={topic:"Topic",direction:"Creative direction",tone:"Tone",audience:"Intended audience",
      platform:"Platform",duration:"Estimated duration",instructions:"Additional instructions",reference:"Reference material"};
    const fields=Object.entries(labels).map(([key,label])=>
      '<label class="field">'+label+(["direction","instructions","reference"].includes(key)?
      '<textarea name="'+key+'">'+esc(brief[key]||"")+'</textarea>':
      '<input name="'+key+'" '+(key==="duration"?'placeholder="For example, 60 seconds" ':"")+'value="'+esc(brief[key]||"")+'">')+'</label>').join("");
    container.innerHTML='<section class="panel"><h2>Saved scripts</h2><div class="button-row"><select id="script-select" data-filter aria-label="Saved scripts"><option value="">New script</option>'+
      all.map(item=>'<option value="'+esc(item.id)+'" '+(draft?.id===item.id?"selected":"")+'>'+esc(item.title)+'</option>').join("")+
      '</select><button class="secondary" id="script-new">New script</button></div></section>'+
      '<section class="panel"><h2>Script brief</h2><form id="script-brief"><label class="field">Format<select name="format">'+
      scriptFormats.map(format=>'<option '+(brief.format===format?"selected":"")+'>'+format+'</option>').join("")+
      '</select></label><div class="grid two">'+fields+'</div><button class="primary" type="button" id="generate-script">Generate script</button></form></section>'+
      (draft?scriptEditor(draft):'<section class="panel"><h2>Start from a draft</h2><button class="secondary" id="blank-script">Create a blank script</button></section>');
    const switchScript=id=>{
      if(dirty&&!confirm("Discard changes you have not saved?")){$("script-select").value=scriptState.id||"";return}
      scriptState.id=id||null;setDirty(false);scriptView(container);
    };
    $("script-select").onchange=event=>switchScript(event.target.value);
    $("script-new").onclick=()=>switchScript("");
    function readBrief(){
      const brief=Object.fromEntries(new FormData($("script-brief")));
      brief.topic=String(brief.topic||"").trim();
      return brief;
    }
    function readDraft(){return {...draft,brief:readBrief(),title:$("script-title").value,
      sections:[...document.querySelectorAll("[data-script-section]")].map(section=>({
        heading:section.querySelector("input").value,text:section.querySelector("textarea").value}))}}
    async function generate(action,index){
      await act(async()=>{
        if(!String(readBrief().topic||"").trim())throw new Error("Enter a script topic before generating");
        let saved=draft;
        if(draft&&(action!=="generate"||dirty)){
          saved=await post("/api/scripts",readDraft());
          draft.revision=saved.revision;
        }
        queued(await post("/api/scripts/generate",{action,index,id:saved?.id,brief:readBrief(),
          instruction:$("script-revision")?.value||""}));
      });
    }
    $("generate-script").onclick=()=>generate("generate");
    if(!draft){
      $("blank-script").onclick=()=>act(async()=>{
        const entry=await post("/api/scripts",{title:String(readBrief().topic||"").trim()||"Untitled script",brief:readBrief(),sections:[{heading:"Opening",text:""}]});
        scriptState.id=entry.id;notice("Blank script created");
      });
      return;
    }
    function count(){
      const words=[...document.querySelectorAll("[data-script-section] textarea")]
        .flatMap(field=>field.value.trim().split(/\s+/).filter(Boolean)).length;
      $("script-count").textContent=words+" words · about "+sec(words*60/140)+" spoken at 140 words/min";
    }
    $("script-editor").oninput=event=>{
      if(event.target.matches("[data-script-section] textarea"))count();
    };
    count();
    $("save-script-draft").onclick=()=>act(async()=>{await post("/api/scripts",readDraft());notice("Script saved")});
    $("script-hooks").onclick=()=>generate("hooks");
    $("script-revise").onclick=()=>generate("revise");
    $("script-editor").querySelectorAll("[data-regenerate]").forEach(button=>
      button.onclick=()=>generate("section",Number(button.dataset.regenerate)));
    $("attach-script").onclick=()=>act(async()=>{
      const project_id=$("script-project").value;
      if(!project_id)throw new Error("Choose an episode");
      const saved=await post("/api/scripts",readDraft());
      draft.revision=saved.revision;
      await post("/api/scripts/"+draft.id+"/attach",{project_id});
      notice("Script attached to the episode");
    });
  }catch(error){notice(error.message,true)}
}
function scriptEditor(draft){
  return '<section class="panel" id="script-editor"><h2>Script editor</h2><label class="field">Title<input id="script-title" maxlength="150" value="'+esc(draft.title)+'"></label>'+
    '<p id="script-count" class="muted" role="status"></p>'+
    draft.sections.map((section,index)=>'<div class="stack list-item" data-script-section><label class="field">Section name<input maxlength="160" value="'+
      esc(section.heading)+'"></label><label class="field">Script<textarea>'+esc(section.text)+'</textarea></label>'+
      '<button class="secondary" data-regenerate="'+index+'" aria-label="Regenerate section '+(index+1)+'">Regenerate section</button></div>').join("")+
    (draft.hooks?.length?'<h3>Alternative hooks</h3><ol>'+draft.hooks.map(hook=>'<li>'+esc(hook)+'</li>').join("")+'</ol>':"")+
    '<label class="field">Revision request<textarea id="script-revision" data-filter placeholder="Make the opening more direct"></textarea></label>'+
    '<div class="button-row"><button class="primary" id="save-script-draft">Save script</button><button class="secondary" id="script-hooks">Generate alternative hooks</button>'+
    '<button class="secondary" id="script-revise">Apply revision</button><a href="/api/scripts/'+esc(draft.id)+'/export/txt">Export saved TXT</a>'+
    '<a href="/api/scripts/'+esc(draft.id)+'/export/md">Export saved Markdown</a></div>'+
    '<div class="button-row"><label>Episode <select id="script-project" data-filter><option value="">Choose an episode</option>'+
    state.bootstrap.projects.map(item=>'<option value="'+esc(item.id)+'">'+esc(item.title)+'</option>').join("")+
    '</select></label><button class="secondary" id="attach-script" '+(state.bootstrap.projects.length?"":"disabled")+'>Attach to episode</button></div></section>';
}
