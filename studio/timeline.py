"""Read-only source and edit mapping for a project's current picture cut."""
from bisect import bisect_right
import math


def _time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def project_marker(source_time, start, end, edit):
    """Project one marker from a half-open source interval to the edit clock."""
    if not all(map(_time, (source_time, start, end, edit))) or not start <= source_time < end:
        return None
    projected = edit + (source_time - start)
    return round(projected, 3) if _time(projected) else None


def source_usage(used, duration):
    """Describe known source usage in seconds without touching the recording."""
    valid_used = _time(used)
    valid_duration = _time(duration)
    return {
        "unique_seconds": used if valid_used else None,
        "unused_seconds": round(max(0, duration - used), 3) if valid_used and valid_duration else None,
        "coverage_fraction": round(min(1, used / duration), 4) if valid_used and valid_duration and duration else None,
    }


def picture_index(plan, assets, markers):
    """Map source marks onto each selected occurrence and measure unique footage usage."""
    names = {item["id"]: item.get("name", item["id"]) for item in assets}
    marks = {}
    for marker in markers:
        if marker.get("asset_id") in names and _time(marker.get("offset")):
            marks.setdefault(marker["asset_id"], []).append(marker)
    for rows in marks.values():
        rows.sort(key=lambda row: row["offset"])
    offsets = {asset: [row["offset"] for row in rows] for asset, rows in marks.items()}
    result = {"shots": [], "sources": [], "invalid_shots": 0}
    used = {}
    for position, shot in enumerate((plan or {}).get("segments") or []):
        asset = shot.get("asset_id")
        start, end, edit = (shot.get(field) for field in ("start", "end", "timeline_start"))
        if not all(map(_time, (start, end, edit))) or end <= start or not _time(edit + (end - start)):
            result["invalid_shots"] += 1
            continue
        used.setdefault(asset, []).append((start, end))
        clock = offsets.get(asset, [])
        # A boundary marker belongs to the shot that starts there, not the preceding shot.
        left = bisect_right(clock, start)
        while left and clock[left-1] == start:
            left -= 1
        right = bisect_right(clock, end)
        while right and clock[right-1] == end:
            right -= 1
        result["shots"].append({
            "number": position + 1, "asset_id": asset, "source": names.get(asset, "Missing asset"),
            "label": shot.get("label") or "Untitled clip", "source_start": start, "source_end": end,
            "edit_start": edit, "edit_end": round(edit + (end-start), 3),
            "markers": [{"label": marker.get("label", "Marker"), "source_time": marker["offset"],
                         "edit_time": project_marker(marker["offset"], start, end, edit)}
                        for marker in marks.get(asset, [])[left:right]],
        })
    for asset, intervals in used.items():
        edge = covered = 0
        for start, end in sorted(intervals):
            covered += max(0, end - max(edge, start))
            edge = max(edge, end)
        result["sources"].append({"asset_id": asset, "name": names.get(asset, "Missing asset"),
                                  "unique_seconds": round(covered, 3), "shot_count": len(intervals)})
    selected = {(shot["asset_id"], marker["source_time"]) for shot in result["shots"] for marker in shot["markers"]}
    result["unselected_markers"] = [
        {"asset_id": asset, "source_time": marker["offset"], "label": marker.get("label", "Marker")}
        for asset, rows in marks.items() for marker in rows
        if (asset, marker["offset"]) not in selected
    ]
    durations = {asset["id"]: (asset.get("media") or {}).get("duration") for asset in assets}
    for row in result["sources"]:
        duration = durations.get(row["asset_id"])
        row.update(source_usage(row["unique_seconds"], duration))
    for asset in assets:
        if asset.get("kind") == "video" and asset["id"] not in used:
            duration = durations.get(asset["id"])
            result["sources"].append({"asset_id": asset["id"], "name": names[asset["id"]],
                                      "shot_count": 0, **source_usage(0, duration)})
    return result
