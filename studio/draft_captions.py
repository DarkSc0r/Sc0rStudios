"""Render editor-authored captions without deriving dialogue from silent footage."""
from html import escape


def timestamp(frame, fps, separator):
    milliseconds = round(frame * 1000 / fps)
    seconds,remainder = divmod(milliseconds,1000)
    minutes,second = divmod(seconds,60)
    hours,minute = divmod(minutes,60)
    return f"{hours:02}:{minute:02}:{second:02}{separator}{remainder:03}"


def tracks(cut, spans):
    fps = cut["fps"]
    vtt,srt = ["WEBVTT"],[]
    for span in spans:
        if not span["asset"]:
            continue
        value = span.get("caption","").strip()
        if not value:
            continue
        left,right = span["start"],min(span["end"],span["start"]+fps*6)
        if right-left < fps:
            continue
        label = escape(value,quote=False)
        position = " line:12%" if span.get("caption_position")=="top" else ""
        vtt.append(f"{timestamp(left,fps,'.')} --> {timestamp(right,fps,'.')}{position}\n{label}")
        srt.append(f"{len(srt)+1}\n{timestamp(left,fps,',')} --> {timestamp(right,fps,',')}\n{label}")
    return ("\n\n".join(vtt)+"\n","\n\n".join(srt)+"\n") if srt else None
