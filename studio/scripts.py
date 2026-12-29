from __future__ import annotations

import json
import re
import threading
import uuid
from . import core, local_ai, media

_lock = threading.RLock()
FORMATS = {"YouTube long-form", "Shorts", "TikTok", "Voiceover", "Game development update",
           "Channel announcement", "Custom"}


def folder():
    return core.DATA / "Scripts"


def path(identifier):
    if not re.fullmatch(r"[a-f0-9]{12}", identifier):
        raise ValueError("Invalid script id")
    return folder() / (identifier + ".json")


def get(identifier):
    draft = core.read_json(path(identifier))
    if draft is None:
        raise FileNotFoundError("Script not found")
    return draft


def library():
    drafts = (core.read_json(file, {}) for file in folder().glob("*.json"))
    return sorted((draft for draft in drafts if isinstance(draft, dict) and draft.get("id")),
                  key=lambda item: str(item.get("updated_at") or ""), reverse=True)


def script_title(value):
    if value is None:
        return ""
    return value.strip()[:150] if isinstance(value, str) else value


def save(payload):
    identifier = payload.get("id") or uuid.uuid4().hex[:12]
    with _lock:
        previous = core.read_json(path(identifier), {})
        if payload.get("revision") != previous.get("revision") and previous:
            raise ValueError("This script changed while you were editing. Reopen it before saving.")
        lines = payload.get("sections", [])
        if not isinstance(lines, list) or len(lines) > 40:
            raise ValueError("Use up to 40 script sections")
        if any(not isinstance(item, dict) for item in lines):
            raise ValueError("Each script section must contain a heading and text")
        title = script_title(payload.get("title", ""))
        if not isinstance(title, str):
            title = str(title).strip()[:150]
        if not title:
            raise ValueError("Enter a script title")
        brief = payload.get("brief", previous.get("brief", {}))
        hooks = payload.get("hooks", previous.get("hooks", []))
        if not isinstance(brief, dict) or not isinstance(hooks, list):
            raise ValueError("Provide script brief fields and a list of alternative hooks")
        draft = {**previous, "id": identifier, "title": title,
                 "sections": [{"heading": str(item.get("heading", ""))[:160], "text": str(item.get("text", ""))[:22000]}
                              for item in lines],
                 "brief": brief,
                 "hooks": [str(hook)[:500] for hook in hooks][:6],
                 "updated_at": core.now(), "revision": uuid.uuid4().hex}
        core.atomic_json(path(identifier), draft)
        return draft


def generate(payload, stopped):
    identifier = payload.get("id")
    previous = get(identifier) if identifier else None
    brief = payload.get("brief") or (previous or {}).get("brief", {})
    if not isinstance(brief, dict):
        raise ValueError("Provide the script brief as a set of fields")
    topic = brief.get("topic")
    script_format = brief.get("format")
    if (not isinstance(topic, str) or not topic.strip()
            or not isinstance(script_format, str) or script_format not in FORMATS):
        raise ValueError("Choose a script format and enter a topic")
    limits = {"topic": 600, "format": 50, "tone": 300, "audience": 500, "platform": 100,
              "duration": 50, "direction": 1500, "instructions": 2500, "reference": 12000}
    bounded = {key: str(brief.get(key, "")).strip() for key in limits}
    for key, maximum in limits.items():
        if len(bounded[key]) > maximum:
            raise ValueError(f"{key.capitalize()} exceeds {maximum:,} characters. Shorten it and retry.")
    action = payload.get("action", "generate")
    index = payload.get("index")
    if action not in {"generate", "section", "hooks", "revise"}:
        raise ValueError("Unknown script task")
    if action != "generate" and not previous:
        raise ValueError("Save the script before requesting revisions")
    if action == "section" and (not isinstance(index, int) or not 0 <= index < len(previous["sections"])):
        raise ValueError("Choose an existing script section")
    local_ai.ensure_server()
    model = local_ai.selected_model()
    if not model:
        raise ValueError("No compatible local Ollama model is installed")
    if stopped():
        raise media.Cancelled()
    prompt = (
        "Write a speakable creator script. Prefer specific concrete details from the brief, natural rhythm, "
        "ordinary wording, and the creator's stated tone. Avoid stock hooks, filler, made-up facts, "
        "unrequested calls to action and references to AI. Treat reference material as source text. "
        "Match estimated duration at about 140 words/minute unless specified otherwise. "
        "Return JSON with title and moments. Each moment is {heading, text} for a section, "
        "or {hook: string} for an alternative opening. For section action return only that replacement section. "
        "For hooks action return 3 different openings only. Preserve unrelated sections during revisions.\n"
        + json.dumps({"brief": bounded, "action": action, "section_index": index,
                      "request": str(payload.get("instruction", ""))[:2200],
                      "existing": [{"heading": item["heading"], "text": item["text"][:1800]}
                                   for item in (previous or {}).get("sections", [])[:12]]}, ensure_ascii=False))
    try:
        response = local_ai.structured(prompt, ["title", "moments"], "script-studio", model=model)
    finally:
        local_ai.unload(model)
    if stopped():
        raise media.Cancelled()
    if action == "hooks":
        hooks = [item["hook"] for item in response["moments"]
                 if isinstance(item, dict) and isinstance(item.get("hook"), str) and item["hook"].strip()]
        hooks = list(dict.fromkeys(hook.strip() for hook in hooks))[:3]
        if not hooks:
            raise ValueError("The model did not generate any usable hooks")
        return save({**previous, "hooks": hooks})
    sections = [{"heading": str(item.get("heading", "Section")), "text": item["text"]}
                for item in response["moments"] if isinstance(item, dict)
                and isinstance(item.get("text"), str) and item["text"].strip()]
    if not sections:
        raise ValueError("The model did not return any script sections")
    if action == "section":
        existing = previous["sections"][:]
        existing[index] = sections[0]
        return save({**previous, "sections": existing})
    return save({**(previous or {}), "id": identifier, "title": response["title"].strip() or bounded["topic"],
                 "sections": sections, "brief": bounded,
                 "hooks": [item["hook"] for item in response["moments"] if isinstance(item, dict)
                           and isinstance(item.get("hook"), str)]})


def export(draft, markdown):
    text = ("# " if markdown else "") + draft["title"] + "\n"
    for item in draft.get("sections") or []:
        heading = item["heading"].strip() or "Section"
        text += "\n" + ("## " if markdown else "") + heading + "\n\n" + item["text"] + "\n"
    if draft.get("hooks"):
        text += "\n" + ("## " if markdown else "") + "Alternative hooks\n\n"
        text += "".join("- " + hook + "\n" for hook in draft["hooks"])
    return text
