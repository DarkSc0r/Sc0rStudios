/* The editor autosaves its own revisions and leaves the production plan intact. */
function editWorkspace(container, project, connectedMoment=null) {
  if (!project) { container.innerHTML = emptyProject(); return; }
  if (container.querySelector(".editor")?.dataset.project === project.id) return;
  const url = "/api/projects/" + encodeURIComponent(project.id);
  const assets = project.assets.filter(asset => ["video","audio"].includes(asset.kind));
  const asset = id => assets.find(item => item.id === id);
  const name = item => item?.name || item?.path?.split(/[\\/]/).pop() || "Missing media";
  let draft, kind = "episode", selection, trackId, clipId, cursor = 0, windowInfo, sourceOffset = 0;
  let current = true, working = false, context, analyser, peakSamples, rebuild;
  const candidates=project.draft_candidates || [];
  container.innerHTML = `
    <section class="editor" aria-label="Editing workspace">
      <div class="ed-bar">
        <label>Draft <select data-ed="kind"><option value="episode">Episode</option><option value="short">Short 1</option><option value="short-2">Short 2</option><option value="short-3">Short 3</option></select></label>
        <div data-ed="setup"></div>
        <button data-action="undo" title="Ctrl+Z">Undo</button><button data-action="redo" title="Ctrl+Shift+Z">Redo</button>
        <button data-action="preview">Build program preview</button><button class="ed-primary" data-action="export">Render edited draft</button>
        <label><input data-ed="auto" type="checkbox"> Rebuild preview after edits</label>
        <label><input data-ed="stems" type="checkbox"> Follow picture with OBS stems</label>
        <label><input data-ed="narration" type="checkbox" checked> Include matching recorded voiceover</label>
        <label><input data-ed="music" type="checkbox"> Mix approved YouTube music</label>
        <label><input data-ed="crop" type="checkbox"> Fill vertical frame</label>
      </div>
      <div class="ed-status"><span role="status" data-ed="status">Loading draft…</span> <span data-ed="audio-qa"></span> <span data-ed="download"></span></div>
      <div class="ed-layout">
        <section class="ed-panel ed-media"><h2>Project media</h2><div data-ed="assets"></div>
        <div class="ed-controls"><label>Analysis leads <select data-ed="lead"><option value="">Select footage</option></select></label>
          <button data-action="load-lead">Review range</button><span data-ed="lead-note"></span></div></section>
        <div class="ed-monitors">
          <section class="ed-panel"><h2>Source <span data-ed="source-label"></span></h2>
            <video data-ed="source" controls preload="metadata" aria-label="Source proxy"></video>
            <div class="ed-controls"><label>Source second <input data-ed="source-time" type="number" step="any" value="0" min="0"></label><label>Source audio <select data-ed="source-stream"></select></label><button data-action="source">Load proxy</button><label>Length (sec) <input data-ed="insert-length" type="number" step="any" value="8" min="1" max="180"></label>
              <button data-action="insert">Insert at playhead</button><button data-action="append">Append to track</button></div>
            <details class="ed-controls"><summary>Confirm a visible event</summary>
              <select aria-label="Event type" data-ed="event-kind"><option value="progression">Progression</option>
              <option value="construction">Construction</option><option value="quest">Quest</option>
              <option value="automation">Automation</option><option value="discovery">Discovery</option></select>
              <input aria-label="Verified footage observation" placeholder="What did you see?" data-ed="observed" maxlength="140">
              <button data-action="confirm-footage">Save confirmation</button></details>
            <svg data-ed="waveform" viewBox="0 0 240 24" preserveAspectRatio="none" role="img" aria-label="Source waveform" hidden></svg>
          </section>
          <section class="ed-panel"><h2>Program <span data-ed="program-label"></span></h2>
            <video data-ed="program" preload="metadata" aria-label="Edited program preview"></video>
            <div class="ed-controls"><button data-action="previous" aria-label="Previous frame">−1 frame</button><button data-action="play">Play / pause</button><button data-action="next" aria-label="Next frame">+1 frame</button><output data-ed="time"></output></div>
            <div class="ed-meter"><label>Peak <meter data-ed="meter" min="-60" max="0" value="-60"></meter></label><output data-ed="peak">Ready with program preview</output></div>
          </section>
        </div>
        <section class="ed-panel ed-inspector"><h2>Inspector</h2><div data-ed="inspector"></div></section>
      </div>
      <section class="ed-panel ed-timeline" aria-label="Multitrack timeline">
        <div class="ed-bar"><h2>Timeline</h2><button data-action="picture">Add picture track</button><button data-action="audio">Add audio track</button>
        <label>Zoom <input data-ed="zoom" type="range" min="3" max="90" value="22"></label>
        <label><input data-ed="snap" type="checkbox" checked> Snap</label></div>
        <div data-ed="tracks" class="ed-scroll"></div>
        <p class="ed-shortcuts">Space play/pause · ←/→ step frame · S split · Ctrl+Z undo · Ctrl+Shift+Z redo</p>
      </section>
    </section>`;
  const root = container.querySelector(".editor");
  root.dataset.project = project.id;
  const get = key => root.querySelector('[data-ed="' + key + '"]');
  const button = key => root.querySelector('[data-action="' + key + '"]');
  const source = get("source"), program = get("program");
  get("lead").innerHTML += candidates.map(item => '<option value="'+esc(item.id)+'">'+
    esc((item.review?"Review · ":"")+item.label+" · "+sec(item.start))+'</option>').join("");
  const fps = () => draft?.cut.fps || 30;
  const tracks = () => draft?.cut.tracks || [];
  const selectedTrack = () => tracks().find(track => track.id === trackId);
  const selectedClip = () => selectedTrack()?.clips.find(clip => clip.id === clipId);
  const end = clip => clip.at + Math.ceil((clip.out-clip.in)/(clip.rate || 1));
  const total = () => Math.max(0,...tracks().flatMap(track => track.clips.map(end)));
  const position = frame => {
    const whole = Math.floor(frame / fps());
    return [Math.floor(whole/3600),Math.floor(whole/60)%60,whole%60,frame%fps()].map(value => String(value).padStart(2,"0")).join(":");
  };
  const status = (message,error=false) => {
    get("status").textContent = message;
    get("status").classList.toggle("qa-warn",error);
  };
  const audioRoles={mixed:"Mixed audio",microphone:"Microphone",game_audio:"Gameplay",
    desktop:"Desktop",music:"Music",narration:"Narration",effects:"Sound effects"};
  const streamOptions=(item,selected)=>Array.from({length:item?.media?.audio_streams||0},(_,ordinal)=>{
    const title=item.media.audio_tracks?.find(row=>row.ordinal===ordinal)?.title || "";
    return '<option value="'+ordinal+'" '+(ordinal===selected?'selected':'')+'>Stream '+(ordinal+1)+
      (title?' · '+esc(title):'')+'</option>';
  }).join("")||'<option value="0">No audio</option>';
  const field = (key,label,value,min=0,max=undefined) => `<label>${label}<input data-ed="${key}" type="number" step="any" min="${min}" ${max===undefined?"":'max="'+max+'"'} value="${value}"></label>`;
  const slug = prefix => prefix + Array.from(crypto.getRandomValues(new Uint8Array(8)), byte => byte.toString(16).padStart(2,"0")).join("");
  const draftPath = () => url + "/timeline-drafts/" + kind;
  function changedPreview() {
    program.pause();
    program.removeAttribute("src");
    program.load();
    get("program-label").textContent = "Preview required";
    get("download").textContent = "";
    get("audio-qa").textContent = "";
  }
  function draw() {
    button("undo").disabled = !draft?.can_undo;
    button("redo").disabled = !draft?.can_redo;
    for (const item of ["preview","export","picture","audio","insert","append"]) button(item).disabled = !draft || (["preview","export"].includes(item) && !(draft.review?.render_ready ?? total()));
    button("source").disabled = !selection;
    get("source-stream").innerHTML=streamOptions(asset(selection),Number(get("source-stream").value||0));
    get("setup").innerHTML = draft ? '<span class="ed-revision">Saved revision '+esc(draft.revision.slice(0,8))+'</span>'+
      (kind==="episode" && project.plan?.segments?.length?' <button data-action="apply-plan">Apply latest plan</button>':"")+
      ' <button data-action="export-timeline">Export timeline JSON</button> '+
      (draft.experiment?'<button data-action="experiment-preview">Preview experiment</button> '+
        '<button data-action="experiment-accept">Accept experiment</button> <button data-action="experiment-reject">Reject experiment</button>':
        '<label>Experiment <select data-ed="treatment"><option value="restrained">Restrained picture</option>'+
        '<option value="readable-captions">Top ivory captions</option></select></label> '+
        '<button data-action="experiment-create">Create alternative</button>') :
      (kind!=="episode" ? '<select data-ed="candidate" aria-label="Shorts candidate"><option value="">Blank Short</option>'+
        candidates.map(item=>'<option value="'+esc(item.id)+'">'+esc((item.short_rank?"#"+item.short_rank+" ":"")+item.label)+'</option>').join("")+
        '</select> <label><input data-ed="native" type="checkbox" checked> Prefer aligned vertical source</label> ' : "")+
      '<button data-action="initialize">Create draft</button>'+(kind==="episode" && project.plan?.segments?.length?
        ' <button data-action="blank">Start blank</button>':"");
    get("assets").innerHTML = assets.map(item => '<button class="ed-asset" data-asset="'+esc(item.id)+'" aria-pressed="'+(selection===item.id)+'"><span>'+esc(name(item))+'</span><small>'+esc(item.role || item.kind)+' · '+sec(item.media?.duration)+'</small></button>').join("") || '<p>No imported media</p>';
    drawTracks();
    drawInspector();
  }
  function drawTracks() {
    const area = get("tracks"), left = area.scrollLeft, scale = Number(get("zoom").value)/fps();
    const duration = Math.max(fps()*18,total()+fps()*3);
    const width = Math.ceil(duration*scale);
    const ticks = Math.max(1,Math.ceil(76 / Number(get("zoom").value)));
    const ticksMarkup = Array.from({length:Math.min(800,Math.floor(duration/(ticks*fps()))+1)},(_,i) =>
      '<span class="ed-tick" style="left:'+Math.round(i*ticks*fps()*scale)+'px">'+sec(i*ticks)+'</span>').join("");
    area.innerHTML = '<div class="ed-lanes" style="width:calc(var(--ed-track) + '+width+'px)"><div class="ed-row"><div class="ed-track">Timecode</div><div class="ed-ruler" data-ruler>'+ticksMarkup+'</div></div>'+
      tracks().map((track,index) => '<div class="ed-row"><button class="ed-track" aria-pressed="'+(track.id===trackId)+'" data-track="'+esc(track.id)+'">'+
        (track.kind==="picture"?"V":"A")+ (tracks().slice(0,index+1).filter(row=>row.kind===track.kind).length)+ ' · '+esc(track.role?audioRoles[track.role]:track.kind)+
        (track.muted?" · Muted":"")+(track.solo?" · Solo":"")+'</button><div class="ed-lane '+track.kind+'">'+track.clips.map(clip =>
          '<button aria-pressed="'+(clip.id===clipId)+'" title="'+esc(name(asset(clip.asset)))+'" class="ed-clip" data-clip="'+esc(clip.id)+'" data-owner="'+esc(track.id)+
          '" style="left:'+Math.floor(clip.at*scale)+'px;width:'+Math.max(2,Math.ceil((end(clip)-clip.at)*scale))+'px">'+esc(name(asset(clip.asset)))+'</button>'
        ).join("")+'</div></div>').join("")+'<div class="ed-playhead" aria-hidden="true"></div></div>';
    area.scrollLeft = left;
    showPosition();
  }
  function treatment(clip){
    const options=(values,current,suffix)=>values.map(value=>'<option value="'+value+'" '+
      (value===current?'selected':'')+'>'+value+suffix+'</option>').join("");
    return '<label>Playback speed <select data-ed="rate">'+options([1,2,4,8],clip.rate||1,"×")+
      '</select></label><label>Centered zoom <select data-ed="clip-zoom">'+options([100,110,125,150],clip.zoom||100,"%")+
      '</select></label><label>On-screen callout <input maxlength="100" data-ed="callout" value="'+
      esc(clip.callout||"")+'"></label><label><input type="checkbox" data-ed="animate-zoom" '+(clip.animate_zoom?'checked':'')+
      '> Animate zoom</label><label><input type="checkbox" data-ed="dip" '+(clip.dip?'checked':'')+
      '> Dip to black at clip edges</label><button data-action="picture-treatment">Apply picture treatment</button>'+
      field("dissolve","Dissolve from preceding clip (frames)",clip.dissolve??0,0,fps())+
      '<button data-action="dissolve">Apply dissolve</button>';
  }
  function drawInspector() {
    const track = selectedTrack(), clip = selectedClip();
    const mix = draft?.cut;
    const master = mix?'<details><summary>Master audio</summary>'+
      field("master","Master gain (dB)",mix.master_gain_db??0,-60,12)+
      field("lufs","Normalize to LUFS (blank leaves off)",mix.normalize_lufs??"",-24,-12)+
      field("music-start","Approved music begins (seconds)",mix.music_start??0)+
      field("music-end","Approved music ends (blank uses cut end)",mix.music_end??"")+
      '<label><input type="checkbox" data-ed="duck" '+(mix.duck_music!==false?'checked':'')+
      '> Duck music under commentary</label><button data-action="mix-settings">Save mix settings</button></details>':"";
    const incoming = track?.kind==="audio" && clip ? tracks().filter(row=>row.kind==="audio" && row!==track && !row.locked)
      .flatMap(row=>row.clips.filter(next=>clip.at<next.at && next.at<end(clip) && end(clip)<end(next))
        .map(next=>'<option value="'+esc(row.id+':'+next.id)+'">'+esc(name(asset(next.asset)))+'</option>')).join(""):"";
    get("inspector").innerHTML = master + (!track ? '<p>Select a track or clip.</p>' :
      (track.kind==="audio" ? '<div class="ed-inspector-actions"><button data-action="mute" aria-pressed="'+!!track.muted+'">Mute</button><button data-action="solo" aria-pressed="'+!!track.solo+'">Solo</button></div>'+
        '<label>Track role <select data-ed="audio-role">'+Object.entries(audioRoles).map(([key,label])=>
          '<option value="'+key+'" '+(key===(track.role||"mixed")?'selected':'')+'>'+label+'</option>').join("")+
        '</select></label><button data-action="audio-role">Save track role</button>'+
        field("gain","Track gain (dB)",track.gain_db ?? 0,-60,12)+'<button data-action="gain">Set gain</button><button data-action="align">Align and insert OBS stem</button>' : "")+
      (clip ? '<p class="ed-clip-name">'+esc(name(asset(clip.asset)))+'</p>'+
        (track.kind==="picture"?'<label>On-screen caption <input data-ed="caption" maxlength="140" value="'+esc(clip.caption || "")+'"></label><label>Caption in export <select data-ed="caption-style">'+
          ["sidecar","ivory","amber"].map(style=>'<option value="'+style+'" '+(style===(clip.caption_style||draft?.cut.caption_default||"sidecar")?'selected':'')+
          '>'+({sidecar:"Sidecar only",ivory:"Burn in ivory",amber:"Burn in amber"})[style]+'</option>').join("")+
          '</select></label><label>Caption position <select data-ed="caption-position"><option value="bottom">Bottom</option><option value="top" '+
          (clip.caption_position==="top"?'selected':'')+'>Top</option></select></label><button data-action="caption">Save caption</button>'+treatment(clip):"")+field("at","Timeline start (frame)",clip.at)+field("in","Source in (frame)",clip.in)+field("out","Source out (exclusive frame)",clip.out)+
        (track.kind==="audio" ? '<label>Clip audio stream <select data-ed="clip-stream">'+streamOptions(asset(clip.asset),clip.stream||0)+
        '</select></label>'+field("clip-gain","Clip gain (dB)",clip.gain_db??0,-60,12)+
        '<button data-action="clip-mix">Save clip audio</button>'+
        (incoming?'<label>Crossfade into <select data-ed="incoming">'+incoming+'</select></label><button data-action="crossfade">Apply crossfade</button>':"")+
        field("fade-in","Fade in (frames)",clip.fade_in || 0)+field("fade-out","Fade out (frames)",clip.fade_out || 0)+'<button data-action="fades">Set fades</button>'+
        field("audio-offset","Audio lead / lag (frames)",0,-2*fps(),2*fps())+'<button data-action="audio-offset">Move audio only</button>' : "")+
        '<button class="ed-primary" data-action="trim">Apply trim / position</button><div class="ed-inspector-actions"><button data-action="split">Split</button>'+
        (clip.speech_frames?.length?'<button data-action="speech-split">Split near speech boundary</button>':"")+
        '<button data-action="earlier">Move earlier</button><button data-action="later">Move later</button><button data-action="remove">Remove clip</button><button data-action="ripple-delete">Ripple delete on track</button></div>' : '<p>Select a clip to edit its bounds.</p>'));
  }
  function showPosition() {
    get("time").textContent = position(cursor);
    const line = root.querySelector(".ed-playhead");
    if(line) line.style.left = "calc(var(--ed-track) + " + (cursor*Number(get("zoom").value)/fps())+"px)";
  }
  function seek(frame, snapping=false) {
    const limit = Math.max(0,total()-1);
    cursor = Math.max(0,Math.min(limit,Math.round(frame)));
    if (snapping && get("snap").checked) {
      const tolerance = 8*fps()/Number(get("zoom").value);
      const switches = [0,...tracks().flatMap(track => track.clips.flatMap(clip => [clip.at,end(clip)]))];
      const closest = switches.reduce((a,b) => Math.abs(cursor-b)<Math.abs(cursor-a)?b:a,0);
      if (Math.abs(cursor-closest)<=tolerance) cursor=Math.min(limit,closest);
    }
    if (program.hasAttribute("src") && program.readyState) program.currentTime=(cursor+0.1)/fps();
    showPosition();
  }
  async function locked(call) {
    if (working) return;
    working = true;
    root.setAttribute("aria-busy","true");
    try { await call(); }
    catch (error) { status(error.message,true); }
    finally { working=false;root.removeAttribute("aria-busy"); }
  }
  async function save(action, command, blank=false, extra={}) {
    draft = await post(draftPath(),{action,revision:draft?.revision ?? null,command,blank,...extra,
      native:get("native")?.checked || false,candidate_id:get("candidate")?.value || null});
    if (!selectedTrack()) trackId = tracks()[0]?.id;
    seek(cursor);changedPreview();draw();
    status(action==="initialize" ? "Draft created and saved" : "Draft saved · "+position(total()));
    queuePreview();
  }
  async function load() {
    clearTimeout(rebuild);
    draft = await api(draftPath());
    trackId=tracks()[0]?.id;clipId=null;cursor=0;
    changedPreview();draw();
    status(draft?.recovered ? "Recovered previous saved revision" : draft ? "Draft loaded" : "Create a draft to start editing");
  }
  async function renderJob(action, data) {
    const job = await post(url+"/workspace/"+action,data);
    while (root.isConnected) {
      const result=await api(url+"/workspace-results/"+job.id);
      if (result.state==="complete") return {...result,url:url+"/workspace-media/"+job.id};
      if (result.state==="paused") throw new Error("Job paused. Resume it in Production Queue.");
      if (["failed","cancelled","needs_evidence"].includes(result.state)) throw new Error(result.message || result.state);
      status((result.message || result.state)+" · "+pct(result.progress)+"%");
      await new Promise(resolve=>setTimeout(resolve,600));
    }
    return null;
  }
  async function getProxy() {
    const at=Number(get("source-time").value);
    const stream=Number(get("source-stream").value);
    if (windowInfo?.asset===selection && windowInfo.stream===stream && at>=windowInfo.start && at<windowInfo.start+windowInfo.duration) {
      source.currentTime=at-windowInfo.start;return;
    }
    source.pause();
    const info=await renderJob("source_proxy",{asset:selection,at,stream});
    if (!info) return;
    windowInfo={...info,asset:selection,stream};sourceOffset=at-info.start;
    source.src=info.url;
    get("source-label").textContent=name(asset(selection))+
      (info.peaks?.length && info.has_signal===false?" · No signal in this window":"");
    const waveform=get("waveform");
    const peaks=info.peaks || [];
    waveform.toggleAttribute("hidden",!peaks.length);
    waveform.innerHTML=peaks.map((value,i) => {
      const height=Math.min(23,Math.max(1,value*22));
      return '<rect x="'+(i*240/peaks.length)+'" y="'+(12-height/2)+'" width="1.5" height="'+height+'"/>';
    }).join("");
    status("Source proxy ready · "+sec(info.start)+" to "+sec(info.start+info.duration));
  }
  source.addEventListener("loadedmetadata",()=>{ if(sourceOffset>=0 && sourceOffset<source.duration)source.currentTime=sourceOffset; });
  program.addEventListener("loadedmetadata",()=>seek(cursor));
  function animate() {
    if (!root.isConnected) { current=false;context?.close();return; }
    if (!program.paused && program.hasAttribute("src")) {
      cursor=Math.min(Math.max(0,total()-1),Math.floor(program.currentTime*fps()));
      showPosition();
      if(analyser) {
        analyser.getFloatTimeDomainData(peakSamples);
        const peak=Math.max(...peakSamples.map(Math.abs));
        const db=Math.max(-60,20*Math.log10(peak || .001));
        get("meter").value=db;get("peak").textContent=db.toFixed(1)+" dBFS";
      }
      requestAnimationFrame(animate);
    }
  }
  async function play() {
    if(!program.hasAttribute("src"))throw new Error("Build the program preview to play this revision");
    if(!program.paused){program.pause();return;}
    if(globalThis.AudioContext && !context){
      context=new AudioContext();analyser=context.createAnalyser();peakSamples=new Float32Array(analyser.fftSize);
      context.createMediaElementSource(program).connect(analyser).connect(context.destination);
    }
    if(context?.state==="suspended")await context.resume();
    await program.play();animate();
  }
  function edit(action, data={}) {
    return save("edit",{action,track:trackId,id:clipId,...data});
  }
  async function insert(aligned, append=false) {
    const chosen=asset(selection), track=selectedTrack();
    if(!chosen || !track)throw new Error("Select a media source and a track");
    let at=append ? Math.max(0,...track.clips.map(end)) : cursor,start=Number(get("source-time").value);
    let duration=Number(get("insert-length").value);
    if (!Number.isFinite(duration) || duration<1 || duration>180) throw new Error("Choose a range from 1 to 180 seconds.");
    if(aligned) {
      const picture=tracks().filter(row=>row.kind==="picture").flatMap(row=>row.clips);
      const reference=picture.find(clip=>clip.at<=cursor && end(clip)>cursor) || picture[0];
      if(track.kind!=="audio" || !reference)throw new Error("Select an audio track and add a reference picture clip");
      const map=await post(url+"/workspace/align_stem",{asset:selection,picture:reference.asset,source_at:reference.in/fps(),edit_at:reference.at/fps()});
      at=Math.round(map.edit_at*fps());start=map.source_in;duration=Math.max(0,total()/fps()-map.edit_at);
    }
    const ceiling=Math.floor(Number(chosen.media?.duration)*fps()+.00001);
    const sourceIn=Math.round(start*fps()), sourceOut=Math.min(ceiling,sourceIn+Math.floor(duration*fps()));
    await edit("insert",{id:slug("clip"),asset:selection,at,in:sourceIn,out:sourceOut,
      ...(track.kind==="audio"?{stream:Number(get("source-stream").value)}:{})});
  }
  function queuePreview() {
    clearTimeout(rebuild);
    if (!get("auto").checked || button("preview").disabled) return;
    rebuild=setTimeout(()=>{
      if (!root.isConnected || !get("auto").checked) return;
      if (working) queuePreview();
      else button("preview").click();
    },1500);
  }
  get("auto").addEventListener("change",queuePreview);
  for(const key of ["music","stems","crop","narration"])get(key).addEventListener("change",()=>{changedPreview();queuePreview();});
  root.addEventListener("click",event=>{
    const target=event.target.closest("button");
    if(!target || working)return;
    if(target.dataset.asset){
      selection=target.dataset.asset;get("source-time").value=0;
      source.removeAttribute("src");source.load();windowInfo=null;get("source-label").textContent="";
      get("waveform").setAttribute("hidden","");draw();return;
    }
    if(target.dataset.track || target.dataset.clip){
      trackId=target.dataset.owner || target.dataset.track;clipId=target.dataset.clip;
      if(clipId){const clip=selectedClip();seek(Math.max(clip.at,Math.min(cursor,end(clip)-1)));}
      drawTracks();drawInspector();return;
    }
    const action=target.dataset.action;
    if(!action)return;
    locked(async()=>{
      const value=key=>Number(get(key).value);
      if(action==="initialize" || action==="undo" || action==="redo") return save(action);
      if(action==="blank")return save("initialize",undefined,true);
      if(action==="apply-plan" && confirm("Apply the latest planned picture as a new revision? Undo restores your full current edit.")){
        return save("apply-plan");
      }
      if(action==="load-lead"){
        const item=candidates.find(row=>row.id===get("lead").value);
        if(!item)throw new Error("Choose an analysis lead first");
        selection=item.asset_id;get("source-time").value=item.start;
        get("insert-length").value=Math.min(180,item.end-item.start);
        get("lead-note").textContent=(item.review?"Unverified lead · ":"")+item.evidence.join(" · ");
        draw();return getProxy();
      }
      if(action==="confirm-footage"){
        if(!selection)throw new Error("Select a source and play the range before confirming");
        const start=value("source-time");
        await post(url+"/footage-confirmation",{asset:selection,start,end:start+value("insert-length"),
          kind:get("event-kind").value,note:get("observed").value.trim()});
        get("observed").value="";
        status("Creator confirmation saved. Append the range now or include it in the next analysis.");
        return;
      }
      if(action==="source") return getProxy();
      if(action==="play") return play();
      if(action==="previous" || action==="next")return seek(cursor+(action==="next"?1:-1));
      if(["insert","align","append"].includes(action))return insert(action==="align",action==="append");
      if(action==="earlier" || action==="later")return edit("reorder",{direction:action==="earlier"?-1:1});
      if(action==="picture" || action==="audio"){const id=slug(action);await edit("add-track",{track:id,kind:action});trackId=id;clipId=null;draw();return;}
      if(action==="mute" || action==="solo") return edit(action,{value:!selectedTrack()[action==="mute"?"muted":"solo"]});
      if(action==="gain")return edit(action,{value:value("gain")});
      if(action==="audio-role")return edit(action,{role:get("audio-role").value});
      if(action==="clip-mix")return edit(action,{gain_db:value("clip-gain"),stream:value("clip-stream")});
      if(action==="mix-settings")return edit(action,{master_gain_db:value("master"),duck_music:get("duck").checked,
        normalize_lufs:get("lufs").value===""?null:value("lufs"),music_start:value("music-start"),
        music_end:get("music-end").value===""?null:value("music-end")});
      if(action==="crossfade"){
        const [incoming_track,incoming_id]=get("incoming").value.split(":");
        return edit(action,{incoming_track,incoming_id});
      }
      if(action==="dissolve")return edit(action,{frames:value("dissolve")});
      if(action==="export-timeline"){
        const href=URL.createObjectURL(new Blob([JSON.stringify({cut:draft.cut},null,2)],{type:"application/json"}));
        const link=document.createElement("a");link.href=href;link.download=kind+"-timeline.json";link.click();
        setTimeout(()=>URL.revokeObjectURL(href),1000);return;
      }
      if(action==="experiment-create")return save(action,undefined,false,{treatment:get("treatment").value});
      if(action==="experiment-accept" || action==="experiment-reject")
        return save(action,undefined,false,{experiment:draft.experiment.id});
      if(action==="caption")return edit(action,{text:get("caption").value.trim(),
        style:get("caption-style").value,position:get("caption-position").value});
      if(action==="picture-treatment")return edit(action,{rate:value("rate"),zoom:value("clip-zoom"),callout:get("callout").value.trim(),
        animate_zoom:get("animate-zoom").checked,dip:get("dip").checked});
      if(action==="audio-offset")return edit(action,{frames:value("audio-offset")});
      if(action==="fades")return edit(action,{fade_in:value("fade-in"),fade_out:value("fade-out")});
      if(action==="trim")return edit(action,{in:value("in"),out:value("out"),at:value("at")});
      if(action==="split" || action==="speech-split")return edit(action,{at:cursor,new_id:slug("clip")});
      if(action==="remove" || action==="ripple-delete")return edit(action);
      if(action==="preview" || action==="export" || action==="experiment-preview"){
        const experimental=action==="experiment-preview";
        clearTimeout(rebuild);
        const info=await renderJob(action==="export"?"draft_export":"draft_preview",{kind,revision:draft.revision,
          ...(experimental?{experiment:draft.experiment.id}:{}),
          follow_picture_audio:get("stems").checked,mix_approved_music:get("music").checked,portrait_crop:get("crop").checked,
          include_narration:get("narration").checked});
        if(!info)return;
        if (info.revision!==draft.revision) {
          draft=await api(draftPath());
          seek(cursor);
          draw();
        }
        const mix=info.qa?.audio_mix;
        if(mix){
          const number=(n,unit)=>n==null?"unavailable":n.toFixed(1)+" "+unit;
          const warnings=info.qa.technical_warnings||[];
          get("audio-qa").textContent="Audio · "+number(mix.integrated_lufs,"LUFS")+" · "+
            number(mix.true_peak_dbtp,"dBTP")+(warnings.length?" · "+warnings.join(" · "):"");
        }
        const captionsUrl=info.url.replace("/workspace-media/","/workspace-captions/");
        if(action!=="export"){
          program.querySelector("track")?.remove();
          if(info.qa?.captions){
            const captions=document.createElement("track");
            captions.kind="captions";captions.label="Draft captions";captions.srclang="en";
            captions.src=captionsUrl+"/vtt";captions.default=true;program.append(captions);
          }
          program.src=info.url;get("program-label").textContent=experimental?"Experiment preview":"Revision "+info.revision.slice(0,8);
        }
        else{
          const link=document.createElement("a");link.href=info.url;link.download=kind+"-edited.mp4";link.textContent="Download edited MP4";
          get("download").replaceChildren(link);
          if(info.qa?.captions){
            const sidecar=document.createElement("a");sidecar.href=captionsUrl+"/srt";
            sidecar.download=kind+".srt";sidecar.textContent="Download captions";
            get("download").append(" · ",sidecar);
          }
        }
        const warnings=[...(info.qa?.technical_warnings || [])];
        if(info.qa?.automatic_repair_frames)warnings.push("Removed "+
          (info.qa.automatic_repair_frames/fps()).toFixed(1)+" s of frozen footage · Undo available");
        if(info.qa?.music_credit) warnings.push("Music credit · "+info.qa.music_credit);
        status((experimental?"Experiment preview ready":action==="preview"?"Program preview ready":"Edited render ready")+" · "+position(total())+
          (warnings.length?" · "+warnings.join(" · "):""));
      }
    });
  });
  get("kind").addEventListener("change",()=>{if(working){get("kind").value=kind;return;}kind=get("kind").value;locked(load);});
  get("zoom").addEventListener("input",drawTracks);
  function scrub(event) {
    const ruler=root.querySelector("[data-ruler]");
    if(!ruler)return;
    const frame=(event.clientX-ruler.getBoundingClientRect().left)*fps()/Number(get("zoom").value);
    seek(frame,true);
  }
  get("tracks").addEventListener("pointerdown",event=>{
    if(!event.target.closest("[data-ruler]") || event.button!==0)return;
    event.currentTarget.setPointerCapture(event.pointerId);program.pause();scrub(event);
  });
  get("tracks").addEventListener("pointermove",event=>{
    if(event.currentTarget.hasPointerCapture(event.pointerId))scrub(event);
  });
  root.tabIndex=0;
  root.addEventListener("keydown",event=>{
    if(event.target.closest("input,select,textarea,video,a"))return;
    const key=event.key.toLowerCase();
    const action=(event.ctrlKey || event.metaKey) && key==="z" ? (event.shiftKey?"redo":"undo") :
      ({arrowleft:"previous",arrowright:"next",s:"split"})[key] || (key===" " && event.target.tagName!=="BUTTON"?"play":null);
    if(action && button(action) && !button(action).disabled){event.preventDefault();button(action).click();}
  });
  new MutationObserver((_,observer)=>{
    if(root.isConnected)return;
    observer.disconnect();if(current && context)context.close();
  }).observe(container,{childList:true});
  locked(async()=>{
    await load();
    if(connectedMoment && asset(connectedMoment.asset_id)){
      selection=connectedMoment.asset_id;
      get("source-time").value=connectedMoment.start;
      get("insert-length").value=Math.min(180,connectedMoment.end-connectedMoment.start);
      draw();
      await getProxy();
    }
  });
}
