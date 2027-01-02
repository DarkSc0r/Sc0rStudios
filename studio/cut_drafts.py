"""Autosave isolated episode and Short drafts with persistent undo and redo."""
from copy import deepcopy
import hashlib
import json
import uuid

from . import core, cut_model, draft_production, jobs, media

HISTORY_LIMIT = 20
DRAFT_KINDS = frozenset(draft_production.KINDS)


class DraftConflict(ValueError):
    """A stale client tried to replace a newer edit."""


def _paths(root, kind):
    if kind not in DRAFT_KINDS:
        raise ValueError("Unknown draft kind")
    folder = root / "TimelineDrafts"
    primary = folder / (kind+".json")
    backup = folder / (kind+".previous.json")
    workspace = core.PROJECTS.resolve()
    if not root.resolve().is_relative_to(workspace):
        raise ValueError("Draft project is outside Studio storage")
    for path in (root,folder,primary,backup):
        try:
            status = path.lstat()
        except FileNotFoundError:
            continue
        if path.is_symlink() or getattr(status,"st_file_attributes",0)&0x400:
            raise ValueError("Linked draft storage is not supported")
    if not folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("Draft storage is outside the project")
    return primary,backup


def _read(path):
    try:
        if path.stat().st_size>12_000_000:
            return None
        data = json.loads(path.read_text(encoding="utf8"))
    except (UnicodeError,json.JSONDecodeError,FileNotFoundError):
        return None
    if (not isinstance(data,dict) or data.get("version")!=1
            or not isinstance(data.get("revision"),str) or not cut_model._identifier(data["revision"])
            or not isinstance(data.get("updated"),str)
            or not isinstance(data.get("history"),list) or not 1<=len(data["history"])<=HISTORY_LIMIT
            or any(not isinstance(entry,dict) for entry in data["history"])
            or type(data.get("cursor")) is not int or not 0<=data["cursor"]<len(data["history"])):
        return None
    return data


def _state(primary, backup):
    current = _read(primary)
    if current is not None:
        return current,False
    prior = _read(backup)
    if prior is not None:
        return prior,True
    if primary.exists() or backup.exists():
        raise ValueError("Draft could not be recovered. Preserve both files for review.")
    return None,False


def cut_identity(cut):
    return hashlib.sha256(json.dumps(cut,sort_keys=True).encode()).hexdigest()


def experiment_cut(cut, treatment, assets):
    alternative = deepcopy(cut)
    for track in alternative["tracks"]:
        if track["kind"]!="picture" or track.get("locked"):
            continue
        for clip in track["clips"]:
            if treatment=="restrained":
                for key in ("zoom","animate_zoom","dip","dissolve","callout"):
                    clip.pop(key,None)
            elif treatment=="readable-captions" and clip.get("caption"):
                clip.update(caption_position="top",caption_style="ivory")
    if alternative==cut:
        raise ValueError("This treatment would leave the draft unchanged")
    alternative.pop("automatic",None)
    return cut_model.validate(alternative,assets)


def edit_evidence(action, command, before, after):
    command = command or {}
    def find(cut):
        return next((clip for track in cut.get("tracks",[]) for clip in track["clips"]
                     if command.get("id")==clip["id"]),None)
    def describe(clip):
        return {key:clip[key] for key in ("asset","in","out","at","caption","zoom","dip","dissolve","gain_db","stream")
                if key in clip} if clip else None
    return {"id":uuid.uuid4().hex,"action":command.get("action",action),"track":command.get("track"),
            "before":describe(find(before)),"after":describe(find(after)),
            "settings":{key:command[key] for key in ("role","gain_db","master_gain_db","normalize_lufs","style",
                                                    "position","value","fade_in","fade_out","frames") if key in command},
            "at":core.now()}


def _projection(state, recovered):
    cursor = state["cursor"]
    cut = state["history"][cursor]
    return {"revision":state["revision"],"cut":cut,"updated":state["updated"],
            "can_undo":cursor>0,"can_redo":cursor+1<len(state["history"]),"recovered":recovered,
            "review":cut_model.draft_review(cut),"changes":state.get("changes",[]),
            "experiment":state.get("experiment")}


def load(project_id, kind):
    with jobs._guard, core._lock:
        primary,backup = _paths(core.project_path(project_id),kind)
        state,recovered = _state(primary,backup)
        return _projection(state,recovered) if state else None


def seed_automatic(project_id, found, *, episode, shorts):
    """Create missing drafts. User edits always retain their own history."""
    project = core.project(project_id)
    chosen = media.short_candidates(found,project)[:3] if shorts else []
    seeds = ([("episode",None)] if episode else [])+list(zip(("short","short-2","short-3"),chosen))
    for kind,item in seeds:
        if load(project_id,kind) is None:
            try:
                update(project_id,kind,{"action":"initialize","revision":None,"native":True,
                                        "candidate_id":item["id"] if item else None},automatic=True)
            except DraftConflict:
                continue


def update(project_id, kind, request, *, automatic=False, repaired=None):
    """Commit a draft edit only if it addresses the last observed revision."""
    with jobs._guard, core._lock:
        root = core.project_path(project_id)
        primary,backup = _paths(root,kind)
        prior,recovered = _state(primary,backup)
        action = request.get("action")
        experiment = prior.get("experiment") if prior else None
        changes = prior.get("changes",[]) if prior else []
        before = prior["history"][prior["cursor"]] if prior else {}
        revision = request.get("revision")
        if revision != (prior["revision"] if prior else None):
            raise DraftConflict("Draft changed. Reload the latest revision and retry.")
        assets = {asset["id"]:asset for asset in core.project(project_id).get("assets",[])}
        connected = None
        if action=="apply-connected-events" and kind=="episode":
            from . import contextual_events, editorial, project_admin
            project_admin.idle(project_id)
            project = core.project(project_id)
            if request.get("link_revision") != contextual_events.link_history(project)["revision"]:
                raise DraftConflict("Connected Events changed. Reload and retry.")
            found = core.read_json(root/"Analysis"/"candidates.json",[])
            connected = editorial.plan_episode({**project,"mode":"episode","detected_mode":"episode"},found,
                                               lambda:False,connected_draft=True)
        if prior is None:
            if action!="initialize" and connected is None:
                raise ValueError("Initialize the draft before editing")
            fps = request.get("fps",30)
            plan = None
            if kind=="episode" and request.get("blank") is not True:
                plan = connected or core.read_json(root/"Analysis"/"plan.json")
            seed = request.get("candidate_id")
            if kind!="episode" and seed is not None:
                project = core.project(project_id)
                candidates = core.read_json(root/"Analysis"/"candidates.json",[])
                plan = draft_production.seed_short(project,candidates,seed,native=request.get("native") is True)
            cut = cut_model.from_episode(plan,assets,fps)
            if automatic:
                cut["automatic"] = True
            history,cursor = [cut],0
        else:
            history = list(prior["history"])
            cursor = prior["cursor"]
            if action=="experiment-create":
                if experiment is not None:
                    raise ValueError("Accept or reject the current experiment first")
                treatment=request.get("treatment")
                if treatment not in {"restrained","readable-captions"}:
                    raise ValueError("Choose an available editing experiment")
                alternative=experiment_cut(history[cursor],treatment,assets)
                experiment={"id":uuid.uuid4().hex,"treatment":treatment,"base":cut_identity(history[cursor]),
                            "cut":alternative,"created":core.now()}
            elif action in {"experiment-accept","experiment-reject"}:
                if not experiment or experiment["id"]!=request.get("experiment"):
                    raise ValueError("Reload the current experiment before reviewing it")
                if action=="experiment-accept":
                    if experiment["base"]!=cut_identity(history[cursor]):
                        raise DraftConflict("The original draft changed. Reject this experiment and create a new one.")
                    new=cut_model.validate(experiment["cut"],assets)
                    history=(history[:cursor+1]+[new])[-HISTORY_LIMIT:]
                    cursor=len(history)-1
                decision=edit_evidence(action,None,{}, {})
                decision["treatment"]=experiment["treatment"]
                changes=[*changes,decision][-100:]
                experiment=None
            elif action in ("undo","redo"):
                cursor += -1 if action=="undo" else 1
                if not 0<=cursor<len(history):
                    raise ValueError("No revision in that direction")
                cut_model.validate(history[cursor],assets)
            elif action in {"apply-plan","apply-connected-events"} and kind=="episode":
                plan=connected or core.read_json(root/"Analysis"/"plan.json")
                if not isinstance(plan,dict) or not plan.get("segments"):
                    raise ValueError("Analyze footage before applying a plan to this draft")
                new=cut_model.from_episode(plan,assets,history[cursor]["fps"])
                history=(history[:cursor+1]+[new])[-HISTORY_LIMIT:]
                cursor=len(history)-1
            elif action=="edit" and isinstance(request.get("command"),dict):
                new = cut_model.execute(history[cursor],request["command"],assets)
                new.pop("automatic",None)
                history = (history[:cursor+1]+[new])[-HISTORY_LIMIT:]
                cursor = len(history)-1
            elif repaired is not None and history[cursor].get("automatic"):
                new = cut_model.validate(repaired,assets)
                new.pop("automatic",None)
                history = (history[:cursor+1]+[new])[-HISTORY_LIMIT:]
                cursor = len(history)-1
            else:
                raise ValueError("Use an edit command, undo or redo")
        if before and action in {"edit","apply-plan","apply-connected-events","undo","redo"}:
            changes=[*changes,edit_evidence(action,request.get("command"),before,history[cursor])][-100:]
        state = {"version":1,"revision":uuid.uuid4().hex,"updated":core.now(),
                 "history":history,"cursor":cursor,"changes":changes,"experiment":experiment}
        if prior is not None and not recovered:
            core.atomic_json(backup,prior)
        core.atomic_json(primary,state)
        return _projection(state,False)
