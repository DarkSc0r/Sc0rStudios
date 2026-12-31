"""Frame-based picture and audio edit commands for isolated Studio drafts."""
from copy import deepcopy
import math
import re

FRAME_RATES = (24, 25, 30, 50, 60)
MAX_FRAMES = 24 * 3600 * 60
MAX_TRACKS = 24
MAX_CLIPS = 700
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,64}")


def frame_count(seconds, fps):
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0 <= seconds < 24*3600:
        raise ValueError("Expected a finite timestamp within one day")
    return round(seconds*fps)


def _frame(value):
    return type(value) is int and 0 <= value <= MAX_FRAMES


def _identifier(value):
    return isinstance(value,str) and IDENTIFIER.fullmatch(value) is not None


def _bounds(clip):
    source=clip["out"]-clip["in"]
    rate=clip.get("rate",1)
    return clip["at"],clip["at"]+(source+rate-1)//rate


def validate(cut, assets):
    """Validate referential integrity, duration, role and overlap before committing a draft."""
    fps = cut.get("fps")
    if type(fps) is not int or fps not in FRAME_RATES:
        raise ValueError("Use a supported integer timeline rate")
    tracks = cut.get("tracks")
    if not isinstance(tracks,list) or len(tracks)>MAX_TRACKS:
        raise ValueError("Invalid timeline track count")
    used_tracks, used_clips = set(), set()
    for track in tracks:
        if not isinstance(track,dict):
            raise ValueError("Invalid timeline track")
        key = track.get("id")
        kind = track.get("kind")
        if not _identifier(key) or key in used_tracks or kind not in ("picture","audio"):
            raise ValueError("Invalid or duplicate track identity")
        for field in ("locked","muted","solo"):
            if field in track and type(track[field]) is not bool:
                raise ValueError("Track flags must be boolean")
        gain = track.get("gain_db",0)
        if type(gain) not in (int,float) or not math.isfinite(gain) or not -60<=gain<=12:
            raise ValueError("Track gain must be between -60 and +12 dB")
        used_tracks.add(key)
        clips = track.get("clips")
        if not isinstance(clips,list) or len(used_clips)+len(clips)>MAX_CLIPS:
            raise ValueError("Invalid clip count")
        for clip in clips:
            if not isinstance(clip,dict):
                raise ValueError("Invalid timeline clip")
            identifier = clip.get("id")
            asset_id = clip.get("asset")
            source = assets.get(asset_id) if isinstance(asset_id,str) else None
            if not _identifier(identifier) or identifier in used_clips or source is None:
                raise ValueError("Clip ID or source asset is invalid")
            if kind=="picture" and source.get("kind")!="video":
                raise ValueError("A picture track requires a video source")
            if kind=="audio" and (source.get("kind") not in {"video","audio"}
                    or source.get("kind")=="video" and not (source.get("media") or {}).get("audio_streams")):
                raise ValueError("An audio track requires media with audio")
            if not all(_frame(clip.get(field)) for field in ("in","out","at")) or clip["in"]>=clip["out"]:
                raise ValueError("Clip source range must contain at least one frame")
            rate,zoom=clip.get("rate",1),clip.get("zoom",100)
            if type(rate) is not int or rate not in {1,2,4,8} or type(zoom) is not int or zoom not in {100,110,125,150}:
                raise ValueError("Choose a supported speed and zoom preset")
            callout=clip.get("callout","")
            if not isinstance(callout,str) or len(callout)>100 or any(ord(char)<32 for char in callout):
                raise ValueError("Use a one-line callout of up to 100 characters")
            if kind=="audio" and (rate!=1 or zoom!=100 or callout):
                raise ValueError("Picture treatments require a picture clip")
            caption = clip.get("caption","")
            if not isinstance(caption,str) or len(caption)>140 or any(ord(char)<32 for char in caption):
                raise ValueError("Use a caption of up to 140 characters on one line")
            fades = [clip.get(field,0) for field in ("fade_in","fade_out")]
            if not all(_frame(value) for value in fades) or sum(fades)>clip["out"]-clip["in"]:
                raise ValueError("Audio fades must fit inside the clip")
            duration = (source.get("media") or {}).get("duration")
            if clip["out"]>frame_count(duration,fps) or _bounds(clip)[1]>MAX_FRAMES:
                raise ValueError("Clip extends beyond its source or timeline bounds")
            used_clips.add(identifier)
        ends = 0
        for clip in sorted(clips,key=lambda item:item["at"]):
            start,stop = _bounds(clip)
            if start<ends:
                raise ValueError("Clips cannot overlap on the same track")
            ends = stop
    return cut


def execute(cut, command, assets):
    """Apply one command to a copy. The original draft and source media stay untouched."""
    validate(cut,assets)
    updated = deepcopy(cut)
    tracks = updated["tracks"]
    action = command.get("action")
    if action=="add-track":
        tracks.append({"id":command.get("track"),"kind":command.get("kind"),
                       "locked":False,"muted":False,"clips":[]})
        return validate(updated,assets)
    track = next((row for row in tracks if row["id"]==command.get("track")),None)
    if track is None:
        raise ValueError("Unknown timeline track")
    if action=="lock":
        track["locked"] = command.get("value")
    elif track.get("locked"):
        raise ValueError("Unlock the track before editing")
    elif action in ("mute","solo","gain"):
        track[{"mute":"muted","solo":"solo","gain":"gain_db"}[action]] = command.get("value")
    elif action=="insert":
        track["clips"].append({key:command.get(key) for key in ("id","asset","at","in","out")})
    else:
        clip = next((row for row in track["clips"] if row["id"]==command.get("id")),None)
        if clip is None:
            raise ValueError("Unknown timeline clip")
        if action=="move":
            clip["at"] = command.get("at")
        elif action=="reorder":
            ordered = sorted(track["clips"],key=lambda row:row["at"])
            direction = command.get("direction")
            position = ordered.index(clip)
            if type(direction) is not int or direction not in (-1,1) or not 0<=position+direction<len(ordered):
                raise ValueError("There is no neighboring clip in that direction")
            left,right = sorted((position,position+direction))
            earlier,later = ordered[left],ordered[right]
            begin,finish = _bounds(earlier)
            gap = later["at"]-finish
            later["at"] = begin
            earlier["at"] = _bounds(later)[1]+gap
        elif action=="trim":
            clip.update({key:command.get(key,clip[key]) for key in ("in","out","at")})
        elif action=="picture-treatment":
            if track["kind"]!="picture":
                raise ValueError("Select a picture clip")
            previous=clip.get("rate",1)
            rate=command.get("rate",previous)
            before=_bounds(clip)[1]
            if rate!=previous and (len(tracks)!=1 or rate not in {1,2,4,8} or type(rate) is not int):
                raise ValueError("Change playback speed on a single-picture-track draft before adding other tracks")
            clip.update(rate=rate,zoom=command.get("zoom",clip.get("zoom",100)),
                        callout=command.get("callout",clip.get("callout","")))
            if rate!=previous:
                change=_bounds(clip)[1]-before
                for other in track["clips"]:
                    if other is not clip and other["at"]>=before:
                        other["at"]+=change
        elif action=="audio-offset":
            delta=command.get("frames")
            if track["kind"]!="audio" or type(delta) is not int or not -2*cut["fps"]<=delta<=2*cut["fps"]:
                raise ValueError("Select audio and enter an offset between minus and plus two seconds")
            clip["at"]+=delta
        elif action=="caption":
            clip["caption"] = command.get("text")
        elif action=="fades":
            clip.update(fade_in=command.get("fade_in",0),fade_out=command.get("fade_out",0))
        elif action=="split":
            point = command.get("at")
            left,right = _bounds(clip)
            if not _frame(point) or not left<point<right:
                raise ValueError("Split must land inside the clip")
            offset = clip["in"]+(point-left)*clip.get("rate",1)
            if (clip.get("fade_in",0)>point-left or clip.get("fade_out",0)>right-point):
                raise ValueError("Move the split beyond the outer fades")
            track["clips"].append({**clip,"id":command.get("new_id"),"at":point,"in":offset,"fade_in":0})
            clip.update(out=offset,fade_out=0)
        elif action in ("remove","ripple-delete"):
            start,end = _bounds(clip)
            track["clips"].remove(clip)
            if action=="ripple-delete":
                for later in track["clips"]:
                    if later["at"]>=end:
                        later["at"] -= end-start
        else:
            raise ValueError("Unsupported timeline command")
    validated = validate(updated,assets)
    for row in validated["tracks"]:
        row["clips"].sort(key=lambda clip:clip["at"])
    return validated


def draft_review(cut):
    """Describe missing picture coverage and audio use before rendering is approved."""
    picture = []
    audio = []
    duration = 0
    solo = any(track["kind"]=="audio" and track.get("solo") and not track.get("muted") for track in cut["tracks"])
    for track in cut["tracks"]:
        for clip in track["clips"]:
            left,right = _bounds(clip)
            duration = max(duration,right)
            if track.get("muted"):
                continue
            if track["kind"]=="picture":
                picture.append((left,right))
            elif not solo or track.get("solo"):
                audio.append((left,right))
    gaps = []
    distance = 0
    for left,right in sorted(picture):
        if left>distance:
            gaps.append([distance,left])
        distance = max(distance,right)
    if distance<duration:
        gaps.append([distance,duration])
    return {"duration_frames":duration,"picture_gaps":gaps,
            "active_audio_clips":len(audio),"render_ready":bool(picture),
            "render_blocker":"" if picture else "Add a visible picture clip before rendering"}


def from_episode(plan, assets, fps):
    """Import existing cut timestamps into a new picture draft, without changing production."""
    if type(fps) is not int or fps not in FRAME_RATES:
        raise ValueError("Use a supported integer timeline rate")
    clips = []
    for index, segment in enumerate((plan or {}).get("segments",[]),1):
        start = frame_count(segment["start"],fps)
        at = frame_count(segment["timeline_start"],fps)
        end = frame_count(segment["timeline_start"]+(segment["end"]-segment["start"]),fps)
        clips.append({"id":f"picture-{index}","asset":segment["asset_id"],
                      "in":start,"out":start+end-at,"at":at,
                      **({"candidate_id":segment["candidate_id"]} if segment.get("candidate_id") else {}),
                      **({"preserve_hold":True} if any(isinstance(note,str) and note.startswith("Transcript:")
                                                       for note in segment.get("evidence",[])) else {})})
    return validate({"fps":fps,"tracks":[{"id":"picture","kind":"picture","clips":clips}]},assets)
