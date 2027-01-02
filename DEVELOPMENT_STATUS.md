# Dark Sc0r Studio development status

## Autonomous Production alpha

Studio 0.7.0-alpha.1 adds three selectable production modes, prerequisite-checked single-stage reruns, persistent per-attempt stage records, restart interruption records, stage progress and timing-based remaining-work estimates. Estimates explicitly say when there is not enough timing data. The existing final-production renderer still uses the production plan; automatic export of every manually edited workspace timeline remains a known limitation. No creative-quality claim is made.

Docker Desktop's Linux engine had stopped. Starting it with the installed Docker Desktop CLI restored `docker info`; the existing Sc0rDev isolation probe passed all eight checks against the approved image. Ollama was restarted from its installed executable, and `/api/tags` returned the installed model catalog without downloading models. Sc0rDev was restarted with its normal command after the isolation check. Its heartbeat advanced, but it reported no eligible ready work: 7 verified, 1 awaiting review, and 95 unverified proposals. The watcher is healthy but waiting, not doing implementation work.

Targeted fixture checks cover workflow mode boundaries, stage prerequisite errors, bounded transient retries, persisted attempt history, restart recovery, timing estimates and protection of manually locked timeline drafts. Production recordings were not reprocessed. The stable-release Pillow hold is unchanged.

## Editorial Learning and Style DNA

Studio 0.6.0-alpha.1 adds revisioned local editorial knowledge, explicit approval, per-editor references, context-specific selection, and source provenance in the Creative Brief. Trial edits and the original cut occupy separate draft state, and accepting a trial uses the existing undoable revision path. Reference fixtures distinguish hard measurements from scene-change estimates. Production recordings were not used for validation.

Of eight prior audio scopes, four reached local review. The validated waveform signal distinction and true-peak warning were integrated. The proposed stem patch touched the wrong file region and did not bound the embedded stream. That behavior was implemented and tested against individual stream metadata. The proposed narration placement check could dereference a missing shot and reject valid explicit placements. It remains outside the release. Prior failures and repair budgets are preserved.

Sc0rDev's Style DNA lane reuses pinned scopes, detached worktrees and the existing Docker validation. It includes editorial search, reference observations, profile metrics, narration fitting, dissolve diagnostics and experiment comparison. Canonical roadmap-wide decomposition and replenishment remain open. The Pillow stable-release hold remains active.

## Professional audio and editing alpha

Studio 0.5.0-alpha.1 extends the established draft model and export worker. Launcher remains separately versioned. Sc0rDev 0.4.0-beta.2 adds a reviewed audio workstream that reads a pinned catalog, uses the existing detached worktree runner, rechecks source interface readiness, preserves exhausted budgets and advances through independent work. Passing outputs stay review-only. The canonical roadmap authorization remains intact and its exhausted catalog is a separate bottleneck.

Use generated fixtures for multi-stream selection, commentary-keyed attenuation, licensed-music boundaries, loudness, animated zoom, styled captions, speech-safe cuts and narration history. No production media is required. Transcripts are generated locally by the existing Whisper path. Real commentary classification accuracy, live recording devices, automatic VO retiming and broader roadmap replenishment remain open. The Pillow release hold remains active.

## Cross-recording Connected Events

Alpha 3 stores cross-recording decisions in project-local revisioned history. Existing projects start with empty history. Candidates preserve source-local ranges. Timestamp disagreements prevent verification, and missing weights or commentary do not imply a factual result. The planner counts selected links in playback order and an undoable draft action uses cached analysis. Connected Events confirmation does not approve uncertain visual claims.

Validation uses controlled metadata and three generated colour sources. No benchmark recordings were reprocessed. The reviewed alpha.2 Sc0rDev batch produced six validation-passing proposals and two parked tasks. The tested fractional-duration fix was integrated with the corresponding selection-boundary check. Other generated diffs were held after review for missing provenance, an unused clock helper, unreachable or incomplete deduplication, warning regressions, or a visual timestamp accepted without range validation. The first parked scope exhausted one attempt and two repairs at patch validation. The historical report combines several rejection causes and does not retain the rejected response body, so the exact failed guard is unknown. New diagnostics identify the guard without changing policy or retrying old attempts.

## Feature-first development policy

Implement the approved roadmap using unit tests, controlled fixtures, and targeted integration checks. Use real recordings only when a specific capability requires them. Full episode and Shorts renders are reserved for features that require end-to-end media proof. Creative acceptance and improvement assignments come from creator use. Never hand-edit an episode to demonstrate an automatic feature.

Alpha 2 reserves a verified three-part episode sequence when it fits the requested budget. Hook placement and coverage replanning preserve it. Timestamped visual suggestions are displayed separately from verified links. The next stages are linked event review and jump-to-source, safe cross-recording connections, and selecting complete Shorts beats. Cross-recording connections need a trusted shared clock or an explicitly confirmed order. Visual suggestions never independently authorize outcome claims.

Updated after the Maximum Automation development pass. Resume from this checkpoint and the JSON test report before repeating any media render.

## 0.3.0 production development

- The Episodes timeline maps InfoWriter markers to selected picture cuts, searches shot and marker labels, and seeks the first-cut preview. It is read-only. Multitrack editing, edit commands, persistent timeline undo and Resolve handoff validation remain separate roadmap work.
- Publishing drafts can fall back to planned chapter timing when final segment caches are missing. The remote monitor estimates work from recent completed contracts. Resource waits and review are variable.

- For an OBS stem import, select Microphone or Game Audio from the recording role control and verify its actual OBS recording start. Separate gameplay audio must cover the whole clip and requires approved source audio in Settings. Multiple matching stems are treated as ambiguous. Microphone stems are used for transcript analysis and are never selected as gameplay export stems.
- Set the creator episode duration preference to `short`, `standard`, `extended`, or a value such as `12 min`. Studio prioritizes marked progression while keeping footage chronological. The budget guides selection within the evidence available.
- A locally installed vision-capable model is needed to name changes from screenshots. Visual differences alone remain unverified. Human style references require explicitly confirmed source ranges and an edited reference video.
- The 0.3.0 backend queue remains scoped to exact reviewed changes in visual analysis, editorial planning, and Shorts selection. Formal roadmap verification and the Pillow stable-release hold remain separate.

### Review temporal footage and exchange a cut

- The Episodes evidence panel shows discovered leads, their selection status, and separate before, during and after observations. The private ledger lives in the project's Analysis folder as `event-review.json`.
- Run `python tools/annotate_footage.py dataset.json import-suggestions event-review.json` to review the leads as suggestions. Confirm a shot with `confirm ID REVIEWER --kind construction --story pipe-route --phase process`. Only human-confirmed observations can supply reviewed facts. Use the same story ID on the corresponding setup and payoff shots, even when they occur far apart in the same recording.
- Run `python tools/export_review_timeline.py plan.json review.edl --fps 30` to export straight primary-picture cuts. The adjacent manifest maps EDL reel aliases to Studio asset IDs. Relink with your originals in the editor. Audio, effects, speed changes and drop-frame timelines require a separate exchange.
- A spot check with installed models recovered the visible NeoTech piping change through a work-focused pass. Models still misread item and machine names. The reviewed excerpt resolves the visual thread with a later view of the installation, and stays below the episode duration target. Human-confirmed semantic labels are still needed to measure detection precision and recall.

### Measure a reference cut

Create a private JSON mapping locally and run `python tools/measure_style_reference.py edit.mp4 mapping.json`. Time values are seconds. Label source files with identifiers that are safe to display locally.

```json
{
  "creator_confirmed": true,
  "sources": {"gameplay": "raw-gameplay.mkv"},
  "clips": [
    {"source": "gameplay", "source_start": 15, "source_end": 21, "cut_start": 0, "cut_end": 6}
  ]
}
```

The report measures mapped coverage, shot duration, speed, and reused original footage. Confirm the timing from your own edit before setting the confirmation flag. The tool prints the report locally and leaves the media and preferences intact.

### NeoTech editing quality checkpoint

- The previous 108.02-second frame-reviewed cut had two in-source frozen intervals totaling 8.30 seconds. The repaired 100.05-second episode preview fully decoded with no freezes over three seconds. The source scan took about 30 seconds. The separate approved-music version had no detected long silence. Stream starts and ends were within 22 ms in the episode check. The source recordings were silent and this remains a narration-free review preview.
- Three vertical drafts were verified. One had a portrait-composition freeze that the landscape check missed. Repairing the silent render before mixing shortened that Short from 14.50 to 11.76 seconds, with zero detected freezes and no significant stream timestamp drift. The source edit and the original preview were retained.
- On six identical four-frame cases, Qwen returned six valid categories and a 2.56-second warm median. MiMo and Eclipse returned five valid categories each, with 3.88- and 4.84-second warm medians. The strict native cue check withheld the false barrel placement and also withheld the real mixer work. Human confirmation remains necessary for those ambiguous detections.
- The private evaluation dataset has eight draft spans covering activity, idle, repetitive footage, and false-positive examples. Four original creator hotkeys are an independent timing reference. They do not provide exhaustive human semantic annotation. Do not infer precision or recall for gameplay events from this set.
- Use `python tools/annotate_footage.py dataset.json add ASSET_ID 00:10 00:22 automation --note "draft description"` to record a suggestion. Use `confirm ID REVIEWER`, optionally with a corrected `--kind` and `--note`, after examining the source. `score predictions.json` accepts human-confirmed labels only. Mark an input exhaustive only after reviewing the declared footage and classes.
- Store an explicitly reviewed annotation file as `Analysis/footage-annotations.json` inside a project to include confirmed positive intervals in its next production pass. Narrated clips are not automatically shortened by the source repair. Portrait repairs run before audio and captions, and retain the unmodified generated Short.
- Sc0rDev can promote a follow-up when the exact approved prerequisite already exists in the validated baseline. It checks that evidence again before execution and preserves parked attempts and the stable-release hold.

### Event sequences, narrative review and evaluation

- Studio groups nearby evidence on the same original recording. The sequence record separates creator marks, commentary and provisional visual evidence, and records setup, process or payoff only when supported. The final plan keeps chronology and explicitly reports partial arcs. A bounded alternate may fill more of the duration budget if it preserves supported payoffs and complete arcs.
- Dense follow-up scanning samples short windows at 2 fps and uses a moving-scene control region to help distinguish interface contrast from camera motion. Detections remain hypotheses for native review. The rescan cache is local and does not modify sources.
- An explicitly selected, confirmed Style DNA profile can apply a measured shot duration to eligible creator-marked footage. The reference needs at least three mapped clips and 60% mapped coverage. Style trims retain the cue, protect Shorts and spoken clips, and do not add material to fill time.
- `python tools/evaluate_footage_events.py marker-matches.json --info-writer` creates positive annotation records from matched creator hotkeys. Add `--predictions predictions.json --tolerance 30` to compare timestamped predictions using one-to-one matches. For full precision and recall on a known span, supply an exhaustively annotated dataset explicitly marked `scope_exhaustive`. Run `--classify` only when the human labels contain explicit event classes.
- Creator-hotkey coverage is a useful timing check. Unmarked footage cannot be scored as a false positive from those labels alone. Marker-assisted rescans use information from the labels and must be reported separately from independent retrieval.

### Complete-recording footage index checkpoint

- Studio scans video packets sequentially and stores sampled grayscale frames at their source timestamps. Each five-minute proxy segment is reusable. A fixed-rate decode fills gaps when source keyframes provide inadequate cadence.
- Proxy bundles are private in `Data/FootageIndex`. Studio derives a timestamped activity and event index from them. Cancelling a job keeps finished bundles. Source size or modification time changes invalidate the previous identity. Full-resolution exports continue to use original footage.
- The real NeoTech cold run indexed both originals covering 22,857.95 seconds in 210.78 seconds. It retained 5,487 frames with a maximum gap of 4.167 seconds across 77 bundles. Compressed proxies occupied 16,263,923 bytes, plus the small event index. Reopening the cached index avoided source decoding.
- The rebuilt index found 211 persistent change cues. Two of four real creator marks were within 30 seconds of a cue. This measures proximity to known marks rather than precision or recall over all gameplay. Repeated layouts and long static stretches are leads for editorial exclusion, and short events between sampled source frames can still be missed.
- Qwen vision checks the shortlisted cues on native-source frames. A standalone visual event needs agreement across two temporal views before automatic selection. Marker and commentary overlaps can corroborate the story. A duration shortfall triggers at most one bounded alternate plan before Studio reports insufficient evidence.
- The latest reviewed Sc0rDev scopes cover proxy integrity, source recurrence, editorial quality, commentary inputs, and Style DNA comparison and profile metadata. Existing high-risk approvals and the Pillow stable-release hold remain separate.

### Adaptive footage and Style DNA checkpoint

- The real 6h21m NeoTech test screened 44 windows, including eight adaptive samples. It reused 36 cached observations. Four candidate visual transitions failed semantic confirmation. An 84-second evidence-based first cut remained appropriate for the existing markers. The three-minute target was reported as short on evidence and one deterministic plan comparison kept the original.
- The reference matcher recovered the original timing for three of four sampled shots at a half-second stride using an existing Studio cut and the actual raw recordings. The ambiguous shot remained unresolved. This validates matching against real media, with human editor validation still pending.
- The 0.3.0 watcher has another twelve bounded backend scopes in footage coverage, Shorts eligibility and editorial review. The previous eight checkpoints passed Docker unit and Chromium checks and were integrated.

### Import and compare Style DNA references

Use `python tools/style_dna.py edl manifest.json` for a cuts-only CMX video EDL with non-drop integer frame rate. The manifest gives `reference`, `edl`, `fps`, optional `timeline_start` and a `reels` object keyed by reel name. Each reel has a relative `path` and optional source `start` timecode.

Use `match` with reference `cuts` containing `cut_start` and `cut_end`, and original `search` ranges containing the reel `source`, `start`, and `end`. Times use seconds. Matching is limited to the supplied search ranges. Leave ambiguous or altered shots unresolved until manually checked. For long footage, search around likely events in manageable batches.

Use `measure` on reviewed `cuts` with `source`, `source_start`, and `source_end` filled in and `confirmed` set to true. `save-profile` also uses an `editor` name and editable `preferences`. `combine` accepts confirmed `editors` and an explicit `approved` flag, and can save the result under an optional `combined_name`. `compare` takes two metric objects named `reference` and `studio`. Reports are local and original media is referenced in place.

The existing project API accepts `PATCH /api/projects/{id}/editorial` with `target_minutes`, `replan_attempts` (zero or one), and optional `style_editor` (a confirmed profile name). An explicit JSON null clears a target or profile. Replanning only compares evidence-qualified selections during planning and never changes an already rendered or approved edit.

## Clean-gameplay and overnight development checkpoint

- Local integration commits: `1a47bdc` (clean-gameplay production), `debf257` (reviewed autonomous changes), and `e92d258` (overnight toolkit and scopes). No release or public synchronization was performed.
- The combined code passed 42 Studio tests, 38 Sc0rDev tests, and Docker Chromium checks. The real NeoTech proof used two clean gameplay recordings and four matched InfoWriter markers. It produced an 84.02-second first cut. The deeper screening evaluated 36 windows and kept seven visual leads for manual review.
- The watcher resumed at `e92d258` with 14 ready scopes and one technical prerequisite. It rechecks scope applicability and dependencies after each checkpoint. The installed primary and fallback passed live structured inference at the configured 16K context. The worker uses the configured resource profile and keeps all prior repair records.
- Resume by checking the private `Sc0rDev/runs/MORNING_REVIEW.md` and the `sc0rdev/autonomous-review` branch. Review the accumulated patches together before integration. The formal Pillow release hold is active.
- The standing policy enumerates reviewed exact edits or approved function boundaries. The audit covers all 392 proposals, but the remaining ambitious features need narrower implementation scopes and feature-specific acceptance checks. The next engineering milestone is end-to-end audio stem discovery and recording/marker alignment against the existing clean-gameplay proof.

## 0.2.1-beta.1 infrastructure checkpoint

Sc0rDev 0.1.0 is included as a separate Python toolkit. See Sc0rDev/DEVELOPMENT_STATUS.md, MODEL_BENCHMARKS.md and DEVELOPMENT_WORKFLOW.md for verified local inference, worktree rollback and next steps. This checkpoint preserves Studio functionality. The previous Short detector work remains paused with local source and sample caches retained.

## 0.2.0-beta.1 workflow expansion

- The active application remained in its original location. The checked public-source copy lives in the existing Sc0rStudios checkout. The remote main history was inspected before creating local develop. Publication remains subject to approval.
- Browser checks verified the creation form at 400, 760 and 1360 CSS pixels, creation and renaming of an isolated project, archive and restore controls, unsaved-change feedback, a settings change surviving reload, music folder intake, and rejection of unlicensed approval. A 59-word local Qwen script was generated and saved without an episode, with TXT/Markdown and per-section controls visible.
- A 14.96 GB, 9h 53m real VOD was referenced in place. A direct probe took 550 ms and sampled hashing took 5 ms. Queuing took about 28 ms, cold completion about 661 ms, and a separate project's cached import about 90 ms. These are single-machine measurements, with no media copy. Truly identical files at different paths can require a one-time full hash before reuse.
- All 26 regression tests passed in the active workspace and the clean public source copy. A short real-media post-change rerun auto-started final production and passed decode and caption timing for the episode and a captioned Short.
- Ruff and JavaScript syntax checks passed. The dependency scan reported Pillow CVE-2026-137940. The upstream advisory lists 13.1.0 as fixed, but the package index accessible to Studio only offered through 13.0.0 during validation. Studio does not use the affected ImageMath API. The CI audit remains enabled and the beta should be reviewed again once the patched wheel becomes available. Upstream: https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9
- The automated suite covers metadata reuse/invalidation, duplicate jobs, protected and confirmed deletion, archive, licensing and track selection, and standalone script/section generation. Music analysis uses a short sample and tempo/mood are estimates. Folder intake and browser feedback were tested with an isolated generated signal.
- Windows CI, a staged/historical privacy scanner, license-pending notice and a reproducible application ZIP builder are included. The ZIP contains source and setup, without FFmpeg binaries, model weights or a bundled runtime. CI will execute when the reviewed commits are pushed.

## Ollama connection update

- Studio uses direct loopback HTTP without system or environment proxies. `localhost` tries IPv4 first and falls back to IPv6 when the first family cannot connect. Server discovery allows ten seconds and inference timeout is configurable.
- Live tests against the user's running Ollama service found 22 model entries through both `127.0.0.1` and `localhost`. The explicit IPv6 endpoint refused the connection. Diagnostics reported the server connected. Installed starter model `qwen3.5:9b-q4_K_M` loaded in 8.81 seconds and generated `READY` in 0.16 seconds.
- Settings has endpoint and installed-model controls and separate connection, model load and inference checks. The browser populated the dropdown from the live service and its Test inference button returned READY. An isolated production job verified the live endpoint and selected model before its first stage. Production shows a fallback reason if Ollama is unavailable. All 20 automated tests passed.

## Implemented

- **Local AI and captions.** Studio's Python 3.12 environment has faster-whisper and the local English base model. FFmpeg decodes audio to 16 kHz PCM for Whisper, avoiding an incompatible PyAV decoder argument. Transcription caches include audio content and model identity. Qwen `qwen3.5:9b-q4_K_M` was discovered and used for real structured generation. Transcript analysis identifies numbered utterances, validates them against the current prompt, and uses the original transcript for quotes. Narration drafts require matching transcript evidence.
- **Session and job automation.** Folder-based media roles, timestamp grouping, Windows writer checks, end decoding, duplicate checks, optional auto import/produce, one production slot, resource scheduling, stage checkpoints, recoverable I/O retries, and optional restart recovery. The final take can automatically queue production. One voiceover session includes main and short-only requests. Notifications are available while Studio is open in a supported browser.
- **Editing and outputs.** Evidence-ranked, non-overlapping clips, editable series and production preferences, draft narration, aligned recording audio, final episode, source-aware Shorts, sidecar captions, proof frames/covers, publishing metadata and review checks. Sparse-only output is marked diagnostic and is excluded from approval. Render caches include media and edit parameters. Same-session sources can be refined with audio correlation if both tracks contain matching audio. Native vertical pulls are used when their timestamps cover the interval.
- **Continuity and archive.** Confirmed notes entered at approval are carried to later drafts. The clip index stores source timestamps, marker and transcript evidence, and confidence. Archive B-roll is optional and can bridge short narration overruns using relevant footage from a previously approved episode. It is visibly labeled Earlier Footage and tracks reuse.
- **Revisions and local sound library.** Trim/pacing, remove, evidence-backed replacement, building progress, caption text correction, thumbnail changes, music gain, and snapshots/restore. Repeat approvals can update pacing, thumbnail text length, and music gain defaults. Explicit preferences take priority. Music requires an explicitly approved local track and platform metadata. Studio prepares a ducked mix and retains the music-free export.
- **Publishing and folders.** Release preferences and imported description templates live on each series profile. Publishing drafts separate project names, export filenames, public copy, and per-platform Shorts metadata. All outputs are local.

## Validation

- 16 automated tests pass, including localhost HTTP, job restart state, AI JSON retry/cache and model selection, marker matching, missing media, watcher behavior, clip overlap, clean source choice, and diagnostic status.
- The multi-clip HTTP run created a **46.02-second 1280 Ã— 720 episode and three captioned 1080 Ã— 1920 Shorts** from three timed excerpts of the local Episode 00 export. Whisper and Qwen produced a three-beat plan and narration drafts. Four existing voice audio blocks were uploaded in one session, final editing auto-started, and all four exports decoded without reported technical warnings. The fixture uses existing mixed audio excerpts and controlled markers. These are private test artifacts, not an upload package cleared for public use. Report: `tests/results/e2e-multiclip.json`.
- The live local browser showed Dashboard, Voiceover Studio, automation settings and Diagnostics. Diagnostics found FFmpeg, FFprobe, the previously verified AMD encoder and the local Whisper model, and reported 1.22 GB VRAM in use. Live microphone permission and capture were not exercised.
- The Windows watcher grouped a real video, companion WAV and InfoWriter log in temporary folders. It deferred a held-open writer and skipped a copied duplicate. This simulates the filesystem side of an OBS session; it was not a live OBS test.
- The original 35,590-second VOD was transcribed at one controlled marker window near 09:28:25. Only 66 seconds were read for transcription; cues kept their source timestamps. Report: `tests/results/vod-window.json`. Long sessions now use merged marker windows or bounded samples.
- Qwen2.5-VL 7B returned grounded nouns from a real local gameplay frame. Vision tagging is optional and indexed descriptions are labeled machine-generated evidence. A controlled archive insert was rendered and decoded, with the on-screen Earlier Footage label.
- Real Episode 00 select and creator narration completed the local HTTP workflow. The companion audio and a controlled InfoWriter fixture supplied repeatable alignment. Whisper transcribed the original narration, Qwen drafted a line grounded in the audio, and production rendered one H.264/AAC 1280 Ã— 720 episode and one 1080 Ã— 1920 Short with timestamp-checked SRT sidecars and no reported technical warnings. See `tests/results/e2e-smoke.json` for the latest test ID, paths and results.
- Real audio correlation recovered a known 0.35-second timestamp discrepancy to within 30 ms in a same-audio fixture. A controlled FFmpeg audio-mix test verified the combined export fully decodes while the clean version stays available.
- OBS, published videos, and original media were untouched. Test projects remain hidden in the normal library.

## Release limits

- The multi-clip test uses excerpts and controlled markers. It does not validate unattended story construction across an entire raw stream or a complete overnight production.
- File association uses folder roles and closely matching starts. It cannot reliably match VODs beginning much earlier than a recording, replay clips with unrelated clocks, or every parallel OBS output. Audio correlation requires overlapping common audio. Windows file lock and decode checks are conservative heuristics rather than an OBS recording lifecycle event.
- Archive indexing uses marker and transcript evidence. Optional vision describes several sampled frames. Full-track scene segmentation and broad video understanding remain unfinished. The mode-specific ranking and creative checks still require final viewing.
- Captions need a wording pass. Captioned Short exports now include burned text and clean alternatives. Sidecar cues and a rendered frame were checked. Browser microphone capture, desktop notifications, sustained GPU use, and a live multi-folder capture with OBS have not been verified in this test environment.
- Audio mixing and sync were separately validated. A controlled archive insertion and caption correction with undo were verified. All mode/revision combinations still need a representative long-form session. The Windows VRAM counter worked in the live desktop run and can be unavailable in restricted runs. The app uses the counter when available to lower AI context or defer AI and choose CPU encoding under high GPU memory use. CPU/RAM/disk checks and serialized work also apply.
- Publishing is manual. Resolve interchange remains outside the verified workflow.

## Useful commands

- `.venv/Scripts/python.exe -m unittest discover -s tests -v`
- `.venv/Scripts/python.exe -m tests.e2e_smoke --video ../../Episode_00/Selects/01_cold_open_hall.mkv --narration ../../Episode_00/Analysis/final_audio_00_15.mp3 --commentary ../../Episode_00/Analysis/final_audio_00_15.mp3 --marker tests/fixtures/episode00-review-markers.txt --recording-start "2026-01-01 12:00:00"`


## 0.3.0 evidence development checkpoint

Independent branch feature/studio-030-evidence keeps new recording analysis separate from the running autonomous branch and the stable release hold.

- InfoWriter record and stream counters are parsed separately. Inactive timers stay unset, stop events close their clocks, and explicit timer values only refine corroborating source clocks.
- Clean gameplay, commentary and vertical sources can overlap even when their starts are separated by more than 12 seconds. Ambiguous coverage remains unassigned. Audio correlation remains a refinement around the timestamp estimate. The cache now checks the identities of both source files.
- Sparse video screening reads at most 48 small grayscale frames per analysis pass. It flags sustained visual changes for review, rejects static samples and repeated transitions, and uses explicit away scenes for clocked VODs. Episode and Shorts selection avoid duplicate overlapping coverage from aligned clean and VOD sources. Plans retain the applied creator preferences in a versioned snapshot.
- Real validation used a clean 18,822-second recording and its stream log. All three hotkeys matched. The Potential Short landed at clean offset 12,149 seconds, 93 seconds after converting from the stream clock. The original unclocked 16-second edit was not treated as the source recording.
- With audio excluded, the detector found one candidate in two known gameplay excerpts. It excluded one static window and found no visual-only candidate in a 12-window pass over the 18,822- and 35,590-second originals. A second pass reused all 12 cached windows. Sparse scoring cannot establish quest semantics or reliably discover brief events in long material. Add targeted event localization and verify synchronized camera/audio pairs before advancing the corresponding roadmap gates.
- 31 Studio regression tests passed. The stable Pillow release hold remains active.

## Professional Editing Workspace Phase 1

Open **Editing Workspace** from the Studio sidebar with a project selected. Create an Episode draft from the current cut, or start a blank Short or a ranked Short candidate. Draft commands autosave with undo/redo and preserve the original project production plan.

Select imported media and load a 15-second proxy around the requested source second. Choose a timeline track and insert at the playhead. Use the Inspector to edit the exclusive source out-point and the timeline position in frames. Build the Program Preview again after editing. Render Edited Draft produces a separate artifact from the saved revision. Render review reports picture gaps and measured A/V warnings.

Use an audio track for an imported OBS microphone or gameplay recording. Align and insert uses the project recording clocks and a matching cached correlation when available. Track gain, mute, solo and clip fades are applied when rebuilding previews and exports. The existing Settings source-audio permission controls remain in effect.

The program monitor plays a rendered revision, the source monitor reads 15-second proxy windows, and this render adapter accepts up to 24 audible clips. Picture layers cut to the uppermost visible track. A fast chapter-style workflow is available while immediate live multitrack playback, scrub audio, continuous waveforms and mix automation remain future work. Logo B was unavailable in this checkout. The gate for stable release remains closed.

## Windows Launcher development checkpoint

Dark Sc0r Launcher uses a native WinForms shell and the installed Evergreen WebView2 runtime. It runs the existing Studio UI against a packaged, authenticated loopback backend. Windows Desktop Runtime 10 and external FFmpeg tools are required. The package includes local Whisper libraries without model weights. Launcher binaries and signed internal packages remain in private local storage.

The Windows update harness installed two Development builds and verified recovery after interrupted staging, failed launch, cancellation, tampered metadata, rollback, repair, and untouched scratch project checksums. Studio, Sc0rDev and the Docker browser checks were run independently. The existing release authorization and Pillow hold remain in force.

The installed launcher activated 0.3.0-dev.2 and retained 0.3.0-dev.1 on this PC. A repeat build of dev.2 produced identical bytes. Windows shortcut testing opened the installed WebView2 dashboard with existing project data and confirmed that closing Studio stopped its dedicated backend. The source checkpoint includes user-visible dashboard readiness and an optional local capture switch for native validation.

Five Sc0rDev follow-up task descriptions are prepared. An independent Ollama run passed its Docker baseline after moving pure formatting code into the allowed snapshot, then the protected test-file policy rejected the generated edits. The failed attempts were retained. The worker was left independent and the test protection remains in effect.

## Usable production development checkpoint

The footage-review and Editing Workspace routes form separate paths from analysis to draft and from manual source selection to draft. A project can stay at needs_evidence while its independent draft is finished. Preview and final export use the same revision, with picture gaps, A/V timing, silence, clipping and freeze checks reported. Scoped playback remains a rendered preview, which can rebuild automatically when enabled.

Start from planned footage or a blank Episode. Select a source or analysis lead, enter seconds and length, and append to the selected picture track. Only use Confirm a visible event after watching the range. Inspector edits autosave. To keep sound synchronized, use Follow picture with OBS stems with approved source-audio permission and imported timestamped stems, or use explicit audio tracks. Select Mix approved YouTube music before preview and export to use the approved local library. Export SRT after saving shot captions.

The private NeoTech review package uses actual footage and matched InfoWriter logs. It includes one complete edit and three Short drafts. Clean gameplay contains no verified microphone track, so the review package uses approved music and creator captions. Original footage remains referenced in place.

## Automated Production Intelligence development checkpoint

The deterministic visual screen compares before, during and after phases for activity, camera sweeps, recurrence and a persistent visual change. Accepted visual-only clips are still review candidates. The optional installed local vision model can propose semantic labels. A quest, machine operation, craft result or new location still requires a visible notice or readout before being presented as an outcome to review.

The planner keeps early ending markers in source order and creates missing editable Episode and Short drafts from analysis. Existing user drafts retain their revisions. Dashboard planning settings accept an optional episode objective and duration. Creative QA surfaces missing setup, payoff and commentary. A short frozen hold in an untouched single-picture-track draft with no manual captions or audio may be removed in one render repair. The updated editable revision is saved with undo and the improved export is selected only after the second technical check.

Record narration in Voiceover Studio, then enable matching recorded voiceover in Editing Workspace. The render maps a take to its candidate's visible position and flags takes that no longer fit. Imported source audio still requires approval. Local stems were not available as a matched mic/gameplay pair in the NeoTech review.

## Adaptive Editorial Intelligence development checkpoint

Dashboard Creative Brief controls set direction, editing intensity and priorities for the current project. Exact candidate labels in comma-separated preserve and avoid fields affect inclusion; use per-shot feedback for precise decisions. Creative Brief changes influence the next analysis. In Editing Workspace, Apply latest plan saves another revision while preserving the prior edit for undo. Explicitly selected confirmed Style DNA combinations apply their shared preferences.

Game development and gameplay automatically generated different priorities and intensities. The real game-development example supported a 20.13-second edit against a 60-second target. The NeoTech pass reused analyzed evidence and produced a 168.73-second final export. This checkpoint adds evidence-linked editorial scoring; it does not demonstrate stronger NeoTech storytelling than the prior automatic cut. The technique library labels unimplemented effects as proposed.

## Contextual Editing Intelligence checkpoint

Episode planning stores relationships with original clocks and explicit reasoning. Links require shared marker or transcript language, or the same confirmed story, with ordered complementary actions. Unlinked visual context is capped when stronger anchors exist. Commentary and creator-confirmed source ranges retain intentionally static explanations. Local vision observations still require editorial verification; no OCR text is assumed from motion alone.

Select a picture clip to edit speed, centered zoom and a rendered callout. Speed changes ripple a single-picture-track draft before additional tracks are added. Use independent audio offsets and fades for lead/lag edits. Additional picture tracks can cover primary footage for manually directed B-roll. Automatic callback and full semantic sequence construction remain open. Original media and existing projects remain separate from review exports.
