# Changelog

## 0.7.0-alpha.1

### New functionality

- Production can run as an automatic draft, a collaborative pass, or manual editing assistance. The existing default remains collaborative for API compatibility.
- Rerun a supported production stage on its own. Studio checks prerequisites first, records each attempt, preserves earlier completed stages, and resumes after a restart from the saved checkpoint.
- Job details now show per-stage progress and measured remaining-time estimates when Studio has enough completed timings. Unknown estimates are labeled instead of guessed.
- The remote monitor now reports Docker and Ollama availability separately. Starting Sc0rDev attempts the approved Docker Desktop recovery path and repeats the isolation probe before any dispatch.

### Fixes

- Interrupted stage history is retained as an explicit recovery record when Studio restarts.
- A failed transient stage retry remains visible in job history; prior failed and deferred Sc0rDev records were not reset.

### Test this update

1. Start a test project and select **Automatic draft**, **Collaborative**, or **Manual editing assistance**. Confirm the job displays its current stage.
2. After analysis completes, select an individual stage such as **Plan** or **Thumbnails** and run it. Try a stage before its prerequisite to see the specific action Studio requires.
3. Restart Studio during a controlled fixture job. Reopen the job and confirm the interrupted stage is shown while its checkpoint remains available to resume.
4. Open the private Sc0rDev monitor. Check the separate Docker and Ollama status cards; an unavailable service must be shown as unavailable, not as idle success.

### Known limitations

- This release adds resumable production orchestration around existing stages; it does not make every stage independently reliable or guarantee a complete episode when footage evidence is insufficient.
- Final episode production still follows the existing production plan renderer. Exporting every manual Editing Workspace timeline edit through the automatic final-production path remains unfinished; use the Editing Workspace timeline export for manually edited cuts.
- Collaborative mode retains the existing creator voiceover review workflow. Automatic speech generation is not included.
- Multi-project queue scheduling, remote pause/resume, and detailed remaining-time estimates for stages without completed timing samples remain future work.
- Creative quality has not been judged or claimed; test the workflow and provide creator feedback.

## 0.6.0-alpha.1

### New functionality

- Style DNA adds a searchable local library for techniques, preferences, good decisions and mistakes. Approve, reject, disable, correct, or undo a review. Export a structured feedback file when you choose.
- Maintain individual editor profiles. Import a Studio timeline or a cuts-only CMX EDL with mapped reels, or estimate visible cuts from an imported finished video. The workspace distinguishes measured timeline decisions, estimated scene changes, and unknown intent.
- Timeline edits, narration changes, and experiment decisions offer evidence you can turn into suggestions. They require your approval before they act as preferences. Select which human editors apply to a project. The generated plan records which approved guidance matched its content and intent.
- Create and preview a restrained-picture or readable-caption alternative in the Editing Workspace. Accepting it creates an undoable revision. Rejecting it leaves the original draft active.
- Add editable picture dissolves using real source handles. A narration take that is slightly too long can fit its available region with up to 10% tempo adjustment while preserving pitch.

### Fixes

- Source preview can identify a decoded waveform window with no signal. Export flags true peaks near full scale. Embedded audio stops at the individual stream’s end when that duration is known.

### Test this update

1. Open **Style DNA**. Add two editors, record different preferences, and approve only the ones you want available. Choose an applicable content type and optional context words. Select editors for a project, then produce a draft and review **Production influence**. Conflicting editor preferences do not get averaged.
2. In **Editing Workspace**, use **Export timeline JSON** to create a compatible reference. Import it into an editor profile with the referenced assets in that project. For a CMX EDL, map reels to imported asset IDs and select its frame rate. A finished video can instead be analyzed as an estimate.
3. Make a draft edit and use **Learn from this change** in Style DNA. Add a reason, save the suggestion, and approve it separately if you want Studio to use it. Export feedback JSON to review the recorded provenance.
4. Create an alternative in **Editing Workspace**, preview the original and alternative, accept it, and use Undo. For a dissolve, use adjacent plain clips with footage beyond the outgoing trim and enter a dissolve duration on the incoming clip.
5. Check a narration take just over its available shot length in an edited preview. Longer takes stay pending so you can extend the shot or move the take.

### Known limitations

Finished video scene-change analysis is sampled for long references and cannot identify creative intent, original footage, or exact multitrack settings on its own. CMX support is cuts-only, while Studio timelines can carry explicit picture treatments and audio regions. Automatic narration fitting is limited to modest speed-up. Creative assessment remains with the creator.

## 0.5.0-alpha.1

### New functionality

- Editing Workspace selects embedded audio streams and separates microphone, gameplay, desktop, narration, music and effects with editable gain, mute and solo. Manual lead and lag, fades, and crossfades on overlapping audio tracks are reflected in exports.
- Master Audio controls gain, optional loudness normalization, approved music timing and ducking. Export reports measured LUFS, true peak and silence warnings.
- Voiceover Studio previews the actual take, retains previous takes, lets you select or undo a change, and supports explicit placement in an edited draft.
- Timeline picture treatments include animated zoom and a dip to black. Captions can be standard downloadable sidecars or burned in with ivory or amber styling and top or bottom placement.
- Available transcript timestamps feed speech-boundary cuts and retain suggestions for explanations, reactions and jokes. Marked or creator-confirmed sequences can support before-and-after recommendations.

### Bug fixes and performance

- Audio export uses the chosen stream ordinal. Waveforms are cached by source revision, stream and time window.
- Voiceover playback resolves the saved take filename. Deliberate replacement keeps earlier takes.

### Test the update

1. Import a multitrack OBS file, or a picture and separate audio. In Editing Workspace, select the source stream, load its proxy and inspect the waveform. Insert audio on a track, choose its role, and test clip and track gain. Keep source-rights settings enabled only for audio you can export.
2. Overlap the end of one audio clip with the start of another on a separate lane. Select the outgoing clip, select the incoming clip in the Crossfade control and apply. Save Master Audio settings, build a preview and export. Compare the LUFS and peak readout and listen around the overlap.
3. In Voiceover Studio, record or import two takes for one block. Preview and switch takes, enter a timeline placement and Undo the change. Build an edited preview with Include matching recorded voiceover enabled.
4. In Editing Workspace, select a picture clip and use a zoom preset with Animate zoom, or add a clip-edge dip. Save a caption with a burn-in style and position. Render and verify the picture. For a new draft with analyzed commentary, use Split near speech boundary.

### Known limitations

- Several unlabeled streams need manual assignment. Mixed recordings can contain music, game dialogue and other speakers. Speech labels are suggestions.
- Normalization uses measured integrated loudness and bounded gain with peak limiting. Dense mixes may miss the target. Audio effects and selected music require approved or creator-authorized audio.
- Voiceover placement is supported inside the current edit. A take that cannot fit stays available for a manual trim or placement change. Advanced automatic narration retiming, true video dissolves and a separate effects library remain open. Creative editing quality remains for creator review.

## 0.4.0-alpha.3

### New functionality

- Connected Events suggests links across recordings using shared subjects, recording times, markers, commentary and recorded visual suggestions.
- Inspect each source range, confirm or reject a link, correct its endpoints or shared subject, and undo the most recent link edit.
- Build an editable episode draft from a confirmed connected sequence using the existing analysis. This keeps the source ranges and order. Timeline Undo restores a previous edit.

### Bug fixes

- A verified sequence can exactly fill the duration budget even when fractional source times introduce rounding error.
- Sc0rDev's patch rejection messages now distinguish an unapproved path, duplicate edit, missing anchor, unchanged replacement and oversize edit.

### Testing and known limits

1. Import three recordings into one project. Set accurate recording starts where available. Use planning, building and completion markers about the same subject, or matching commentary.
2. Analyze the project and open Episodes → Footage evidence → Connected Events across recordings. Inspect each range, then confirm the planning-to-building and building-to-completion links using the same subject. You can correct the endpoints or undo a decision.
3. Choose Build connected episode draft. Review source timecodes in the Editing Workspace and render the edited draft. Use Timeline Undo to restore an earlier saved edit.

A visual suggestion remains unverified even after its link is confirmed. Missing clocks need your confirmation of order. A link with contradictory known timestamps is rejected. The connected draft needs a compatible three-part sequence within the target. Link-review Undo and timeline Undo are separate.

## 0.4.0-alpha.2

### New functionality

- Episode planning can preserve a connected three-part sequence when its verified shots fit the target. The Connected Events panel shows when a sequence was preserved.
- Temporal visual suggestions retain their source and timestamp for review.

### Bug fixes

- Explicit creator-assigned phases take precedence over conflicting marker wording. A hook or coverage replan cannot discard a preserved sequence.

### Known limitations and testing

- Automatic sequences currently use one recording. Visual suggestions require confirmation before they can support factual claims.
- In Studio, mark planning, building and completion for the same named subject at three distinct times in one recording. Produce a draft and open Connected Events to inspect the sequence. Select a target short enough to test the fallback when the three shots cannot fit.

## Studio 0.4.0-alpha.1

- Prioritize connected actions when a shared subject is supported. Show event links and hold excess unconnected visual ranges for review.
- Preserve static source windows when they contain commentary or creator-confirmed footage.
- Add undoable clip speed, centered zoom, burned-in callouts and independent audio lead or lag.
- Adopt independent Studio, Launcher and Sc0rDev versions. Preserve older signed Development builds and rollback history.
- The Studio stable-release hold remains active.

- Generate an editable video-specific Creative Brief with six priorities and sequence-level pacing decisions.
- Show why shots were selected and record keep, exclude, or simpler-technique decisions in the current project.
- Inspect the editing technique library, including the distinction between automatic, manual and proposed techniques.
- Apply the latest episode plan as a new undoable revision. Keep existing edits during analysis and export.

- Assemble editable Episodes and distinct Shorts after analysis, preserving existing draft edits.
- Expand active source context around useful events and flag weak, repeated or obscured sequences.
- Set an episode objective and duration, then review setup, payoff, repetition and narration gaps before export.
- Include creator-recorded Voiceover Studio takes on matching edited shots. Long takes stay pending when their clip no longer fits.
- Remove short frozen holds from eligible automatic drafts in one verified, undoable pass. Avoid subsecond caption flashes.

- Continue manually in Editing Workspace when Episode analysis reports insufficient evidence. Preview analysis leads, confirm visible events, and append reviewed or custom footage ranges.
- Save and edit an episode and three independent Shorts drafts. Reorder neighboring clips, attach shot captions, rebuild previews after edits when enabled, and export compatible video and SRT files.
- Preview and export aligned native vertical footage or fill a vertical frame from landscape. Follow picture cuts with matching OBS stems, or mix explicit audio tracks and YouTube-approved music.

- Launch installed Development builds in a dedicated Windows Studio window without launching a script or opening a browser tab.
- See signed package versions, release notes and previous installations in Dark Sc0r Launcher. Safely update, repair or roll back your Studio installation.
- Save local feedback with an optional screenshot and export sanitized launcher diagnostics.
- Keep Beta and Stable locked while the Pillow release hold remains active.

- Add a professional editing workspace with source proxies, a rendered program monitor, multitrack editing, a frame inspector and revision-based exports.
- Mix explicitly selected, approved audio tracks with gain, mute, solo and clip fades. Validate exported frames, duration, dimensions and A/V boundaries.

- Create and edit isolated episode and Shorts drafts with multitrack frame positions, clip operations, autosaved history and undo/redo recovery.
- Preserve production plans and source media while experimenting with draft edits.


- Show a searchable timeline of current picture cuts and mapped source markers with unique media-use totals.
- Preserve provisional publishing chapters when individually rendered cuts are absent or unreadable.
- Show measured queue workload separately from formal roadmap verification and reconcile checkpointed slices in the audit.

- Keep indexed and adaptive visual leads in a review ledger. Compare six ordered frames, with a separate structural follow-up for ambiguous installation footage.
- Link human-confirmed setup, work and result annotations by story and show source and edit times for narration.
- Export primary-picture review cuts as non-drop CMX3600 with an asset-ID relinking manifest.
- Enqueue exact backend follow-ups for temporal evidence, narration and editor exchange within the existing Sc0rDev policy.

- Measure and repair frozen intervals in source footage and silent vertical drafts, preserving creator cues and local copies.
- Report audio intent, timestamp alignment, and timeline continuity in export review.
- Add timestamp annotation, human-only event scoring, and native four-frame review for ambiguous visual events.
- Promote dependent local tasks from exact validated source evidence without reopening parked attempts.

- Group nearby gameplay evidence into narrative sequences and keep unknown phases explicit.
- Rescan brief interface changes at 2 fps, preserve supported payoffs in a bounded replan, and apply confirmed Style DNA shot timing to eligible edits.
- Evaluate local event predictions against positive creator markers or fully annotated spans.

- Build reusable timestamped visual proxies and indexes across complete recordings. Review distinct changes using higher-resolution original frames, OBS markers and available speech evidence.
- Compare a bounded alternative evidence sequence before reporting a duration shortfall. Use the same evidence gates for Shorts discovery and rendering.
- Queue new backend scopes for footage integrity, editorial quality, audio analysis and confirmed Style DNA profiles.

- Focus additional footage samples around persistent changes and marked events. Require repeat temporal evidence before using a visual-only progression event in the first cut.
- Review episode coverage against a project target and optionally compare one bounded alternate plan.
- Import cuts-only reference timelines and match reference shots to bounded original-footage ranges. Add confirmed editor profiles, approved style combinations and metric comparisons.
- Require two agreeing audio alignment samples before shifting the timestamps of long OBS stems.

- Allocate no-mic gameplay screening by recording length. Screen persistent changes and exclude routine camera movement from semantic review.
- Prioritize marked progression in episode planning, accept explicit duration budgets such as `12 min`, and keep unverified visual leads out of automatic Shorts selection.
- Pair separately imported OBS microphone and gameplay audio by recording start. Use approved gameplay stems for final mix and Shorts while retaining microphone files as analysis inputs.
- Add a local Style DNA tool that measures confirmed source-to-cut mappings without modifying creator preferences.
- Queue reviewed 0.3.0 production scopes for Docker validation and local review.

- Build evidence-backed first cuts from clean gameplay and matched InfoWriter logs. Deeper screening surfaces review-only visual leads and explains rejected windows.
- Integrated validated Studio improvements to imports, jobs, publishing, Music Library, and Script Studio.
- Recheck installed, configured Ollama models before unattended tasks. Missing models defer work without using repair attempts.

- Added the Sc0rDev roadmap queue and its approval, checkpoint and escalation workflow.
- Added fail-closed Docker Linux validation for generated patches. A successful host isolation probe is required before generated-code execution.
- Corrected recording-start edits on unchanged imports and improved marker alignment diagnostics without inferring missing timestamps.
- Validated keyboard navigation, narrow-screen import layout, partial save feedback, and picker pending and cancellation states.
- Prepared Sc0rDev 0.2.0-beta.1 and reviewed private monitoring. The Studio version and stable release hold remain unchanged.

## 0.2.1-beta.1

- Added standalone Sc0rDev 0.1.0 for scoped local-model patch proposals and validation.
- Clarified which Studio import methods copy recordings.
- Studio production behavior is unchanged in this infrastructure checkpoint.

## 0.2.0-beta.1

- Responsive form spacing, operation progress and confirmations, and warnings before leaving unsaved forms.
- Queued recording intake, cached metadata, duplicate job protection and reference-only local path import.
- Rename, duplicate settings, archive, restore, review and remove generated cache, and explicit confirmed deletion for projects without protected media.
- Dedicated approved music library with folder and bulk import, previews, tempo and mood estimates, license fields, ranking and usage history.
- Standalone local Script Studio with drafts, hooks, section rewrites, revision requests, TXT/Markdown and episode attachments.
- Configurable loopback Ollama connection, independent inference testing and a production check.
- Windows CI and reproducible source ZIP builder. Local Studio state is outside release packages.

The browser drag-and-drop routes transfer copies. Use native selection or local references to avoid copying. Explicitly approved music still needs review. Final creative and publishing decisions remain with the creator.
