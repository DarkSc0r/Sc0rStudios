"""Measure editing decisions from a creator-confirmed reference cut."""
from __future__ import annotations

from collections import Counter
import math
from statistics import median


def summarize(cut_duration: float, sources: dict[str, float], spans: list[dict]) -> dict:
    """Use explicit source and cut ranges. Draft mappings never change creator preferences."""
    if not math.isfinite(cut_duration) or cut_duration <= 0 or not spans:
        raise ValueError("Provide a positive edit duration and at least one matched clip")
    accepted = []
    for span in spans:
        source = span["source"]
        start, end = span["source_start"], span["source_end"]
        cut_start, cut_end = span["cut_start"], span["cut_end"]
        duration = sources.get(source)
        if not isinstance(duration, (int, float)) or not math.isfinite(duration):
            raise ValueError("Every clip needs a known original source duration")
        if (not all(math.isfinite(value) for value in (start, end, cut_start, cut_end))
                or not 0 <= start < end <= duration
                or not 0 <= cut_start < cut_end <= cut_duration):
            raise ValueError("Clip mapping extends outside its original footage or reference cut")
        accepted.append((cut_start, cut_end, source, start, end, span.get("decision", "keep")))
    accepted.sort(key=lambda row: row[0])
    prior_end = 0.0
    seconds = []
    speeds = []
    gaps = []
    counts = Counter()
    reuse = {}
    for start, end, source, source_start, source_end, decision in accepted:
        if start < prior_end:
            raise ValueError("Overlapping primary-picture clips require a flattened reference track")
        if start > prior_end:
            gaps.append(start - prior_end)
        length = end - start
        seconds.append(length)
        speeds.append((source_end - source_start) / length)
        counts[decision] += 1
        reuse.setdefault(source, []).append((source_start, source_end))
        prior_end = end
    if cut_duration > prior_end:
        gaps.append(cut_duration - prior_end)
    kept = {}
    for source, intervals in reuse.items():
        last = 0.0
        total = 0.0
        for start, end in sorted(intervals):
            total += max(0.0, end - max(start, last))
            last = max(last, end)
        kept[source] = round(total, 3)
    return {"schema_version": 1, "clip_count": len(accepted),
            "mapped_fraction": round(sum(seconds) / cut_duration, 4),
            "median_shot_seconds": round(median(seconds), 3),
            "median_speed_ratio": round(median(speeds), 3),
            "unmapped_seconds": round(sum(gaps), 3),
            "longest_unmapped_seconds": round(max(gaps, default=0), 3),
            "unmapped_interval_count": len(gaps),
            "unique_source_seconds": kept,
            "reused_source_seconds": {source: round(max(0, sum(end-start for start,end in intervals)
                                                        - kept[source]), 3)
                                      for source, intervals in reuse.items()},
            "decisions": dict(counts)}
