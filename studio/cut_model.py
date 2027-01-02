"""Frame-based picture and audio edit commands for isolated Studio drafts."""
from copy import deepcopy
import math
import re

AUDIO_ROLES = ("mixed", "microphone", "game_audio", "desktop", "music", "narration", "effects")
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
    if clip.get("voice_tempo"):
        return clip["at"],clip["at"]+round(source/clip["voice_tempo"])
    return clip["at"],clip["at"]+(source+rate-1)//rate


def valid_gain(value):
    return type(value) in (int,float) and math.isfinite(value) and -60 <= value <= 12


def validate(cut, assets):
    """Validate referential integrity, duration, role and overlap before committing a draft."""
    fps = cut.get("fps")
    if type(fps) is not int or fps not in FRAME_RATES:
        raise ValueError("Use a supported integer timeline rate")
    if cut.get("caption_default","sidecar") not in {"sidecar","ivory","amber"}:
        raise ValueError("Choose a supported default caption style")
    master = cut.get("master_gain_db",0)
    target = cut.get("normalize_lufs")
    if not valid_gain(master) or target is not None and (
            type(target) not in (int,float) or not math.isfinite(target) or not -24<=target<=-12):
        raise ValueError("Set master gain to −60 through +12 dB and normalization to −24 through −12 LUFS")
    start,end = cut.get("music_start",0),cut.get("music_end")
    if type(start) not in (int,float) or not 0<=start<24*3600 or (
            end is not None and (type(end) not in (int,float) or not start<end<24*3600)):
        raise ValueError("Choose a positive music region inside the timeline")
    if type(cut.get("duck_music",True)) is not bool:
        raise ValueError("Music ducking must be on or off")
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
        if not valid_gain(gain):
            raise ValueError("Track gain must be between -60 and +12 dB")
        if kind=="audio" and track.get("role","mixed") not in AUDIO_ROLES:
            raise ValueError("Select a supported audio track role")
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
            if kind=="audio":
                stream = clip.get("stream",0)
                count = (source.get("media") or {}).get("audio_streams",1 if source.get("kind")=="audio" else 0)
                if type(stream) is not int or type(count) is not int or not 0 <= stream < count:
                    raise ValueError("Select an audio stream present in this source")
                if not valid_gain(clip.get("gain_db",0)):
                    raise ValueError("Clip gain must be between −60 and +12 dB")
            if not all(_frame(clip.get(field)) for field in ("in","out","at")) or clip["in"]>=clip["out"]:
                raise ValueError("Clip source range must contain at least one frame")
            rate,zoom=clip.get("rate",1),clip.get("zoom",100)
            if type(clip.get("animate_zoom",False)) is not bool or type(clip.get("dip",False)) is not bool:
                raise ValueError("Picture transition flags must be boolean")
            if type(rate) is not int or rate not in {1,2,4,8} or type(zoom) is not int or zoom not in {100,110,125,150}:
                raise ValueError("Choose a supported speed and zoom preset")
            callout=clip.get("callout","")
            if not isinstance(callout,str) or len(callout)>100 or any(ord(char)<32 for char in callout):
                raise ValueError("Use a one-line callout of up to 100 characters")
            transition = clip.get("dissolve",0)
            if type(transition) is not int or not 0<=transition<=fps or transition and (
                    kind!="picture" or transition>=clip["out"]-clip["in"]
                    or rate!=1 or clip.get("dip") or clip.get("animate_zoom")):
                raise ValueError("Use up to one second of available dissolve handles on an unretimed picture clip")
            tempo = clip.get("voice_tempo")
            if tempo is not None and (not clip.get("creator_voice") or kind!="audio" or
                    type(tempo) not in (int,float) or not 1<=tempo<=1.10):
                raise ValueError("Only creator narration may use bounded fitting")
            if kind=="audio" and (rate!=1 or zoom!=100 or callout or clip.get("animate_zoom") or clip.get("dip")):
                raise ValueError("Picture treatments require a picture clip")
            if clip.get("caption_style","sidecar") not in ("sidecar","ivory","amber") or clip.get(
                    "caption_position","bottom") not in ("top","bottom"):
                raise ValueError("Choose a supported caption style and position")
            if "speech_frames" in clip and (not isinstance(clip["speech_frames"],list)
                    or len(clip["speech_frames"])>64 or any(not isinstance(row,list) or len(row)!=2
                    or not all(_frame(value) for value in row) or row[0]>=row[1] for row in clip["speech_frames"])):
                raise ValueError("Invalid source speech timecodes")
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
    if action=="mix-settings":
        for key in ("master_gain_db","normalize_lufs","duck_music","music_start","music_end"):
            if key in command:
                updated[key] = command[key]
        return validate(updated,assets)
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
    elif action=="audio-role" and track["kind"]=="audio":
        track["role"] = command.get("role")
    elif action=="insert":
        new_clip = {key:command.get(key) for key in ("id","asset","at","in","out")}
        if track["kind"]=="audio" and "stream" in command:
            new_clip["stream"] = command["stream"]
        track["clips"].append(new_clip)
    else:
        clip = next((row for row in track["clips"] if row["id"]==command.get("id")),None)
        if clip is None:
            raise ValueError("Unknown timeline clip")
        if action=="clip-mix" and track["kind"]=="audio":
            for key in ("gain_db","stream"):
                if key in command:
                    clip[key] = command[key]
        elif action=="crossfade" and track["kind"]=="audio":
            other = next((row for row in tracks if row["id"]==command.get("incoming_track")),None)
            incoming = next((row for row in other["clips"] if row["id"]==command.get("incoming_id")),None) if (
                other and other is not track and other["kind"]=="audio" and not other.get("locked")) else None
            if incoming is None:
                raise ValueError("Select an incoming audio clip on another unlocked track")
            start, end = _bounds(clip)
            left, right = _bounds(incoming)
            if not start < left < end < right:
                raise ValueError("Overlap the end of the outgoing clip with the start of the incoming clip")
            clip["fade_out"] = incoming["fade_in"] = end-left
        elif action=="move":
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
        elif action=="dissolve":
            if track["kind"]!="picture":
                raise ValueError("Select a picture clip")
            clip["dissolve"] = command.get("frames")
        elif action=="picture-treatment":
            if track["kind"]!="picture":
                raise ValueError("Select a picture clip")
            previous=clip.get("rate",1)
            rate=command.get("rate",previous)
            before=_bounds(clip)[1]
            if rate!=previous and (len(tracks)!=1 or rate not in {1,2,4,8} or type(rate) is not int):
                raise ValueError("Change playback speed on a single-picture-track draft before adding other tracks")
            clip.update(rate=rate,zoom=command.get("zoom",clip.get("zoom",100)),
                        callout=command.get("callout",clip.get("callout","")),
                        animate_zoom=command.get("animate_zoom",clip.get("animate_zoom",False)),
                        dip=command.get("dip",clip.get("dip",False)))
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
            clip["caption_style"] = command.get("style",updated.get("caption_default","sidecar"))
            clip["caption_position"] = command.get("position","bottom")
        elif action=="fades":
            clip.update(fade_in=command.get("fade_in",0),fade_out=command.get("fade_out",0))
        elif action in {"split","speech-split"}:
            point = command.get("at")
            if action=="speech-split" and _frame(point) and clip.get("rate",1)==1:
                from .commentary import cut_near_speech
                point = clip["at"]+cut_near_speech(clip,clip["in"]+point-clip["at"])-clip["in"]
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
        speech = [[frame_count(row["start"],fps),frame_count(row["end"],fps)]
                  for row in segment.get("speech",[])[:64] if
                  0<=row["start"]<row["end"]<24*3600 and
                  frame_count(row["start"],fps)<frame_count(row["end"],fps)]
        clips.append({"id":f"picture-{index}","asset":segment["asset_id"],
                      "in":start,"out":start+end-at,"at":at,
                      **({"candidate_id":segment["candidate_id"]} if segment.get("candidate_id") else {}),
                      **({"speech_frames":speech} if speech else {}),
                      **({"zoom":segment["zoom"]} if segment.get("zoom") else {}),
                      **({"preserve_hold":True} if speech or any(isinstance(note,str) and note.startswith("Transcript:")
                                                       for note in segment.get("evidence",[])) else {})})
    settings = (plan or {}).get("learned_cut_settings",{})
    return validate({"fps":fps,"tracks":[{"id":"picture","kind":"picture","clips":clips}],
                     **{key:settings[key] for key in ("caption_default","duck_music") if key in settings}},assets)
