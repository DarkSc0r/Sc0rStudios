"""Playback and export of reviewed draft frames using imported originals."""
from array import array
from collections import defaultdict
import hashlib
import math
import os
import re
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
        motion = bool(clip and (clip.get("animate_zoom") or clip.get("dip") or clip.get("dissolve")))
        if spans and not motion and not spans[-1].get("motion") and rate==1 and zoom==100 and not callout and not spans[-1].get("rate") and not spans[-1].get("zoom") and not spans[-1].get("callout") and asset==spans[-1]["asset"] and (clip is None or not clip.get("caption")) and (
                asset is None or not spans[-1].get("caption")) and (
                clip is None or spans[-1].get("candidate_id")==clip.get("candidate_id")) and (asset is None or
                source==spans[-1]["source"]+spans[-1]["end"]-spans[-1]["start"]):
            spans[-1]["end"] = right
        else:
            spans.append({"start":left,"end":right,"asset":asset,"source":source,
                          **({"rate":rate,"source_frames":min(clip["out"]-source,(right-left)*rate)} if rate!=1 else {}),
                          **({"zoom":zoom} if zoom!=100 else {}),
                          **({"motion":True,"animate_zoom":clip.get("animate_zoom"),"dip":clip.get("dip"),
                              "effect_at":left-clip["at"],"effect_length":cut_model._bounds(clip)[1]-clip["at"]}
                             if motion else {}),
                          **({"callout":callout} if callout else {}),
                          **({"dissolve":clip["dissolve"]} if clip and clip.get("dissolve") and left==clip["at"] else {}),
                          **({"caption":clip["caption"],"caption_style":clip.get("caption_style","sidecar"),
                              "caption_position":clip.get("caption_position","bottom")} if clip and clip.get("caption") else {}),
                          **({"candidate_id":clip["candidate_id"]} if clip and clip.get("candidate_id") else {})})
    return spans,duration


def dissolve_spans(spans, assets, fps):
    result = []
    for span in spans:
        count=span.get("dissolve",0)
        if count:
            prior=result[-1] if result else None
            if (not prior or not prior["asset"] or prior["end"]!=span["start"] or
                    prior.get("rate",1)!=1 or prior.get("motion") or prior.get("zoom") or prior.get("caption")
                    or prior.get("callout") or span.get("zoom") or count>=span["end"]-span["start"]):
                raise ValueError("A dissolve needs adjacent plain picture ranges and a full incoming handle")
            handle=prior["source"]+prior["end"]-prior["start"]
            if handle+count>cut_model.frame_count(assets[prior["asset"]]["media"]["duration"],fps):
                raise ValueError("The outgoing source needs more footage after its trimmed end")
            result.append({**span,"end":span["start"]+count,"blend_asset":prior["asset"],"blend_source":handle})
            result.append({**span,"start":span["start"]+count,"source":span["source"]+count,
                           "dissolve":0,"motion":False})
        else:
            result.append(span)
    return result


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


def _audio_args(clips, paths, fps, duration, roles=None, duck=True):
    args,filters,streams = [],[],[]
    roles = roles or {}
    voice, bed = [], []
    output_range=f"apad,atrim=duration={duration:.8f}"
    for i,(gain,clip) in enumerate(clips,1):
        source_length = (clip["out"]-clip["in"])/fps
        length = (cut_model._bounds(clip)[1]-clip["at"])/fps
        args += ["-ss",clip["in"]/fps,"-t",source_length,"-i",paths[clip["asset"]]]
        chain = [f"[{i}:a:{clip.get('stream',0)}]aresample=48000","aformat=channel_layouts=stereo",
                 f"volume={gain+clip.get('gain_db',0)}dB"]
        if clip.get("voice_tempo"):
            chain.extend([f"atempo={clip['voice_tempo']:.8f}","apad"])
        chain.extend([f"atrim=duration={length:.8f}","asetpts=PTS-STARTPTS"])
        if clip.get("creator_voice"):
            chain.append("acompressor=threshold=0.12:ratio=2:attack=15:release=180:makeup=1.5")
        if clip.get("fade_in"):
            chain.append(f"afade=t=in:d={clip['fade_in']/fps:.8f}")
        if clip.get("fade_out"):
            fade = clip["fade_out"]/fps
            chain.append(f"afade=t=out:st={length-fade:.8f}:d={fade:.8f}")
        chain.append(f"adelay={round(48000*clip['at']/fps)}S:all=1[a{i}]")
        filters.append(",".join(chain))
        label = f"[a{i}]"
        role = roles.get(clip["id"])
        if duck and role in {"microphone","narration"}:
            filters.append(f"{label}asplit=2[voice{i}][key{i}]")
            streams.append(f"[voice{i}]")
            voice.append(f"[key{i}]")
        elif duck and role=="music":
            bed.append(label)
        else:
            streams.append(label)
    if not clips:
        return ["-f","lavfi","-i","anullsrc=r=48000:cl=stereo"],["-map","1:a:0"]
    if bed and voice:
        filters.append("".join(bed)+f"amix=inputs={len(bed)}:normalize=0,{output_range}[bed]")
        filters.append("".join(voice)+f"amix=inputs={len(voice)}:normalize=0,{output_range}[key]")
        filters.append("[bed][key]sidechaincompress=threshold=0.03:ratio=7:attack=15:release=320[ducked]")
        streams.append("[ducked]")
    else:
        if voice:
            filters.append("".join(voice)+f"amix=inputs={len(voice)}:normalize=0,anullsink")
        streams.extend(bed)
    filters.append("".join(streams)+f"amix=inputs={len(streams)}:normalize=0,"
                   f"{output_range},alimiter=limit=0.89:level=0:latency=1[mix]")
    return args,["-filter_complex",";".join(filters),"-map","[mix]"]


def audio_measure(path):
    result = core.run_capture([core.FFMPEG,"-hide_banner","-nostats","-i",path,
                               "-map","0:a:0","-af","ebur128=peak=true","-f","null","-"],timeout=1800)
    loudness = re.findall(r"^\s*I:\s*(-?\d+(?:\.\d+)?) LUFS",result.stderr,re.MULTILINE)
    peak = re.findall(r"^\s*Peak:\s*(-?\d+(?:\.\d+)?) dBFS",result.stderr,re.MULTILINE)
    lufs = float(loudness[-1]) if loudness and not result.returncode else None
    dbtp = float(peak[-1]) if peak and not result.returncode else None
    warning = "near full scale" if (dbtp is not None and dbtp >= -0.5) else None
    return {"integrated_lufs":lufs if lufs is not None and lufs>-69.9 else None,
            "true_peak_dbtp":dbtp, "warning": warning}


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
    picture_spans_for_render = dissolve_spans(spans,assets,fps)
    ids = ({span["asset"] for span in spans if span["asset"]} | {clip["asset"] for _,clip in clips}
           | {span["blend_asset"] for span in picture_spans_for_render if "blend_asset" in span})
    paths = {key:source_path(assets[key]) for key in ids}
    stamps = {key:_stamp(path) for key,path in paths.items()}
    duration = frames/fps
    size = ((540,960) if preview else (1080,1920)) if cut.get("portrait") else (PREVIEW_SIZE if preview else EXPORT_SIZE)
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="draft-work-",dir=folder) as work:
        temp = Path(work)
        pieces = []
        for i,span in enumerate(picture_spans_for_render):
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
                if span.get("animate_zoom"):
                    slope = (zoom/100-1)/max(1,span["effect_length"]-1)
                    video_filter+=(f",zoompan=z='1+({span['effect_at']}+on)*{slope:.8f}':"
                                   f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={width}x{height}:fps={fps}")
                else:
                    video_filter+=f",scale={2*round(width*zoom/200)}:{2*round(height*zoom/200)},crop={width}:{height},setsar=1"
            if span.get("dip"):
                count = min(fps//4,span["effect_length"]//3,n)
                if count and span["effect_at"]==0:
                    video_filter+=f",fade=t=in:s=0:n={count}"
                if count and span["effect_at"]+n==span["effect_length"]:
                    video_filter+=f",fade=t=out:s={n-count}:n={count}"
            if span.get("callout"):
                textfile=f"callout-{i:04d}.txt"
                (temp/textfile).write_text(span["callout"],encoding="utf8")
                video_filter+=(f",drawtext=textfile={textfile}:expansion=none:fontsize=h/36:fontcolor=white:"
                               "box=1:boxcolor=0x000000B8:boxborderw=12:x=(w-tw)/2:y=h/10:enable='lt(t,5)'")
            caption = span.get("caption")
            burned = caption and span["caption_style"]!="sidecar"
            if burned:
                textfile=f"caption-{i:04d}.txt"
                (temp/textfile).write_text(caption,encoding="utf8")
                color = "0xFF9000" if span["caption_style"]=="amber" else "0xFFF4DC"
                y = "h/12" if span["caption_position"]=="top" else "h-th-h/12"
                video_filter+=(f",drawtext=textfile={textfile}:expansion=none:fontsize=h/34:fontcolor={color}:"
                               f"box=1:boxcolor=0x000000B8:boxborderw=8:x=(w-tw)/2:y={y}:enable='lt(t,6)'")
            if "blend_asset" in span:
                outgoing = paths[span["blend_asset"]]
                plain = media._video_filter(*size,fps,extra=1/fps)
                args = args[:-2]+_video_args(outgoing,span["blend_source"],n,size,fps)[:-2]
                curve=f"min(1,(N-1)/{max(n-1,1)})"
                graph=(f"[1:v]{plain},setpts=PTS-STARTPTS[a];[0:v]{video_filter},setpts=PTS-STARTPTS[b];"
                       f"[a][b]blend=all_expr='A*(1-{curve})+B*{curve}':shortest=1[v]")
                filters = ["-filter_complex_threads","1","-filter_complex",graph,"-map","[v]"]
            else:
                filters = ["-vf",video_filter]
            media.ffmpeg([*args,"-an",*filters,"-frames:v",n,
                          "-c:v","libx264","-threads","2","-preset","ultrafast","-crf","23",piece],
                         piece,n/fps,lambda value,_:progress(.70*(i+value)/len(picture_spans_for_render),"Rendering draft picture"),stopped,
                         working_directory=temp if span.get("callout") or burned else None)
            pieces.append(piece)
        picture = temp/"picture.mp4"
        media._concat(pieces,picture,duration,lambda value,_:progress(.70+.05*value,"Joining picture"),stopped)
        roles = {clip["id"]:track.get("role","mixed") for track in cut["tracks"] for clip in track["clips"]}
        audio,mapping = _audio_args(clips,paths,fps,duration,roles,cut.get("duck_music",True))
        output = temp/"review.mp4"
        media.ffmpeg(["-i",picture,*audio,"-map","0:v:0",*mapping,"-c:v","copy","-c:a","aac","-b:a","160k",
                      "-t",duration,"-movflags","+faststart",output],output,duration,
                     lambda value,_:progress(.75+.15*value,"Mixing approved draft audio"),stopped)
        if music_project is not None:
            from . import music
            key = None
            commentary = [(gain,clip) for gain,clip in clips if roles.get(clip["id"]) in {"microphone","narration"}]
            music_project["_workspace_music_start"] = cut.get("music_start",0)
            music_project["_workspace_music_end"] = cut.get("music_end")
            music_project["_workspace_duck"] = cut.get("duck_music",True)
            if commentary and music_project["_workspace_duck"]:
                key = temp/"commentary-key.wav"
                inputs,mapping = _audio_args(commentary,paths,fps,duration)
                media.ffmpeg(["-i",picture,*inputs,*mapping,"-vn","-c:a","pcm_s16le","-t",duration,key],
                             key,duration,lambda *_:progress(.90,"Preparing commentary sidechain"),stopped)
            output = music.mix(music_project,output,lambda *_:progress(.91,"Ducking and mixing approved music"),
                               stopped,record_usage=record_music_usage and not preview,voice_key=key)
            if not music_project.get("music_credit"):
                raise ValueError("No unchanged YouTube-approved music is available for this project")
        target = cut.get("normalize_lufs")
        gain = cut.get("master_gain_db",0)
        if target is not None:
            prior = audio_measure(output)["integrated_lufs"]
            if prior is not None:
                gain += max(-24,min(24,target-prior))
        if gain:
            mastered = temp/"mastered.mp4"
            media.ffmpeg(["-i",output,"-map","0:v:0","-map","0:a:0","-c:v","copy","-c:a","aac",
                          "-b:a","192k","-af",f"volume={gain}dB,alimiter=limit=0.89:level=0:latency=1",
                          "-t",duration,"-movflags","+faststart",mastered],mastered,duration,
                         lambda *_:progress(.91,"Applying master gain"),stopped)
            output = mastered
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
        report["audio_mix"] = {**audio_measure(final),"normalization_target_lufs":target,
                               "applied_master_gain_db":round(gain,2),
                               "commentary_bus":any(roles.get(clip["id"]) in {"microphone","narration"}
                                                     for _,clip in clips)}
        peak = report["audio_mix"]["true_peak_dbtp"]
        if peak is not None and peak>=0:
            report["technical_warnings"].append("Measured true peak reaches or exceeds digital full scale")
        elif report["audio_mix"]["warning"]:
            report["technical_warnings"].append("Measured true peak is near digital full scale")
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


def proxy(asset, folder, seconds, audio_allowed, progress, stopped, *, stream=0):
    """Make a bounded, seekable source proxy. Export always uses the original."""
    source = source_path(asset)
    info = asset.get("media",{})
    length = info.get("duration",0)
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 0<=seconds<length:
        raise ValueError("Seek within the available source recording")
    start = int(seconds)//SOURCE_WINDOW*SOURCE_WINDOW
    duration = min(SOURCE_WINDOW,length-start)
    stamp = _stamp(source)
    identity = hashlib.sha256(repr((str(source),stamp,start,audio_allowed,stream,"v2")).encode()).hexdigest()[:24]
    output = folder/(identity+".mp4")
    if not output.is_file():
        folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="source-work-",dir=folder) as work:
            temp = Path(work)/"source.mp4"
            if asset["kind"]=="audio":
                arguments = ["-f","lavfi","-i","color=c=0x141618:s=640x360:r=30","-ss",start,"-i",source,
                             "-map","0:v:0","-map",f"1:a:{stream}" if audio_allowed else f"1:a:{stream}?"]
            else:
                arguments = ["-ss",start,"-i",source,"-map","0:v:0"]
                if audio_allowed:
                    arguments += ["-map",f"0:a:{stream}?"]
            if not audio_allowed:
                arguments += ["-an"]
            media.ffmpeg([*arguments,"-t",duration,"-vf",media._video_filter(640,360,30),"-c:v","libx264",
                          "-preset","ultrafast","-threads","2","-c:a","aac","-movflags","+faststart",temp],
                         temp,duration,progress,stopped)
            if _stamp(source)!=stamp:
                raise ValueError("Source changed during proxy creation")
            os.replace(temp,output)
    return {"id":identity,"start":start,"duration":duration}


def waveform(path, start, duration, *, stream=0):
    """Measure up to 120 real peak bins from a bounded decoded source window."""
    with tempfile.TemporaryDirectory(prefix="draft-waveform-") as work:
        output = Path(work)/"wave.wav"
        result = core.run_capture([core.FFMPEG,"-v","error","-ss",start,"-t",min(duration,SOURCE_WINDOW),
                                   "-i",path,"-map",f"0:a:{stream}","-vn","-ac",1,"-ar",4000,"-y",output],timeout=40)
        if result.returncode or not output.exists():
            return []
        with wave.open(str(output),"rb") as data:
            samples = array("h",data.readframes(data.getnframes()))
    chunk = max(1,math.ceil(len(samples)/120))
    return [round(max(map(abs,samples[i:i+chunk]))/32768,4) for i in range(0,len(samples),chunk)]
