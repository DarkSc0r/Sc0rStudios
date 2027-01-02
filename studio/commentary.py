"""Source-timed speech evidence and cut suggestions. Cue labels require review."""
from math import isfinite
import re


def segment_cue(text):
    if re.search(r"\b(?:because|here is how|the reason|that means)\b",text,re.I):
        return "possible explanation"
    if re.search(r"\b(?:oh no|no way|what happened|look at that)\b",text,re.I):
        return "possible reaction"
    if re.search(r"\b(?:just kidding|that was a joke|laughing)\b",text,re.I):
        return "possible joke"
    return "speech"


def speech_intervals(segments, *, offset=0, pause_seconds=1.2):
    ordered = sorted((row for row in segments if isinstance(row,dict) and
                      isinstance(row.get("text"),str) and row["text"].strip() and
                      all(type(row.get(key)) in (int,float) and isfinite(row[key]) for key in ("start","end"))
                      and 0<=row["start"]<row["end"]),key=lambda row:row["start"])
    speech = []
    for row in ordered:
        start,end=row["start"]+offset,row["end"]+offset
        if end<=0:
            continue
        cue = {"start":max(0,start),"end":end,"label":segment_cue(row["text"]),"text":row["text"][:180]}
        if speech and start-speech[-1]["end"]>=pause_seconds:
            cue["pause_before"] = round(start-speech[-1]["end"],3)
        speech.append(cue)
    return speech


def cut_near_speech(clip, frame):
    """Return the closest legal boundary outside every overlapping utterance."""
    inside = [row for row in clip.get("speech_frames",[]) if row[0]<frame<row[1]]
    if not inside:
        return frame
    candidates = {point for row in clip["speech_frames"] for point in row}
    available = [point for point in candidates if clip["in"]<point<clip["out"] and
                 all(not left<point<right for left,right in clip["speech_frames"])]
    if not available:
        raise ValueError("No speech-safe boundary inside this clip. Extend the clip or choose a manual split.")
    return min(available,key=lambda point:(abs(point-frame),point))
