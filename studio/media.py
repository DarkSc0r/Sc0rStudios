from __future__ import annotations

import json
import math
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import core

Progress = Callable[[float, str], None]


class Cancelled(Exception):
    pass


def _font(size: int, bold: bool = True):
    fonts = Path(os.environ.get("WINDIR", "")) / "Fonts"
    options = [fonts / name for name in (("impact.ttf", "arialbd.ttf") if bold else ("arial.ttf",))]
    for path in options:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fitted_text(draw, words: str, max_width: int, max_height: int,
                 max_size: int, wrap: bool = False):
    for size in range(max_size, 27, -2):
        font = _font(size)
        if wrap:
            lines = []
            line = ""
            for word in words.split():
                trial = (line + " " + word).strip()
                if line and draw.textlength(trial, font=font) > max_width:
                    lines.append(line)
                    line = word
                else:
                    line = trial
            if line:
                lines.append(line)
            rendered = "\n".join(lines)
        else:
            rendered = words
        box = draw.multiline_textbbox((0, 0), rendered, font=font, spacing=8)
        if box[2] - box[0] <= max_width and box[3] - box[1] <= max_height:
            return rendered, font
    return rendered, font


def encode_settings() -> tuple[str, list[str]]:
    config = core.settings()
    mode = config.get("mode", "balanced")
    tested = core.read_json(core.DATA / "amf-test.json", {})
    amf = tested.get("passed") and mode != "low_resource"
    if config.get("hardware_encoder") == "cpu":
        amf = False
    if config.get("hardware_encoder") == "amf" and tested.get("passed"):
        amf = True
    if amf:
        from . import resources
        occupied_vram = resources.vram_usage().get("used_gb")
        if occupied_vram is None or occupied_vram < 12:
            qp_i, qp_p = ("19", "21") if mode == "high_quality" else ("22", "24")
            return "h264_amf", ["-quality", "balanced", "-rc", "cqp", "-qp_i", qp_i, "-qp_p", qp_p]
    preset = "ultrafast" if mode == "low_resource" else "veryfast"
    crf = "25" if mode in {"fast", "low_resource"} else "18" if mode == "high_quality" else "21"
    return "libx264", ["-preset", preset, "-crf", crf,
                       "-threads", str(2 if mode == "low_resource" else core.settings().get("cpu_threads", 4))]


def render_key(output: Path, inputs: list) -> tuple[Path, bool]:
    sidecar = output.with_suffix(".render.json")
    return sidecar, output.is_file() and core.read_json(sidecar) == inputs


def ffmpeg(args: list[str], output: Path, duration: float, progress: Progress,
           should_cancel: Callable[[], bool], *, _fallback: bool = False, working_directory: Path | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    log = output.with_suffix(output.suffix + ".log")
    cfg = core.settings()
    threads = 2 if cfg.get("mode") == "low_resource" else int(cfg.get("cpu_threads", 4))
    command = [str(core.FFMPEG), "-hide_banner", "-nostats", "-y", "-progress", "pipe:1",
               "-filter_threads", str(threads), "-filter_complex_threads", str(threads), *map(str, args)]
    flags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if os.name == "nt" else 0
    with log.open("a" if _fallback else "w", encoding="utf-8") as err:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=err,
                                text=True, encoding="utf-8", errors="replace", creationflags=flags, cwd=working_directory)
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                if should_cancel():
                    proc.terminate()
                    raise Cancelled()
                if line.startswith("out_time_ms="):
                    try:
                        fraction = min(0.99, int(line.split("=", 1)[1]) / (duration * 1_000_000))
                        progress(fraction, "Encoding")
                    except (ValueError, ZeroDivisionError):
                        pass
            code = proc.wait()
            if should_cancel():
                raise Cancelled()
            if not code:
                progress(1.0, "Encoded")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            proc.stdout.close()
    if code:
        details = log.read_text(encoding="utf-8", errors="replace")[-2000:]
        if not _fallback and "h264_amf" in args and "amf" in details.casefold():
            codec_index = args.index("h264_amf")
            tail = codec_index + 1
            while tail < len(args) and args[tail] in {"-quality", "-rc", "-qp_i", "-qp_p"}:
                tail += 2
            cpu = [*args[:codec_index], "libx264", "-preset", "veryfast", "-crf", "21",
                   "-threads", str(threads), *args[tail:]]
            progress(0, "AMD encoding unavailable. Retrying with CPU encoding")
            ffmpeg(cpu, output, duration, progress, should_cancel, _fallback=True, working_directory=working_directory)
            return
        raise RuntimeError("FFmpeg failed: " + details[-1000:])


def frame(source: Path, second: float, output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_name(output.stem + ".partial" + output.suffix)
    result = core.run_capture([core.FFMPEG, "-hide_banner", "-loglevel", "error",
                               "-ss", max(0, second), "-i", source,
                               "-frames:v", "1", "-q:v", "3", "-y", temp], timeout=90)
    if result.returncode or not temp.exists():
        raise RuntimeError("Could not extract preview frame: " + result.stderr[-500:])
    os.replace(temp, output)
    return output


def output_format(data: dict) -> tuple[int, int, int]:
    videos = [a["media"] for a in data["assets"] if a["kind"] == "video"]
    if not videos:
        raise ValueError("Import a video recording first")
    width, height = (1920, 1080) if any(v["width"] >= 1920 and v["height"] >= 1080 for v in videos) else (1280, 720)
    fps = 60 if any(v["fps"] >= 50 for v in videos) else 30
    return width, height, fps


def _video_filter(width: int, height: int, fps: int, extra: float = 0) -> str:
    filters = [f"scale={width}:{height}:force_original_aspect_ratio=decrease",
               f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x303030",
               f"fps={fps}", "setsar=1", "format=yuv420p"]
    if extra > 0:
        filters.append(f"tpad=stop_mode=clone:stop_duration={extra:.3f}")
    return ",".join(filters)


def _concat(files: list[Path], output: Path, duration: float, progress: Progress,
            should_cancel: Callable[[], bool]) -> None:
    listing = output.parent / "concat.txt"
    listing.write_text("".join("file '" + p.resolve().as_posix().replace("'", "'\\''") + "'\n"
                               for p in files), encoding="utf-8")
    temp = output.with_name(output.stem + ".partial" + output.suffix)
    ffmpeg(["-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", temp],
           temp, duration, progress, should_cancel)
    os.replace(temp, output)


def rough_cut(data: dict, plan: dict, progress: Progress,
              should_cancel: Callable[[], bool]) -> Path:
    folder = core.project_path(data["id"]) / "Rough"
    clips = folder / "segments"
    clips.mkdir(exist_ok=True)
    assets = {a["id"]: a for a in data["assets"]}
    outputs = []
    total = len(plan["segments"])
    if not total:
        raise ValueError("No footage candidates found")
    for index, seg in enumerate(plan["segments"]):
        if should_cancel():
            raise Cancelled()
        source = assets[seg["asset_id"]]
        duration = seg["end"] - seg["start"]
        output = clips / f"segment-{index+1:03d}.mp4"
        temp = clips / f"segment-{index+1:03d}.partial.mp4"
        cfg=core.settings()
        approved_audio=cfg.get("use_source_audio") and cfg.get("source_audio_rights_confirmed")
        audio=gameplay_audio(data,source,seg["start"],duration) if approved_audio else None
        signature = [source["fingerprint"], seg["start"], duration, audio_signature(audio), "rough-v3"]
        sidecar, cached = render_key(output, signature)
        if not cached:
            args = ["-ss", seg["start"], "-t", duration, "-i", source["path"]]
            track="0:a:0"
            if not audio:
                args += ["-f", "lavfi", "-t", duration, "-i",
                         "anullsrc=channel_layout=stereo:sample_rate=48000"]
                track="1:a:0"
            elif audio[0]["id"]!=source["id"]:
                args += ["-ss",audio[1],"-t",duration,"-i",audio[0]["path"]]
                track="1:a:0"
            args += ["-map", "0:v:0", "-map", track,
                     "-af", f"aresample=48000:async=1:first_pts=0,apad=whole_dur={duration:.4f}",
                     "-vf", _video_filter(640, 360, 30), "-c:v", "libx264",
                     "-preset", "ultrafast", "-crf", "28", "-threads", "2",
                     "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
                     "-t", duration, temp]
            ffmpeg(args, temp, duration,
                   lambda value, label: progress((index + value) / (total + 1), label),
                   should_cancel)
            os.replace(temp, output)
            core.atomic_json(sidecar, signature)
        outputs.append(output)
        progress((index + 1) / (total + 1), f"Prepared clip {index+1} of {total}")
    result = folder / "rough-preview.mp4"
    signature = [[file.name, file.stat().st_mtime_ns] for file in outputs]
    sidecar, cached = render_key(result, signature)
    if not cached:
        _concat(outputs, result, plan["duration"],
                lambda value, label: progress((total + value) / (total + 1), label),
                should_cancel)
        core.atomic_json(sidecar, signature)
    return result


def voice_file(data: dict, block: dict) -> Path | None:
    value = block.get("recording")
    if not value:
        return None
    path = Path(value).resolve()
    allowed = (core.project_path(data["id"]) / "Voiceovers").resolve()
    if not path.is_relative_to(allowed) or not path.exists():
        return None
    return path


def gameplay_audio(data: dict, source: dict, start: float, duration: float):
    """Choose a fully covering, explicitly identified gameplay stem, or the source track."""
    links = data.get("audio_sync", {})
    matches = []
    for asset in data["assets"]:
        if (asset["kind"] != "audio" or asset.get("role") != "game_audio"
                or not asset.get("media", {}).get("audio_streams")):
            continue
        offset = core.recording_offset(asset, source)
        if offset is None:
            continue
        link = links.get(asset["id"] + ":" + source["id"], {})
        if link.get("timestamp_offset") == offset:
            offset = link["offset"]
        stem_start = start - offset
        if 0 <= stem_start and stem_start + duration <= asset["media"]["duration"]:
            matches.append((asset, stem_start))
    if len(matches) == 1:
        return matches[0]
    if not matches and source["media"].get("audio_streams"):
        return source, start
    return None


def audio_signature(audio):
    if audio:
        asset, start = audio
        return [asset["fingerprint"], asset.get("file_stamp"), start]
    return None


def final_cut(data: dict, plan: dict, progress: Progress,
              should_cancel: Callable[[], bool]) -> Path:
    blocks = [block for block in data.get("voice_blocks", []) if "segment_index" in block]
    if len(blocks) != len(plan["segments"]) or any(voice_file(data, b) is None for b in blocks):
        raise ValueError("Record or import every voiceover block in the single Voiceover Studio session")
    folder = core.project_path(data["id"]) / "Final"
    clips = folder / "segments"
    clips.mkdir(exist_ok=True)
    assets = {a["id"]: a for a in data["assets"]}
    width, height, fps = output_format(data)
    codec, options = encode_settings()
    source_audio = bool(core.settings().get("use_source_audio") and
                        core.settings().get("source_audio_rights_confirmed"))
    from . import editorial
    outputs = []
    used_broll = []
    total = len(plan["segments"])
    for index, (seg, block) in enumerate(zip(plan["segments"], blocks)):
        if should_cancel():
            raise Cancelled()
        source = assets[seg["asset_id"]]
        narration = voice_file(data, block)
        assert narration is not None
        original_duration = seg["end"] - seg["start"]
        voice_duration = core.probe(narration)["duration"]
        if (not source_audio and any("Sparse sample" in str(item)
                                     for item in seg.get("evidence", []))):
            original_duration = min(original_duration, max(3.0, voice_duration + 1.8))
        available_tail = max(0.0, source["media"]["duration"] - seg["end"])
        if voice_duration + 0.4 > original_duration and available_tail:
            original_duration += min(available_tail, voice_duration + 0.4 - original_duration)
        target = max(original_duration, voice_duration + 0.4)
        extra = max(0.0, target - original_duration)
        broll = editorial.archive_clip(data, seg, extra, used_broll) if extra > 1 else None
        if extra > 1 and not broll:
            raise ValueError(f"Voiceover block {index+1} is longer than its available footage; record a shorter take")
        if broll:
            used_broll.append(broll)
        output = clips / f"segment-{index+1:03d}.mp4"
        temp = clips / f"segment-{index+1:03d}.partial.mp4"
        audio = gameplay_audio(data, source, seg["start"], original_duration) if source_audio else None
        signature = [source["fingerprint"], seg["start"], original_duration,
                     core.fingerprint(narration), codec, options, width, height, fps,
                     audio_signature(audio), broll, "final-v4"]
        sidecar, cached = render_key(output, signature)
        if not cached:
            vf = _video_filter(width, height, fps, extra)
            args = ["-ss", seg["start"], "-t", original_duration, "-i", source["path"],
                    "-i", narration]
            game_track = "0:a:0"
            archive_input = 2
            if audio and audio[0]["id"] != source["id"]:
                args += ["-ss", audio[1], "-t", original_duration, "-i", audio[0]["path"]]
                game_track = "2:a:0"
                archive_input = 3
            if audio:
                af = (f"[{game_track}]volume=0.16,apad=whole_dur={target:.3f}[g];"
                      f"[1:a:0]loudnorm=I=-16:TP=-2:LRA=11,apad=whole_dur={target:.3f}[v];"
                      "[g][v]amix=inputs=2:duration=longest,alimiter=limit=0.92[a]")
            else:
                af = (f"[1:a:0]loudnorm=I=-16:TP=-2:LRA=11,"
                      f"apad=whole_dur={target:.3f},alimiter=limit=0.92[a]")
            if broll:
                banner = clips / "earlier-footage.png"
                if not banner.exists():
                    image = Image.new("RGBA", (280, 48), "#303030")
                    ImageDraw.Draw(image).text((12, 8), "EARLIER FOOTAGE", font=_font(26), fill="#fff4dc")
                    image.save(banner)
                args += ["-ss", broll["start"], "-t", extra, "-i", broll["source_path"], "-i", banner]
                normal = _video_filter(width, height, fps)
                af += (f";[0:v]{normal},setpts=PTS-STARTPTS[main];"
                       f"[{archive_input}:v]{normal},setpts=PTS-STARTPTS[earlier];"
                       f"[earlier][{archive_input + 1}:v]overlay=32:32:eof_action=repeat[archive];"
                       "[main][archive]concat=n=2:v=1:a=0[picture]")
                args += ["-filter_complex", af, "-map", "[picture]", "-map", "[a]"]
            else:
                args += ["-filter_complex", af, "-map", "0:v:0", "-map", "[a]", "-vf", vf]
            args += ["-c:v", codec, *options,
                     "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                     "-t", target, temp]
            ffmpeg(args, temp, target,
                   lambda value, label: progress((index + value) / (total + 1), label),
                   should_cancel)
            os.replace(temp, output)
            core.atomic_json(sidecar, signature)
        outputs.append(output)
        progress((index + 1) / (total + 1), f"Mixed segment {index+1} of {total}")
    result = folder / "episode-review.mp4"
    signature = [[file.name, file.stat().st_mtime_ns] for file in outputs]
    sidecar, cached = render_key(result, signature)
    if not cached:
        duration = sum(core.probe(p)["duration"] for p in outputs)
        _concat(outputs, result, duration,
                lambda value, label: progress((total + value) / (total + 1), label),
                should_cancel)
        core.atomic_json(sidecar, signature)
    data["broll_usage"] = used_broll
    return result


def make_thumbnails(data: dict, plan: dict) -> list[dict]:
    root = core.project_path(data["id"])
    folder = root / "Thumbnails"
    source_dir = folder / "Sources"
    source_dir.mkdir(exist_ok=True)
    selected = plan.get("segments", [])
    if not selected:
        return []
    choices = [selected[0], selected[len(selected) // 2], selected[-1]]
    title = data["title"].split("â€”")[0].split("|")[0].strip()
    words = title.upper().split()
    default_words = core.accepted_preferences(data["series_id"])["learned_thumbnail_words"]
    max_words = int(data.get("thumbnail_max_words", default_words))
    display = " ".join(words[:max_words]) if words else "EPISODE"
    results = []
    for index, seg in enumerate(choices):
        source = Path(seg["source_path"])
        second = seg["start"] + (seg["end"] - seg["start"]) * data.get("thumbnail_frame_fraction", 0.5)
        still = frame(source, second,
                      source_dir / f"frame-{index+1}.jpg")
        image = Image.open(still).convert("RGB")
        image = ImageOps.fit(image, (1280, 720), method=Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (1280, 720), "#303030")
        draw = ImageDraw.Draw(canvas)
        if index == 0:
            canvas.paste(image, (0, 0))
            draw.rectangle((0, 475, 1280, 720), fill=(34, 34, 34))
            fitted, font = _fitted_text(draw, display, 1180, 155, 94)
            draw.text((48, 515), fitted, font=font, fill="#fff4dc",
                      stroke_width=2, stroke_fill="#303030")
        elif index == 1:
            canvas.paste(image.crop((400, 0, 1280, 720)).resize((880, 720)), (400, 0))
            draw.polygon([(0, 0), (550, 0), (420, 720), (0, 720)], fill="#fff4dc")
            fitted, font = _fitted_text(draw, display, 345, 440, 85, wrap=True)
            draw.multiline_text((42, 180), fitted,
                                font=font, fill="#303030", spacing=8)
        else:
            canvas.paste(image, (0, 0))
            draw.rectangle((760, 0, 1280, 720), fill="#303030")
            fitted, font = _fitted_text(draw, display, 440, 450, 82, wrap=True)
            draw.multiline_text((800, 180), fitted,
                                font=font, fill="#fff4dc", spacing=8)
        draw.rectangle((0, 704, 1280, 720), fill="#ff9000")
        draw.rectangle((40, 42, 200, 100), fill="#ff9000")
        draw.text((56, 56), "DARK SC0R", font=_font(23, False), fill="#303030")
        png = folder / f"option-{index+1}.png"
        canvas.save(png, optimize=True)
        source_json = folder / f"option-{index+1}.json"
        core.atomic_json(source_json, {
            "template": index + 1, "source_frame": str(still),
            "source_file": str(source), "source_time": second,
            "title_text": display, "size": [1280, 720],
            "colors": {"charcoal": "#303030", "cream": "#FFF4DC",
                       "orange": "#FF9000", "cyan": "#05B1CE"}})
        results.append({"png": str(png), "editable_source": str(source_json),
                        "frame": str(still)})
    return results


def short_candidates(candidates: list[dict], data=None) -> list[dict]:
    assets = {asset["id"]:asset for asset in data["assets"]} if data else {}
    selected = []
    valid = []
    for clip in candidates:
        if data and clip.get("asset_id") not in assets:
            continue
        score, start, end = (clip.get(key) for key in ("score", "start", "end"))
        if (clip.get("format") == "short" and all(type(value) in (int, float) and math.isfinite(value)
                                                  for value in (score, start, end))
                and score >= .7 and start >= 0 and end - start >= 3
                and (not clip.get("requires_visual_review") or clip.get("marker") or clip.get("corroborated")
                     or clip.get("visual_context"))):
            valid.append(clip)
    visual_events = set()
    for clip in sorted(valid,key=lambda item:(-item["score"],not bool(item.get("marker")),
                        not 12 <= item["end"]-item["start"] <= 35)):
        subject = clip.get("visual_subject") or clip.get("label", "")
        identity = (clip.get("event_kind"), " ".join(subject.casefold().split()))
        if clip.get("corroborated") and identity in visual_events:
            continue
        if any(core.overlapping_candidates(clip, old, assets) or (clip["asset_id"]==old["asset_id"]
               and subject and subject.casefold()==(old.get("visual_subject") or old.get("label") or "").casefold()
               and abs((clip["start"]+clip["end"])-(old["start"]+old["end"]))<120)
               for old in selected):
            continue
        if clip.get("visual_context") and any(old.get("visual_context") for old in selected):
            continue
        selected.append(clip)
        if clip.get("corroborated") and identity[1]:
            visual_events.add(identity)
    return selected[:5]


def short_picture(data: dict, source: dict, start: float, duration: float) -> tuple[dict, float]:
    matches = []
    for asset in data["assets"]:
        if asset.get("role") != "vertical":
            continue
        offset = core.recording_offset(source, asset)
        if offset is None:
            continue
        link = data.get("audio_sync", {}).get(asset["id"] + ":" + source["id"])
        if link and link.get("timestamp_offset", -offset) == -offset:
            offset = -link["offset"]
        if 0 <= start + offset and start + offset + duration <= asset["media"]["duration"]:
            matches.append((asset, start + offset))
    return matches[0] if len(matches) == 1 else (source, start)


def trim_silent_vertical(path, duration, marker_time, progress, stopped):
    """Repair a silent portrait draft before music, narration, or captions are attached."""
    from . import edit_quality
    active=path.with_name(path.stem+"-active.mp4")
    stalls=edit_quality.source_freezes(path,0,duration,path.parent/"Quality",stopped,portrait=True)
    parts=edit_quality.active_parts(0,duration,stalls,marker_time,minimum=2.7)
    seconds=sum(end-start for start,end in parts)
    if parts==[(0,duration)] or seconds<8 or len(parts)>4:
        return path,duration,()
    signature=[core.fingerprint(path),parts,"portrait-active-v1"]
    sidecar,cached=render_key(active,signature)
    if not cached:
        if len(parts)==1:
            labels=["0:v"]
            filters=[]
        else:
            labels=[f"input{index}" for index in range(len(parts))]
            outputs="".join(f"[{name}]" for name in labels)
            filters=[f"[0:v]split={len(labels)}{outputs}"]
        filters.extend(f"[{label}]trim=start={start:.4f}:end={end:.4f},setpts=PTS-STARTPTS[part{index}]"
                       for index,(label,(start,end)) in enumerate(zip(labels,parts)))
        selection="".join(f"[part{index}]" for index in range(len(parts)))
        filters.append(f"{selection}concat=n={len(parts)}:v=1:a=0[v]")
        codec,options=encode_settings()
        temporary=active.with_suffix(".partial.mp4")
        ffmpeg(["-i",path,"-f","lavfi","-t",seconds,"-i","anullsrc=channel_layout=stereo:sample_rate=48000",
                "-filter_complex",";".join(filters),"-map","[v]","-map","1:a:0","-c:v",codec,*options,
                "-c:a","aac","-t",seconds,temporary],temporary,seconds,progress,stopped)
        os.replace(temporary,active)
        core.atomic_json(sidecar,signature)
    return active,seconds,parts


def short_covers(data: dict, candidates: list[dict], progress=lambda *_: None,
                 should_cancel=lambda: False) -> list[dict]:
    selected = short_candidates(candidates, data)
    if not selected:
        return []
    root = core.project_path(data["id"]) / "Shorts"
    by_id = {a["id"]: a for a in data["assets"]}
    results = []
    for index, c in enumerate(selected):
        if should_cancel():
            raise Cancelled()
        source = by_id[c["asset_id"]]
        duration = min(45.0, c["end"] - c["start"])
        block = next((block for block in data.get("voice_blocks", [])
                      if block.get("candidate_id") == c["id"]), {})
        narration = voice_file(data, block)
        cfg = core.settings()
        source_audio = cfg.get("use_source_audio") and cfg.get("source_audio_rights_confirmed")
        if narration:
            spoken_seconds = core.probe(narration)["duration"]
            if spoken_seconds + 0.1 > duration:
                duration = min(45.0, source["media"]["duration"] - c["start"], spoken_seconds + 0.3)
            if spoken_seconds > duration + 0.05:
                raise ValueError(f"Short {index+1} needs a shorter narration take")
        audio = gameplay_audio(data, source, c["start"], duration) if source_audio and not narration else None
        picture, picture_start = short_picture(data, source, c["start"], duration)
        native = picture.get("role") == "vertical"
        marker_title = re.sub(r"^(?:potential short|short)(?:\s*[-â€“:]\s*)?", "",
                              c["label"], flags=re.IGNORECASE).strip()
        if marker_title.lower() in {"spoken moment", ""}:
            marker_title = data["title"]
        title = marker_title.upper()[:65]
        bg = Image.new("RGB", (1080, 1920), "#303030")
        draw = ImageDraw.Draw(bg)
        draw.rectangle((0, 0, 1080, 14), fill="#ff9000")
        heading, font = _fitted_text(draw, title, 940, 150, 65, wrap=True)
        draw.multiline_text((60, 125), heading, font=font, fill="#fff4dc", spacing=8)
        draw.rectangle((60, 356, 1020, 368), fill="#05b1ce")
        draw.text((60, 1655), "DARK SC0R", font=_font(36, False), fill="#fff4dc")
        draw.rectangle((0, 1908, 1080, 1920), fill="#ff9000")
        background = root / f"short-{index+1}-background.png"
        bg.save(background)
        output = root / f"short-{index+1}.mp4"
        temp = root / f"short-{index+1}.partial.mp4"
        signature = [source["fingerprint"], c["start"], picture["fingerprint"], picture_start, duration,
                     core.fingerprint(narration) if narration else None, audio_signature(audio), title, "short-v4"]
        sidecar, cached = render_key(output, signature)
        if not cached:
            vf = ("[0:v]scale=1080:1080:force_original_aspect_ratio=decrease,"
                  "pad=1080:1080:(ow-iw)/2:(oh-ih)/2:color=0x303030[game];"
                  "[1:v][game]overlay=0:420,format=yuv420p[v]")
            args = ["-ss", picture_start, "-t", duration, "-i", picture["path"]]
            if native:
                vf = "[0:v]" + _video_filter(1080, 1920, 30) + "[v]"
            else:
                args += ["-loop", "1", "-i", background]
            next_input = 1 if native else 2
            if narration:
                args += ["-i", narration]
                audio_map = f"{next_input}:a:0"
            elif audio:
                audio_asset, audio_start = audio
                if picture["id"] == audio_asset["id"] and picture_start == audio_start:
                    audio_map = "0:a:0"
                else:
                    args += ["-ss", audio_start, "-t", duration, "-i", audio_asset["path"]]
                    audio_map = f"{next_input}:a:0"
            else:
                args += ["-f", "lavfi", "-t", duration, "-i",
                         "anullsrc=channel_layout=stereo:sample_rate=48000"]
                audio_map = f"{next_input}:a:0"
            codec, opts = encode_settings()
            args += ["-filter_complex", vf, "-map", "[v]", "-map", audio_map,
                     "-c:v", codec, *opts, "-af", "aresample=48000:async=1:first_pts=0,apad", "-c:a", "aac", "-b:a", "160k",
                     "-t", duration, temp]
            ffmpeg(args, temp, duration,
                   lambda value, label: progress((index + value) / len(selected), label),
                   should_cancel)
            os.replace(temp, output)
            core.atomic_json(sidecar, signature)
        audio_allowed = bool(narration or audio)
        selected_output,playback_duration,parts=output,duration,()
        if not audio_allowed:
            from .event_sequences import marker_pivot
            marker_time=marker_pivot(c)-c["start"] if c.get("marker") else None
            try:
                selected_output,playback_duration,parts=trim_silent_vertical(
                    output,duration,marker_time,lambda *_:None,should_cancel)
            except (OSError,RuntimeError,ValueError):
                pass
        cover = root / f"short-{index+1}-cover.jpg"
        if not cover.is_file() or not cached or selected_output!=output:
            frame(selected_output, min(playback_duration * 0.35, 5), cover)
        results.append({"video": str(selected_output), "source": source["path"],
                        "start": c["start"], "end": c["start"] + duration,
                        "playback_duration":round(playback_duration,3),
                        "retained_source_ranges":[[round(c["start"]+a,3),round(c["start"]+b,3)] for a,b in parts],
                        "status": "review" if audio_allowed else "needs_audio",
                        "audio_review": ("voiceover" if narration else "approved source audio" if audio else
                                         "silent preview"),
                        "cover": str(cover),
                        "title": marker_title, "marker_label": c["label"],
                        "requires_visual_review": bool(c.get("requires_visual_review")),
                        "evidence_kind": ("creator marker" if c.get("marker") else
                                          "corroborated visual cue" if c.get("corroborated") else "commentary"),
                        "picture_source": picture["path"],
                        "audio_note": ("Recorded narration included" if narration else
                                       "Approved gameplay audio included" if audio else
                                       "No approved, synchronized gameplay audio for this clip")})
    return results


def caption_short(video: Path, subtitles: Path, progress, should_cancel) -> Path | None:
    cues = []
    for block in re.split(r"\n\s*\n", subtitles.read_text(encoding="utf-8-sig").strip()):
        lines = block.splitlines()
        timing = next((i for i, line in enumerate(lines) if " --> " in line), None)
        if timing is None or timing + 1 >= len(lines):
            continue
        start, end = lines[timing].split(" --> ", 1)
        if not all(re.fullmatch(r"\d{2}:\d{2}:\d{2},\d{3}", value) for value in (start, end)):
            continue
        text = " ".join(lines[timing+1:]).replace("{", "(").replace("}", ")").replace(chr(92), "/")
        cues.append(f"Dialogue: 0,{start[1:-1].replace(',', '.')},{end[1:-1].replace(',', '.')},Field Kit,,0,0,0,,{text}")
    if not cues:
        return None
    script = video.with_suffix(".ass")
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Field Kit,Arial,53,&H00DCF4FF,&H00DCF4FF,&H00202020,&H78202020,"
        "-1,0,0,0,100,100,0,0,1,5,2,2,96,150,420,1\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    script.write_text(header + "\n".join(cues) + "\n", encoding="utf-8")
    output = video.with_name(video.stem + "-captioned.mp4")
    signature = [core.fingerprint(video), core.fingerprint(script), "field-kit-ass-v1"]
    sidecar, cached = render_key(output, signature)
    if not cached:
        temp = output.with_suffix(".partial.mp4")
        codec, options = encode_settings()
        ffmpeg(["-i", video, "-vf", "ass=" + script.name, "-c:v", codec, *options,
                "-c:a", "copy", temp], temp, core.probe(video)["duration"], progress, should_cancel,
               working_directory=video.parent)
        os.replace(temp, output)
        core.atomic_json(sidecar, signature)
    return output


def verify_video(path: Path, expected: tuple[int, int] | None = None,
                 expected_duration: float | None = None, *, audio_expected=True) -> dict:
    from . import edit_quality
    info = core.probe(path)
    warnings = []
    if expected and (info["width"], info["height"]) != expected:
        warnings.append("Incorrect output resolution")
    if not info["audio_streams"]:
        warnings.append("No audio stream")
    if info["video_codec"] != "h264":
        warnings.append("Video is not H.264")
    if info["audio_codec"] != "aac":
        warnings.append("Audio is not AAC")
    if expected_duration is not None and abs(info["duration"] - expected_duration) > 1.0:
        warnings.append("Duration differs from the timeline by more than one second")
    alignment=edit_quality.av_alignment(info)
    if alignment["timing_warning"]:
        warnings.append("Audio and video timeline boundaries differ by more than 120 ms")
    silence_threshold = min(5, max(0.6, info["duration"] * 0.4))
    decode = core.run_capture([
        core.FFMPEG, "-hide_banner", "-nostats", "-i", path,
        "-vf", "blackdetect=d=1.5:pix_th=0.10,freezedetect=n=-50dB:d=3",
        "-af", f"silencedetect=noise=-50dB:d={silence_threshold:.2f},volumedetect",
        "-f", "null", "-"], timeout=3600)
    log = decode.stderr
    black = re.findall(r"black_start:([0-9.]+).*?black_end:([0-9.]+)", log)
    frozen = edit_quality.intervals(log,"freeze",info["duration"])
    silence = edit_quality.intervals(log,"silence",info["duration"])
    full_track_silent=bool(not info["audio_streams"] or (silence and silence[0][0]<=.05
                                                       and silence[0][1]>=info["duration"]-.1))
    peak = re.search(r"max_volume: ([-0-9.]+) dB", log)
    if decode.returncode:
        warnings.append("Full decode failed: " + decode.stderr[-500:])
    if black:
        warnings.append(f"{len(black)} black interval(s) over 1.5 seconds need review")
    if frozen:
        warnings.append(f"{len(frozen)} frozen interval(s) over 3 seconds need review")
    if audio_expected and full_track_silent:
        warnings.append("Expected audio is missing or silent throughout")
    elif audio_expected and silence:
        warnings.append(f"{len(silence)} long silent interval(s) need review")
    if peak and float(peak.group(1)) > -0.4:
        warnings.append("Audio peak is near digital full scale")
    border = None
    if expected and expected[0] > expected[1]:
        from PIL import Image
        from PIL import ImageStat
        samples = []
        for idx, point in enumerate((0.15, 0.5, 0.85)):
            try:
                sample = frame(path, info["duration"] * point,
                               path.parent / f"qa-frame-{idx}.jpg")
                image = Image.open(sample).convert("RGB")
                top = image.crop((0, 0, image.width, max(2, image.height // 20)))
                bottom = image.crop((0, image.height - max(2, image.height // 20),
                                     image.width, image.height))
                center = image.crop((0, image.height // 3, image.width,
                                     image.height * 2 // 3))
                samples.append(max(ImageStat.Stat(top).mean) < 14 and
                               max(ImageStat.Stat(bottom).mean) < 14 and
                               max(ImageStat.Stat(center).mean) > 30)
            except Exception:
                pass
        border = len(samples) == 3 and all(samples)
        if border:
            warnings.append("Persistent black top/bottom borders detected")
    return {"path": str(path), "media": info, "full_decode_passed": decode.returncode == 0,
            "black_intervals": black, "frozen_intervals": [str(start) for start,_ in frozen],
            "silent_intervals": [str(start) for start,_ in silence],
            "freeze_ranges":frozen,"silence_ranges":silence,"audio_expected":audio_expected,
            "frozen_seconds":round(sum(end-start for start,end in frozen),3),
            "silent_seconds":round(sum(end-start for start,end in silence),3),
            "full_track_silent":full_track_silent,"av_alignment":alignment,
            "audio_review_status":("unexpected silence" if audio_expected and full_track_silent else
                                   "silent preview" if full_track_silent else "audible"),
            "max_volume_db": float(peak.group(1)) if peak else None,
            "persistent_black_borders": border,
            "technical_warnings": warnings,
            "creative_review_required": True,
            "note": "Automated checks do not verify story truth, pacing, caption quality, or music rights"}


def verify_subtitles(path: Path, video_duration: float) -> dict:
    text = path.read_text(encoding="utf-8-sig")
    clock = r"(?:(\d{2}):)?(\d{2}):(\d{2})[,.](\d{3})"
    stamps = re.findall(r"(?m)^" + clock + r"\s+-->\s+" + clock, text)
    def seconds(parts):
        h, m, s, ms = (int(part or 0) for part in parts)
        return h * 3600 + m * 60 + s + ms / 1000
    warnings = []
    last_start = -1.0
    for stamp in stamps:
        start, end = seconds(stamp[:4]), seconds(stamp[4:])
        if end <= start or start < last_start:
            warnings.append("Invalid or out-of-order subtitle cue")
            break
        if end > video_duration + 0.5:
            warnings.append("Subtitle cue extends beyond the video")
            break
        last_start = start
    if not stamps:
        warnings.append("Subtitle file has no timed cues")
    return {"status": "checked", "path": str(path), "cues": len(stamps),
            "warnings": warnings, "creative_review_required": True}
