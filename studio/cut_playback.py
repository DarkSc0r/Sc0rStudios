"""Playback and export of reviewed draft frames using imported originals."""
from array import array
from collections import defaultdict
import hashlib
import math
import os
from pathlib import Path
import tempfile
import wave

from . import core, cut_model, media

PREVIEW_SIZE = (960,540)
EXPORT_SIZE = (1920,1080)
SOURCE_WINDOW = 15
AUDIO_LIMIT = 24


def picture_spans(cut):
    """Half-open render intervals. Later picture tracks cover earlier tracks."""
    starts, ends = defaultdict(list), defaultdict(list)
    duration = 0
    for rank, track in enumerate(cut["tracks"]):
        for clip in track["clips"]:
            left,right = cut_model._bounds(clip)
            duration = max(duration,right)
            if track["kind"]=="picture" and not track.get("muted"):
                starts[left].append((rank,clip))
                ends[right].append(rank)
    points = sorted({0,duration,*starts,*ends})
    spans,visible = [],{}
    for left,right in zip(points,points[1:]):
        for rank in ends[left]:
            visible.pop(rank,None)
        visible.update(starts[left])
        clip = visible[max(visible)] if visible else None
        rate=clip.get("rate",1) if clip else 1
        zoom=clip.get("zoom",100) if clip else 100
        callout=clip.get("callout","") if clip else ""
        source = clip["in"]+(left-clip["at"])*rate if clip else 0
        asset = clip["asset"] if clip else None
        if spans and rate==1 and zoom==100 and not callout and not spans[-1].get("rate") and not spans[-1].get("zoom") and not spans[-1].get("callout") and asset==spans[-1]["asset"] and (clip is None or not clip.get("caption")) and (
                asset is None or not spans[-1].get("caption")) and (
                clip is None or spans[-1].get("candidate_id")==clip.get("candidate_id")) and (asset is None or
                source==spans[-1]["source"]+spans[-1]["end"]-spans[-1]["start"]):
            spans[-1]["end"] = right
        else:
            spans.append({"start":left,"end":right,"asset":asset,"source":source,
                          **({"rate":rate,"source_frames":min(clip["out"]-source,(right-left)*rate)} if rate!=1 else {}),
                          **({"zoom":zoom} if zoom!=100 else {}),
                          **({"callout":callout} if callout else {}),
                          **({"caption":clip["caption"]} if clip and clip.get("caption") else {}),
                          **({"candidate_id":clip["candidate_id"]} if clip and clip.get("candidate_id") else {})})
    return spans,duration


def audible_clips(cut, audio_allowed, creator_takes=()):
    tracks = [track for track in cut["tracks"] if track["kind"]=="audio" and not track.get("muted")]
    solo = any(track.get("solo") for track in tracks)
    return [(track.get("gain_db",0), clip) for track in tracks if not solo or track.get("solo")
            for clip in track["clips"] if audio_allowed or clip["asset"] in creator_takes]


def source_path(asset):
    path = Path(asset["path"])
    if not path.is_file():
        raise ValueError("Missing source media: " + str(asset.get("name") or asset["id"]))
    return path


def _stamp(path):
    info = path.stat()
    return [info.st_size,info.st_mtime_ns]


def _video_args(path, source, length, size, fps):
    if path is None:
        return ["-f","lavfi","-i",f"color=c=black:s={size[0]}x{size[1]}:r={fps}"]
    return ["-ss",source/fps,"-t",length/fps+2/fps,"-i",path,"-map","0:v:0"]


def _audio_args(clips, paths, fps, duration):
    args,filters,streams = [],[],[]
    for i,(gain,clip) in enumerate(clips,1):
        length = (clip["out"]-clip["in"])/fps
        args += ["-ss",clip["in"]/fps,"-t",length,"-i",paths[clip["asset"]]]
        chain = [f"[{i}:a:0]aresample=48000","aformat=channel_layouts=stereo",
                 f"volume={gain}dB",f"atrim=duration={length:.8f}","asetpts=PTS-STARTPTS"]
        if clip.get("creator_voice"):
            chain.append("acompressor=threshold=0.12:ratio=2:attack=15:release=180:makeup=1.5")
        if clip.get("fade_in"):
            chain.append(f"afade=t=in:d={clip['fade_in']/fps:.8f}")
        if clip.get("fade_out"):
            fade = clip["fade_out"]/fps
            chain.append(f"afade=t=out:st={length-fade:.8f}:d={fade:.8f}")
        chain.append(f"adelay={round(48000*clip['at']/fps)}S:all=1[a{i}]")
        filters.append(",".join(chain))
        streams.append(f"[a{i}]")
    if not streams:
        return ["-f","lavfi","-i","anullsrc=r=48000:cl=stereo"],["-map","1:a:0"]
    filters.append("".join(streams)+f"amix=inputs={len(streams)}:normalize=0,"
                   f"apad,atrim=0:{duration:.8f},alimiter=limit=0.89:level=0:latency=1[mix]")
    return args,["-filter_complex",";".join(filters),"-map","[mix]"]


def render(cut, assets, folder, *, preview, audio_allowed, progress, stopped, music_project=None, creator_takes=(), record_music_usage=True):
    """Render a revision in a dedicated folder and publish only after technical QA."""
    cut_model.validate(cut,assets)
    spans,frames = picture_spans(cut)
    fps = cut["fps"]
    if not frames or not any(span["asset"] for span in spans):
        raise ValueError("Add a visible picture clip before rendering")
    clips = audible_clips(cut,audio_allowed,creator_takes)
    if len(clips)>AUDIO_LIMIT:
        raise ValueError(f"This render adapter supports up to {AUDIO_LIMIT} audible clips")
    ids = {span["asset"] for span in spans if span["asset"]} | {clip["asset"] for _,clip in clips}
    paths = {key:source_path(assets[key]) for key in ids}
    stamps = {key:_stamp(path) for key,path in paths.items()}
    duration = frames/fps
    size = ((540,960) if preview else (1080,1920)) if cut.get("portrait") else (PREVIEW_SIZE if preview else EXPORT_SIZE)
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="draft-work-",dir=folder) as work:
        temp = Path(work)
        pieces = []
        for i,span in enumerate(spans):
            n = span["end"]-span["start"]
            path = paths.get(span["asset"])
            piece = temp/f"picture-{i:04d}.mp4"
            args = _video_args(path,span["source"],span.get("source_frames",n),size,fps)
            video_filter = media._video_filter(*size,fps,extra=1/fps)
            if path is not None and cut.get("portrait") and cut.get("portrait_crop"):
                width,height = size
                video_filter = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                                f"crop={width}:{height},fps={fps},setsar=1,format=yuv420p,"
                                f"tpad=stop_mode=clone:stop_duration={1/fps:.5f}")
            if span.get("rate"):
                video_filter=f"setpts=(PTS-STARTPTS)/{span['rate']},"+video_filter
            if span.get("zoom"):
                width,height=size
                zoom=span["zoom"]
                video_filter+=f",scale={2*round(width*zoom/200)}:{2*round(height*zoom/200)},crop={width}:{height},setsar=1"
            if span.get("callout"):
                textfile=f"callout-{i:04d}.txt"
                (temp/textfile).write_text(span["callout"],encoding="utf8")
                video_filter+=(f",drawtext=textfile={textfile}:expansion=none:fontsize=h/36:fontcolor=white:"
                               "box=1:boxcolor=0x000000B8:boxborderw=12:x=(w-tw)/2:y=h/10:enable='lt(t,5)'")
            media.ffmpeg([*args,"-an","-vf",video_filter,"-frames:v",n,
                          "-c:v","libx264","-threads","2","-preset","ultrafast","-crf","23",piece],
                         piece,n/fps,lambda value,_:progress(.70*(i+value)/len(spans),"Rendering draft picture"),stopped,
                         working_directory=temp if span.get("callout") else None)
            pieces.append(piece)
        picture = temp/"picture.mp4"
        media._concat(pieces,picture,duration,lambda value,_:progress(.70+.05*value,"Joining picture"),stopped)
        audio,mapping = _audio_args(clips,paths,fps,duration)
        output = temp/"review.mp4"
        media.ffmpeg(["-i",picture,*audio,"-map","0:v:0",*mapping,"-c:v","copy","-c:a","aac","-b:a","160k",
                      "-t",duration,"-movflags","+faststart",output],output,duration,
                     lambda value,_:progress(.75+.15*value,"Mixing approved draft audio"),stopped)
        if music_project is not None:
            from . import music
            output = music.mix(music_project,output,lambda *_:progress(.91,"Ducking and mixing approved music"),
                               stopped,record_usage=record_music_usage and not preview)
            if not music_project.get("music_credit"):
                raise ValueError("No unchanged YouTube-approved music is available for this project")
        progress(.92,"Checking draft export")
        video_frames = core.run_capture([core.FFPROBE,"-v","error","-select_streams","v:0","-show_entries",
                                         "stream=nb_frames","-of","csv=p=0",output],timeout=30)
        if video_frames.returncode or video_frames.stdout.strip()!=str(frames):
            raise ValueError("Rendered picture frame count differs from the saved draft")
        report = media.verify_video(output,expected=size,expected_duration=duration,audio_expected=bool(clips or music_project))
        if (not report["full_decode_passed"] or abs(report["media"]["duration"]-duration)>max(1/fps,.06)
                or report["media"]["width"]!=size[0] or report["media"]["height"]!=size[1]
                or report["av_alignment"]["timing_warning"]):
            raise ValueError("Draft failed output duration, dimension, decode or A/V validation")
        if any(_stamp(path)!=stamps[key] for key,path in paths.items()):
            raise ValueError("A source changed during rendering")
        if stopped():
            raise media.Cancelled()
        final = folder/"review.mp4"
        os.replace(output,final)
        report.pop("path",None)
        report["audio_clips"] = len(clips)
        report["music_credit"] = music_project.get("music_credit") if music_project else None
        from . import draft_captions
        captions = draft_captions.tracks(cut,spans)
        if captions:
            for extension,text in zip(("vtt","srt"),captions):
                (folder/("captions."+extension)).write_text(text,encoding="utf8")
        report["captions"] = bool(captions)
        report["timeline_frames"] = frames
        core.atomic_json(folder/"qa.json",report)
    return report


def proxy(asset, folder, seconds, audio_allowed, progress, stopped):
    """Make a bounded, seekable source proxy. Export always uses the original."""
    source = source_path(asset)
    info = asset.get("media",{})
    length = info.get("duration",0)
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<=seconds<length:
        raise ValueError("Seek within the available source recording")
    start = int(seconds)//SOURCE_WINDOW*SOURCE_WINDOW
    duration = min(SOURCE_WINDOW,length-start)
    stamp = _stamp(source)
    identity = hashlib.sha256(repr((str(source),stamp,start,audio_allowed,"v1")).encode()).hexdigest()[:24]
    output = folder/(identity+".mp4")
    if not output.is_file():
        folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="source-work-",dir=folder) as work:
            temp = Path(work)/"source.mp4"
            if asset["kind"]=="audio":
                arguments = ["-f","lavfi","-i","color=c=0x141618:s=640x360:r=30","-ss",start,"-i",source,
                             "-map","0:v:0","-map","1:a:0" if audio_allowed else "1:a:0?"]
            else:
                arguments = ["-ss",start,"-i",source,"-map","0:v:0"]
                if audio_allowed:
                    arguments += ["-map","0:a:0?"]
            if not audio_allowed:
                arguments += ["-an"]
            media.ffmpeg([*arguments,"-t",duration,"-vf",media._video_filter(640,360,30),"-c:v","libx264",
                          "-preset","ultrafast","-threads","2","-c:a","aac","-movflags","+faststart",temp],
                         temp,duration,progress,stopped)
            if _stamp(source)!=stamp:
                raise ValueError("Source changed during proxy creation")
            os.replace(temp,output)
    return {"id":identity,"start":start,"duration":duration}


def waveform(path, start, duration):
    """Measure up to 120 real peak bins from a bounded decoded source window."""
    with tempfile.TemporaryDirectory(prefix="draft-waveform-") as work:
        output = Path(work)/"wave.wav"
        result = core.run_capture([core.FFMPEG,"-v","error","-ss",start,"-t",min(duration,SOURCE_WINDOW),
                                   "-i",path,"-vn","-ac",1,"-ar",4000,"-y",output],timeout=40)
        if result.returncode or not output.exists():
            return []
        with wave.open(str(output),"rb") as data:
            samples = array("h",data.readframes(data.getnframes()))
    chunk = max(1,math.ceil(len(samples)/120))
    return [round(max(map(abs,samples[i:i+chunk]))/32768,4) for i in range(0,len(samples),chunk)]
