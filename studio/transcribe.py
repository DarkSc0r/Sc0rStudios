from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import wave
from pathlib import Path

from . import core


def _stamp(seconds: float, vtt: bool = False) -> str:
    millis = round(seconds * 1000)
    hours, remain = divmod(millis, 3_600_000)
    minutes, remain = divmod(remain, 60_000)
    secs, ms = divmod(remain, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{'.' if vtt else ','}{ms:03d}"


def model_directory() -> Path:
    configured = core.settings().get("whisper_model_path")
    return Path(configured) if configured else core.APP_ROOT / "Models" / "whisper-base.en"


def ready() -> bool:
    return bool((model_directory() / "model.bin").is_file()
                and (model_directory() / "config.json").is_file()
                and importlib.util.find_spec("faster_whisper"))


def caption_cues(segments: list[dict]) -> list[dict]:
    cues = []
    for segment in segments:
        words = segment.get("words", [])
        if not words:
            cues.append(segment)
            continue
        pending = []
        for word in words:
            pending.append(word)
            text = " ".join(item["word"].strip() for item in pending)
            if len(text) >= 36 or word["end"] - pending[0]["start"] >= 3.2 or word["word"].endswith((".", "?", "!")):
                cues.append({"start": pending[0]["start"], "end": word["end"], "text": text})
                pending = []
        if pending:
            cues.append({"start": pending[0]["start"], "end": pending[-1]["end"],
                         "text": " ".join(item["word"].strip() for item in pending)})
    return [cue for cue in cues if cue["text"].strip() and cue["end"] > cue["start"]]


def analysis_ranges(duration, windows):
    windows = windows if windows is not None else [(0, duration)]
    merged = []
    for start, end in sorted(windows):
        start, end = max(0, start), min(end, duration)
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def transcribe(source: Path, output_dir: Path, vocabulary: list[str],
               progress=None, should_cancel=None, windows=None, corrections=None, *, audio_track=0) -> dict:
    """Transcribe only with a model already stored on this computer."""
    from .media import Cancelled

    if not ready():
        raise RuntimeError("Configure faster-whisper and a local model folder containing model.bin")
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("Local faster-whisper is not installed") from exc
    model_path = model_directory()
    if not model_path.is_dir():
        raise RuntimeError("Set a local Whisper model folder in Settings; no download will start")
    media_info = core.probe(source)
    duration = media_info["duration"]
    core.audio_track({"media": media_info, "analysis_audio_track": audio_track}, "analysis")
    if duration <= 0:
        raise ValueError("Audio duration is unknown")
    output_dir.mkdir(parents=True, exist_ok=True)
    weights = model_path / "model.bin"
    metadata = weights.stat()
    cache_identity = [core.fingerprint(source), str(model_path.resolve()),
                      metadata.st_size, metadata.st_mtime_ns, vocabulary, 3, audio_track]
    cache_key = hashlib.sha256(json.dumps(cache_identity).encode()).hexdigest()[:24]
    cache_dir = core.DATA / "TranscriptionCache" / cache_key
    model = None
    chunk_length = 300
    ranges = []
    for start, end in analysis_ranges(duration, windows):
        ranges.extend((start + i * chunk_length, min(chunk_length, end-start-i*chunk_length))
                      for i in range(math.ceil(max(0, end-start) / chunk_length)))
    all_segments = []
    language = None
    try:
        for index, (start, length) in enumerate(ranges):
            if should_cancel and should_cancel():
                raise Cancelled()
            chunk_cache = cache_dir / f"{start:.3f}-{length:.3f}.json"
            saved = core.read_json(chunk_cache)
            if saved:
                all_segments.extend(saved["segments"])
                language = saved.get("language") or language
                if progress:
                    progress((index + 1) / max(1, len(ranges)))
                continue
            if model is None:
                model = WhisperModel(str(model_path), device="cpu", compute_type="int8",
                                     local_files_only=True,
                                     cpu_threads=2 if core.settings().get("mode") == "low_resource" else 4)
            wav = output_dir / f"chunk-{index:04d}.wav"
            command = [core.FFMPEG, "-hide_banner", "-loglevel", "error",
                       "-ss", start, "-t", length, "-i", source,
                       "-map", f"0:a:{audio_track}", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-y", wav]
            result = core.run_capture(command, timeout=900)
            if result.returncode:
                raise RuntimeError("Could not prepare audio chunk: " + result.stderr[-500:])
            import numpy as np
            with wave.open(str(wav), "rb") as audio:
                samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
            samples = samples.astype(np.float32) / 32768
            segments, info = model.transcribe(samples, beam_size=5, vad_filter=True,
                                               word_timestamps=True,
                                               initial_prompt=", ".join(vocabulary),
                                               condition_on_previous_text=False,
                                               temperature=0.0)
            language = info.language or language
            chunk_segments = []
            for seg in segments:
                if should_cancel and should_cancel():
                    raise Cancelled()
                chunk_segments.append({
                    "start": round(start + seg.start, 3),
                    "end": round(start + seg.end, 3),
                    "text": seg.text.strip(),
                    "words": [{"start": round(start + w.start, 3),
                               "end": round(start + w.end, 3), "word": w.word}
                              for w in (seg.words or [])]})
            core.atomic_json(chunk_cache, {"language": language, "segments": chunk_segments})
            all_segments.extend(chunk_segments)
            wav.unlink(missing_ok=True)
            if progress:
                progress((index + 1) / max(1, len(ranges)))
    finally:
        del model
        for intermediate in output_dir.glob("chunk-*.wav"):
            intermediate.unlink(missing_ok=True)
    transcript = {"source": str(source), "audio_track": audio_track, "language": language, "segments": all_segments,
                  "coverage": "sampled" if windows is not None else "full",
                  "note": "Machine transcript; uncertain speech requires human review"}
    core.atomic_json(output_dir / "transcript.json", transcript)
    for suffix, vtt in (("srt", False), ("vtt", True)):
        lines = ["WEBVTT", ""] if vtt else []
        for index, seg in enumerate(caption_cues(all_segments), 1):
            if not vtt:
                lines.append(str(index))
            lines.append(_stamp(seg["start"], vtt) + " --> " + _stamp(seg["end"], vtt))
            caption = seg["text"]
            for old, new in (corrections or {}).items():
                if old:
                    caption = caption.replace(old, new)
            lines.extend([caption, ""])
        (output_dir / ("transcript." + suffix)).write_text("\n".join(lines), encoding="utf-8")
    return transcript
