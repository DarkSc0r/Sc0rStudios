"""Owner-approved S01.04–.06 local review batch. Formal roadmap state is read-only."""
import json
from pathlib import Path

from . import expansion, repository as repo
from .batch import ERRORS, MODEL, bind_files, proposal_diff, review
from .resources import ResourceDeferred, check
from .roadmap import Queue, digest
from .tasks import run, validate_task, write_json

BRANCH = "feature/studio-independent-review"
GATE = "GATE-0.2.1"
NAV_FOCUS = ":focus-visible{outline:2px solid var(--cyan);outline-offset:3px}"
SAVE = '    await post("/api/preferences",prefs);notice("Settings saved")'
PICK = 'async function pickFiles(){await act(async()=>queued(await post("/api/projects/"+state.projectId+"/pick")))}'
SCOPES = {
    "S01.04": ("Report partial Settings saves accurately","web/app.js",SAVE,
        """    try {
      await post("/api/preferences",prefs);
    } catch(error) {
      throw new Error("Studio settings were saved, but creator preferences were not. " + error.message);
    }
    notice("Settings saved")"""),
    "S01.05": ("Keep the sidebar keyboard focus ring visible within its scroll region","web/style.css",NAV_FOCUS,
        NAV_FOCUS+'\nnav button:focus-visible{outline-offset:-3px}'),
    "S01.06": ("Show pending and canceled file picker states","web/app.js",PICK,
        """async function pickFiles(){
  await act(async()=>{
    const button=document.querySelector('button[onclick="pickFiles()"]');
    if(button){button.disabled=true;button.setAttribute("aria-busy","true")}
    try{
      const result=await post("/api/projects/"+state.projectId+"/pick");
      if(result.cancelled)notice("No files selected");
      else queued(result);
    }finally{
      if(button){button.removeAttribute("aria-busy");button.disabled=false}
    }
  });
}"""),
}
CHECKS = ["studio-unittest","studio-browser"]


def prepare(root, base):
    queue = Queue(base)
    imported = json.loads((base/expansion.CATALOG).read_text(encoding="utf8"))
    if (imported["base_catalog"] != queue.state["catalog_digest"] or not queue.state["paused"]
            or GATE not in queue.state.get("release_holds",{}) or queue.blockers("S01") != [GATE]):
        raise ValueError("Pause the original queue and preserve the S01 release hold before preparing the review batch")
    rows = {item["id"]:item for item in imported["data"]["children"]}
    contracts = {}
    for ident,(objective,path,before,after) in SCOPES.items():
        row = rows[ident]
        if (row["parent_id"] != "S01" or row["parent_risk"] != "low"
                or row["preferred_routing"] != "ollama-first" or row["work_type"] != "bounded_implementation"):
            raise ValueError("The reviewed scope no longer matches " + ident)
        edit = {"path":path,"before":before,"after":after}
        task = {"id":"review-"+ident.lower().replace(".","-"),"objective":objective,
                "role":"Sc0rUI","risk":"low","dependency_policy":"no changes",
                "allowed":[path],"forbidden":["studio/","tests/","Sc0rDev/","tools/"],
                "requirements":["Return one edit; copy this exact replacement verbatim: "+json.dumps(edit)],
                "acceptance":[{"path":path,"op":"contains","text":after}],
                "required_tests":CHECKS,"permitted_commands":CHECKS,"max_repairs":min(2,row["max_local_repairs"]),
                "completion":["Both fixed Docker checks pass; exact diff and local review; isolated Git checkpoint"],
                "escalation":["Set aside after the bounded budget; keep formal roadmap state untouched"]}
        validate_task(task)
        contracts[ident] = task
    return contracts


def batch_files(root, base):
    if (repo.git(root,"branch","--show-current").strip() != BRANCH or repo.git(root,"status","--porcelain")):
        raise ValueError("Select the clean, dedicated Studio review branch")
    folder = base/"review-v020"
    if folder.is_relative_to(root):
        raise ValueError("Keep generated-run storage outside the review checkout")
    folder.mkdir(exist_ok=True)
    return folder,folder/"state.json",repo.git(root,"rev-parse","HEAD").strip()


def authorize(root, base):
    contracts = prepare(root,base)
    folder, path, head = batch_files(root,base)
    if path.exists():
        raise ValueError("Review authorization already exists; existing attempts are retained")
    write_json(path,{"branch":BRANCH,"head":head,"policy_sha256":digest(contracts),"items":{}})
    return {"authorized":list(contracts),"branch":BRANCH,"release_hold":GATE}


def execute(root, base, cfg):
    contracts = prepare(root,base)
    folder,path,head = batch_files(root,base)
    state = json.loads(path.read_text(encoding="utf8"))
    if state["head"] != head or state["policy_sha256"] != digest(contracts):
        raise ValueError("The review policy or branch changed; stop rather than expand authorization")
    pinned = {**cfg,"roles":{**cfg["roles"],"Sc0rUI":[{"name":MODEL,"capabilities":["edit"]}]}}
    for ident,task in contracts.items():
        if ident in state["items"]:
            continue
        run_dir = folder/task["id"]
        try:
            check(base,cfg.get("profile","balanced"),cfg.get("resources",{}))
            _, filename, before, after = SCOPES[ident]
            _, expected = bind_files(root,head,{filename:[(before,after)]})
            result = run(root,task,pinned,folder,isolated=True,expected_revision=head)
            if result["state"] == "Deferred":
                return {"state":"Deferred","items":state["items"]}
            if result["state"] != "Awaiting approval":
                raise ValueError(result.get("reason",result["state"]))
            if not result.get("isolation",{}).get("studio-browser"):
                raise ValueError("No Docker browser validation evidence")
            diff = proposal_diff(run_dir,head,expected,result,ident)
            finding = review(diff,cfg)
            patch = folder/"checkpoint.patch"
            patch.write_text(diff,encoding="utf8",newline=chr(10))
            repo.git(root,"apply","--check","--index",str(patch))
        except ResourceDeferred:
            return {"state":"Deferred","items":state["items"]}
        except ERRORS as exc:
            state["items"][ident] = {"status":"Set aside","reason":" ".join(str(exc).split())[:350]}
            write_json(path,state)
            continue
        repo.git(root,"apply","--index",str(patch))
        if (repo.git(root,"show",":"+filename) != expected[filename]
                or repo.git(root,"diff","--cached","--name-only").splitlines() != [filename]):
            raise ValueError("Checkpoint index does not match the authorized edit")
        repo.git(root,"diff","--cached","--check")
        repo.git(root,"-c","user.name=Sc0rDev","-c","user.email=sc0rdev@localhost",
                 "-c","commit.gpgSign=false","commit","-m","dev: "+task["objective"])
        head = repo.git(root,"rev-parse","HEAD").strip()
        state["head"] = head
        state["items"][ident] = {"status":"Checkpointed","commit":head,"review":finding,
                                 "attempts":len(result["attempts"])}
        write_json(path,state)
        print(json.dumps({"id":ident,**state["items"][ident]}),flush=True)
    return {"state":"Batch finished","items":state["items"]}
