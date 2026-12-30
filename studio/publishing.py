from __future__ import annotations

import math
import re
from pathlib import Path

from . import core


def _stamp(seconds: float) -> str:
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Chapter time must be a finite nonnegative number")
    seconds = int(seconds)
    hours, tail = divmod(seconds, 3600)
    minutes, seconds = divmod(tail, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def generate(data: dict, plan: dict, final_video: Path | None = None) -> dict:
    series = core.profile_for(data["series_id"])
    folder = core.project_path(data["id"]) / "Publishing"
    title = data["title"]
    if len(title) > 100:
        title = title[:97].rstrip() + "..."
    goal = series.get("long_term_goal", "")
    rules = series.get("rules", [])
    evidence = [s["label"] for s in plan.get("segments", [])
                if s["confidence"] >= 0.8 and not s.get("requires_visual_review")]
    chapters = []
    rendered_segments = [core.project_path(data["id"]) / "Final" / "segments" / f"segment-{i+1:03d}.mp4"
                         for i in range(len(plan.get("segments", [])))] if final_video else []
    measured = []
    if rendered_segments and all(path.is_file() for path in rendered_segments):
        try:
            measured = [core.probe(path)["duration"] for path in rendered_segments]
        except (OSError, RuntimeError, KeyError, ValueError):
            measured = []
    precise = bool(measured) and all(type(value) in (int, float) and math.isfinite(value)
                                     and value > 0 for value in measured)
    if plan.get("segments"):
        cursor = 0.0
        for index, segment in enumerate(plan["segments"]):
            visible = "Footage to review" if segment.get("requires_visual_review") else segment["label"]
            chapters.append({"time": _stamp(cursor), "label": " ".join(visible.split())[:58] or "Untitled chapter"})
            cursor += measured[index] if precise else segment["end"] - segment["start"]
    description_parts = [f"{title} | {series.get('name', 'Gaming series')}"]
    if rules:
        description_parts.append("Series rules:\n" + "\n".join("• " + rule for rule in rules))
    if goal:
        description_parts.append("Series goal: " + goal)
    if series.get("twitch_url"):
        description_parts.append("Live: " + series["twitch_url"])
    if series.get("discord_url"):
        description_parts.append("Community: " + series["discord_url"])
    description = "\n\n".join(description_parts) + "\n"
    template = series.get("description_template", "")
    if template:
        for tag, value in {"title": title, "series": series.get("name", ""),
                           "description": description, "twitch": series.get("twitch_url", ""),
                           "discord": series.get("discord_url", "")}.items():
            template = template.replace("{{" + tag + "}}", value)
        description = template
    if data.get("music_credit"):
        description += "\n\nMusic: " + data["music_credit"] + "\n"
    tags = [series.get("name", ""), series.get("game", ""), "gaming",
            series.get("creator", "")]
    if "neotech" in series.get("name", "").lower():
        tags.extend(["FTB NeoTech", "modded Minecraft"])
    hashtags = ["#" + re.sub(r"[^A-Za-z0-9]", "", value)
                for value in (series.get("game", ""), series.get("name", ""))
                if re.sub(r"[^A-Za-z0-9]", "", value)]
    package = {
        "status": "DRAFT — creative review required",
        "title": title,
        "alternatives": [title + " | Episode", series.get("name", "") + " — " + title],
        "description": description,
        "chapters": chapters,
        "chapters_note": ("Timed from rendered segments; review chapter names" if precise else
                          "Provisional timings; retimestamp against final rendered video" if chapters else
                          "Create a first cut to generate draft chapters"),
        "tags": [t for t in tags if t], "hashtags": hashtags,
        "playlist": series.get("name", ""),
        "pinned_comment": "Which part of this episode would you have handled differently?",
        "discord": f"New {series.get('name', 'episode')} video: [VIDEO_URL]",
        "tiktok": f"A moment from {series.get('name', 'the stream')}. Full episode: [VIDEO_URL]",
        "youtube_shorts": "Full episode: [VIDEO_URL]",
        "verified_marker_labels": evidence,
        "final_video": str(final_video) if final_video else None,
        "project_name": data["title"],
        "export_filename": final_video.name if final_video else None,
        "music_free_video": data.get("music_free_video"),
        "suggested_release": series.get("release_preference", ""),
        "shorts": [{**clip, "youtube_title": clip.get("title", title)[:100],
                    "tiktok_caption": clip.get("title", title) + " " + " ".join(hashtags),
                    "youtube_description": "Full episode: [VIDEO_URL] " + " ".join(hashtags)}
                   for clip in data.get("shorts", [])],
        "warnings": ["No claims about milestones were generated from low-confidence footage.",
                     "Titles, description, chapters, and music credits need final creative review."]}
    core.atomic_json(folder / "publishing.json", package)
    for index, short in enumerate(package["shorts"], 1):
        core.atomic_json(folder / f"short-{index}-publishing.json", short)
    (folder / "README.md").write_text(
        "# Publishing draft\n\n"
        "This package is for manual review and upload. Nothing is published automatically.\n\n"
        "## Title\n\n" + title + "\n\n## Description\n\n" + description +
        "\n## Provisional chapters\n\n" +
        "\n".join(c["time"] + " " + c["label"] for c in chapters) +
        "\n\n## Tags\n\n" + ", ".join(package["tags"]) +
        "\n\n## Hashtags\n\n" + " ".join(package["hashtags"]) +
        "\n\n## Pinned comment\n\n" + package["pinned_comment"] +
        "\n\nReplace [VIDEO_URL] only after the video is public.\n", encoding="utf-8")
    return package
