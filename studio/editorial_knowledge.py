"""Local editorial evidence. Suggestions only affect a cut after explicit review."""
from copy import deepcopy
import math
import re
import uuid

from . import core

TYPES = ("gameplay","tutorial","development","highlights","recap","short")
FIELDS = {"note","pacing","shot_seconds","narrative","audio","caption","visual","technique","duck_music"}
STATUSES = {"suggested","approved","rejected","disabled"}
TECHNIQUES = {"jump_cut","j_cut","l_cut","timelapse","montage","punch_in","b_roll","text_callout",
              "captions","audio_transition","music_transition","sound_effect","before_after","dissolve"}


def read():
    path = core.DATA/"EditorialKnowledge"/"knowledge.json"
    if not path.exists():
        return {"version":1,"revision":0,"entries":[],"editors":[]}
    data = core.read_json(path)
    if not isinstance(data,dict) or data.get("version")!=1 or type(data.get("revision")) is not int or (
            not all(isinstance(data.get(key),list) for key in ("entries","editors"))):
        raise ValueError("Editorial knowledge cannot be read. Preserve the existing file before recovery.")
    return data


def write(data):
    updated = {**data,"revision":data["revision"]+1}
    core.atomic_json(core.DATA/"EditorialKnowledge"/"knowledge.json",updated)
    return updated


def text(value, limit=320, *, required=False):
    if not isinstance(value,str) or len(value)>limit or any(ord(char)<32 for char in value):
        raise ValueError(f"Enter a single line up to {limit} characters")
    value = value.strip()
    if required and not value:
        raise ValueError("This field is required")
    return value


def entry(data, payload, *, source):
    field = payload.get("field","note")
    if field not in FIELDS:
        raise ValueError("Choose a supported editorial category")
    value = payload.get("value")
    if field=="shot_seconds":
        if type(value) not in (int,float) or not math.isfinite(value) or not 2<=value<=75:
            raise ValueError("Choose a shot length between 2 and 75 seconds")
    elif field=="duck_music":
        if type(value) is not bool:
            raise ValueError("Choose whether to duck music")
    else:
        value = text(value,required=True)
    if field=="caption" and value not in {"sidecar","ivory","amber"}:
        raise ValueError("Choose a supported caption style")
    if field=="technique" and value not in TECHNIQUES:
        raise ValueError("Choose a supported technique")
    direction = payload.get("direction","prefer")
    if direction not in {"prefer","avoid"} or direction=="avoid" and field not in {"technique","note"}:
        raise ValueError("Only a technique or observation can be marked as something to avoid")
    content = payload.get("content_types",[])
    if not isinstance(content,list) or not content or any(kind not in TYPES for kind in content):
        raise ValueError("Select at least one applicable content type")
    editor = payload.get("editor") or None
    if editor is not None and not any(row["name"]==editor for row in data["editors"]):
        raise ValueError("Choose an existing human editor profile")
    return {"id":uuid.uuid4().hex,"field":field,"value":value,"direction":direction,
            "context":text(payload.get("context",""),100),"note":text(payload.get("note","")),
            "content_types":sorted(set(content)),"editor":editor,"status":"suggested",
            "source":source,"confidence":source.get("confidence","creator supplied"),"updated":core.now()}


def modify(data, payload, source=None):
    if type(payload.get("revision")) is not int or payload["revision"]!=data["revision"]:
        raise ValueError("Editorial knowledge changed. Reload before making another edit.")
    updated = deepcopy(data)
    action = payload.get("action")
    if action=="add":
        if len(updated["entries"])>=2000:
            raise ValueError("This knowledge library has reached its entry limit")
        updated["entries"].append(entry(updated,payload,source=source or {"kind":"creator"}))
    elif action=="editor":
        name = text(payload.get("name"),100,required=True)
        if any(row["name"].casefold()==name.casefold() for row in updated["editors"]):
            raise ValueError("That editor already has a profile")
        if len(updated["editors"])>=100:
            raise ValueError("This library has reached its editor profile limit")
        updated["editors"].append({"name":name,"references":[]})
    else:
        current = next((item for item in updated["entries"] if item["id"]==payload.get("id")),None)
        if not current:
            raise ValueError("Choose an existing knowledge entry")
        previous = [{key:value for key,value in current.items() if key!="history"}]
        history = current.get("history",[])
        if action=="status" and payload.get("status") in STATUSES:
            current["status"] = payload["status"]
            current["updated"] = core.now()
            current["history"] = [*history,*previous][-12:]
        elif action=="correct":
            revised = entry(updated,{**current,**payload},source=current["source"])
            revised.update(id=current["id"],history=[*history,*previous][-12:])
            current.update(revised)
        elif action=="undo" and history:
            current.update(history[-1])
            current["history"] = history[:-1]
        else:
            raise ValueError("Choose a valid knowledge review action")
    return updated


def search(data, query="", editor="", status=""):
    words = query.casefold().split()
    return [row for row in reversed(data["entries"]) if (not editor or row["editor"]==editor)
            and (not status or row["status"]==status)
            and all(word in " ".join(str(row.get(key) or "") for key in (
                "field","value","note","context","editor","content_types","source")).casefold() for word in words)]


def select(data, kind, context, editors):
    """Match content and intent. Creator rules supersede editor suggestions."""
    haystack = set(re.findall(r"[a-z0-9]+",context.casefold()))
    eligible = {}
    for row in data["entries"]:
        blocked = row["field"]=="technique" and row["status"] in {"rejected","disabled"} and row["direction"]=="prefer"
        if (row["status"]!="approved" and not blocked) or kind not in row["content_types"] or row["field"]=="note":
            continue
        if blocked:
            row = {**row,"direction":"avoid"}
        if row["editor"] is not None and row["editor"] not in editors:
            continue
        match = set(re.findall(r"[a-z0-9]+",row["context"].casefold()))
        if not match <= haystack:
            continue
        key = (row["field"],row["value"] if row["field"]=="technique" else None)
        eligible.setdefault(key,[]).append(row)
    choices = []
    for key, rows in eligible.items():
        ranked = sorted(rows,key=lambda row:(row["editor"] is None,bool(row["context"])),reverse=True)
        best = ranked[0]
        priority = (best["editor"] is None,bool(best["context"]))
        tied = [row for row in ranked if (row["editor"] is None,bool(row["context"]))==priority]
        if len({(row["value"],row["direction"]) for row in tied})==1:
            choices.append(best)
        elif key[0]=="technique":
            choices.append(next(row for row in tied if row["direction"]=="avoid"))
    return choices


def approval_snapshot(rows):
    return [{key:row[key] for key in ("id","field","value","direction","editor","source")} for row in rows]


def add_reference(data, editor, summary, *, source):
    updated = deepcopy(data)
    profile = next((row for row in updated["editors"] if row["name"]==editor),None)
    if profile is None:
        raise ValueError("Choose a local human editor profile")
    if len(profile["references"])>=50:
        raise ValueError("This editor has reached the reference limit")
    profile["references"].append({"source":source,"observations":summary,"created":core.now()})
    return updated
