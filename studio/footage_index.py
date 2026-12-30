"""Reusable low-resolution visual proxies and timestamped footage evidence."""
from __future__ import annotations

from collections import deque
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import time
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from . import core, media, visual

VERSION = 1
INDEX_VERSION = 3
CHUNK_SECONDS = 300
MAX_GAP_SECONDS = 13.0
FRAME_BYTES = visual.WIDTH * visual.HEIGHT
TIMESTAMPS = re.compile(rb"\bn:\s*\d+.*?\bpts_time:([+-]?[0-9.]+)")


def proxy_key(source, stamp, duration):
    identity = [VERSION, str(source.resolve()), stamp.st_size, stamp.st_mtime_ns,
                round(duration, 4), str(core.FFMPEG), CHUNK_SECONDS, MAX_GAP_SECONDS]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:28]


def gap_lengths(times, start, end):
    samples = sorted(point for point in times if type(point) in (int,float) and start <= point <= end)
    points = [start, *samples, end]
    return [max(0, right-left) for left,right in zip(points,points[1:])]


def decode(source, start, end, raw, logs, stopped, *, keyframes, sample_rate=.25, dimensions=(visual.WIDTH,visual.HEIGHT)):
    duration = end - start
    args = [str(core.FFMPEG), "-nostdin", "-hide_banner", "-loglevel", "info",
            "-ss", f"{start:.6f}", "-threads", "2"]
    if keyframes:
        args.extend(["-skip_frame", "nokey"])
    args.extend(["-t", f"{duration:.6f}", "-i", str(source), "-map", "0:v:0",
                 "-an", "-sn", "-dn", "-filter_threads", "1"])
    width,height=dimensions
    frame_bytes=width*height
    scale = f"scale={width}:{height}:flags=area,format=gray"
    filters = f"trim=start=0:duration={duration:.6f},{scale},showinfo"
    if not keyframes:
        filters = f"fps={sample_rate}:start_time=0," + filters
    args.extend(["-vf", filters, "-fps_mode", "passthrough", "-threads", "1", "-f", "rawvideo", "pipe:1"])
    with raw.open("wb") as frames, logs.open("wb") as metadata:
        process = subprocess.Popen(args, stdout=frames, stderr=metadata,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 240
            while process.poll() is None:
                if stopped():
                    raise media.Cancelled()
                if time.monotonic() >= deadline:
                    raise TimeoutError("Proxy segment decode exceeded its time limit")
                time.sleep(.2)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode:
        raise RuntimeError("FFmpeg could not decode a footage proxy segment")
    times = [round(start+float(match), 4) for match in TIMESTAMPS.findall(logs.read_bytes())]
    if (raw.stat().st_size != len(times)*frame_bytes
            or times != sorted(set(times)) or any(not start-.01 <= t <= end+.01 for t in times)):
        raise RuntimeError("Proxy frame count or timing could not be verified")
    return times


def read_proxy(path):
    with ZipFile(path) as bundle:
        info = json.loads(bundle.read("timing.json"))
        frames = bundle.read("frames.gray")
    times = info["timestamps"]
    if (len(frames) != info["count"] * FRAME_BYTES or info["count"] != len(times)
            or any(not isinstance(point,(int,float)) or not math.isfinite(point) or
                   not info.get("start",0)-.01 <= point <= info.get("end",math.inf)+.01 for point in times)
            or times != sorted(set(times))):
        raise ValueError("Corrupt footage proxy")
    return info, frames


def segment_proxy(source, output, start, end, stopped):
    if output.is_file():
        try:
            info, _ = read_proxy(output)
            if info["version"] == VERSION and info["start"] == start and info["end"] == end and info["count"]:
                return info, True
        except (OSError, ValueError, BadZipFile, KeyError):
            pass
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="build-") as tmp:
        temp = Path(tmp)
        raw, logs = temp/"frames.gray", temp/"decoder.log"
        times = decode(source,start,end,raw,logs,stopped,keyframes=True)
        mode = "keyframe scan"
        if not times or max(gap_lengths(times,start,end)) > MAX_GAP_SECONDS:
            times = decode(source,start,end,raw,logs,stopped,keyframes=False)
            mode = "fixed-rate fallback"
        if not times:
            raise ValueError("No video frames available in this interval")
        info = {"version":VERSION,"start":start,"end":end,"mode":mode,
                "timestamps":times,"count":len(times)}
        archive = temp/"proxy.zip"
        with ZipFile(archive,"w",compression=ZIP_DEFLATED,compresslevel=2) as bundle:
            bundle.write(raw,"frames.gray")
            bundle.writestr("timing.json",json.dumps(info,separators=(",",":")))
        archive.replace(output)
    return info, False


def fingerprint_frame(frame):
    """A coarse layout signature for recurrence, never a semantic label."""
    result = []
    for row in range(0, visual.HEIGHT-8, 9):
        for col in range(0, visual.WIDTH-11, 12):
            area = visual.region(frame,col,row,col+12,row+9)
            result.append(sum(area)//(len(area)*16))
    return bytes(result)


def describe_proxy(paths, stopped):
    previous = None
    recent = deque(maxlen=3)
    seen = {}
    signals, states = [], []
    for path in paths:
        info, frames = read_proxy(path)
        for index, second in enumerate(info["timestamps"]):
            if index % 24 == 0 and stopped():
                raise media.Cancelled()
            frame = frames[index*FRAME_BYTES:(index+1)*FRAME_BYTES]
            signature = fingerprint_frame(frame)
            if previous is None or second-previous[0] > MAX_GAP_SECONDS:
                recent.clear()
                activity = "unmeasured"
                changed = None
            else:
                changed = round(visual.distance(previous[1],frame),4)
                last = seen.get(signature)
                activity = ("still" if changed < .024 else
                            "recurrent" if last is not None and 20 <= second-last <= 300 else "active")
                if (len(recent) == 3 and changed <= .16
                        and visual.distance(recent[-2][1],recent[-1][1]) >= .05):
                    state, strength, before, after = visual.compare_frames(
                        [row[1] for row in recent] + [frame])
                    if state.startswith("persistent"):
                        signals.append({"at":round((recent[-2][0]+recent[-1][0])/2,3),
                                        "observed_at":second,"signal":state,
                                        "strength":round(strength,4),"key":fingerprint_frame(after).hex()
                                        if len(after)==FRAME_BYTES else hashlib.sha256(after).hexdigest()[:20]})
            states.append([second,activity,changed])
            recent.append((second,frame))
            seen[signature] = second
            previous = second,frame
    return states, signals


def index_recording(asset, stopped, progress=lambda *_:None):
    source = Path(asset["path"])
    duration = float(asset["media"]["duration"])
    if not math.isfinite(duration) or duration < 1:
        raise ValueError("Recording duration must be at least one second")
    stamp = source.stat()
    key = proxy_key(source,stamp,duration)
    folder = core.DATA/"FootageIndex"/key
    folder.mkdir(parents=True,exist_ok=True)
    report_path = folder/"index.json"
    chunks = math.ceil(duration/CHUNK_SECONDS)
    paths = [folder/f"{index:05d}.zip" for index in range(chunks)]
    previous = core.read_json(report_path,{})
    if (previous.get("version")==INDEX_VERSION and previous.get("key")==key and
            previous.get("chunks")==chunks and previous.get("chunk_sizes")
            and all(path.is_file() for path in paths)
            and previous["chunk_sizes"] == [path.stat().st_size for path in paths]):
        return previous, True
    all_times, reused = [], 0
    for index, path in enumerate(paths):
        if stopped():
            raise media.Cancelled()
        start = index*CHUNK_SECONDS
        end = min(duration, start+CHUNK_SECONDS)
        info,cached = segment_proxy(source,path,start,end,stopped)
        all_times.extend(info["timestamps"])
        reused += int(cached)
        progress((index+1)/chunks, "Indexing complete recording by interval")
    states, signals = describe_proxy(paths,stopped)
    gaps = gap_lengths(all_times,0,duration)
    outages = [gap for gap in gaps if gap > MAX_GAP_SECONDS]
    updated = source.stat()
    if (stamp.st_size, stamp.st_mtime_ns) != (updated.st_size, updated.st_mtime_ns):
        raise ValueError("Recording changed during footage indexing")
    result = {"version":INDEX_VERSION,"key":key,"duration":duration,"chunks":chunks,"reused_chunks":reused,
              "chunk_sizes":[path.stat().st_size for path in paths],
              "samples":len(all_times),"largest_gap":round(max(gaps),3),
              "cadence_coverage":round(1-sum(outages)/duration,5),
              "oversized_gaps":len(outages),"uncovered_seconds":round(sum(outages),3),
              "proxy_bytes":sum(path.stat().st_size for path in paths),"states":states,"signals":signals}
    core.atomic_json(report_path,result)
    return result, False
