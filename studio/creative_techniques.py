"""Contextual technique recommendations with an explicit capability boundary."""

TECHNIQUES = {
    "jump_cut": ("Advance between selected shots", "Distinct nonoverlapping source ranges", "Frame-based draft cuts", "Check for interrupted action", "implemented"),
    "j_cut": ("Lead with following audio", "An independent aligned audio stem", "Split edit across picture and audio", "Check audible continuity", "manual"),
    "l_cut": ("Carry outgoing audio over a cut", "An independent aligned audio stem", "Independent audio edit endpoints", "Check sync after the overlap", "manual"),
    "timelapse": ("Condense a documented process", "Repeated action with real progress", "Variable-speed source mapping", "Retain readable steps", "manual"),
    "montage": ("Summarize separate stages", "Several readable, distinct moments", "Straight cuts in the draft", "Check that stages are distinct", "implemented"),
    "punch_in": ("Show a small detail", "Readable evidence at native resolution", "Per-clip crop and zoom", "Protect HUD and captions", "manual"),
    "b_roll": ("Show illustrative context", "An authorized source with relevant details", "Picture overlap with continuous audio", "Check visual claims and timing", "manual"),
    "freeze_frame": ("Hold an intentional reveal", "Creator-approved hold", "Explicit freeze metadata", "Keep duration intentional", "proposed"),
    "text_callout": ("Name a visible detail", "Creator-approved wording", "Burned-in picture clip callout", "Check accuracy and contrast", "manual"),
    "captions": ("Support accessibility", "Creator-authored text and timecodes", "Existing draft caption track", "Verify wording and cue timing", "manual"),
    "audio_transition": ("Reduce abrupt changes", "An authorized audio track", "Editable fades and overlapping-track crossfades", "Listen for jumps and silence", "manual"),
    "music_transition": ("Open or close a bed", "Approved local music", "Existing bed fades and ducking", "Check licensing and speech clarity", "manual"),
    "sound_effect": ("Emphasize a visible beat", "Authorized relevant sound", "Imported creator-provided audio on the Effects track", "Avoid repetition or invented cues", "manual"),
    "narrative_callback": ("Recall an earlier detail", "Two verified references to the same event", "Explicit editorial linkage", "Check the connection is factual", "proposed"),
    "before_after": ("Show a change in the same subject", "Verified ordered setup and payoff", "Two clocked source ranges in order", "Verify both images establish the claim", "implemented"),
}


def catalog():
    return {key:dict(zip(("purpose","suitable_when","requires","quality_check","status"),row))
            for key,row in TECHNIQUES.items()}


def choose(clip, brief, *, sequence_size=0):
    speech=any(isinstance(line,str) and line.startswith("Transcript:") and line.removeprefix("Transcript:").strip()
               for line in clip.get("evidence",[]))
    if speech:
        return "jump_cut","restrained","Preserve the complete explanation and the following cut"
    if clip.get("human_annotation") and clip.get("review_story") and clip.get("review_phase")=="payoff" and sequence_size>=3:
        return "before_after",brief["intensity"],"Keep the creator-confirmed starting state and payoff visible"
    if brief["content_type"]=="development" and sequence_size>=3:
        return "montage",brief["intensity"],"Several linked source ranges can show progress"
    return "jump_cut",brief["intensity"],"Straight cuts preserve the source action without an added effect"
