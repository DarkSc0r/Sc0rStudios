# Sc0rDev 0.4 interface contracts

The planner offers only eligible capability IDs named in the standing receipt. Foundation and integration behavior are part of the interface review. Each dispatched implementation has a fixed file and signature, a trusted acceptance fixture, and an isolated regression and browser run. A checkpoint supplies evidence for one slice. Parent acceptance and stable-release verification stay separate.

| Workstream | Foundation | Implementation | Integration | Acceptance |
| --- | --- | --- | --- | --- |
| Professional timeline | An asset ID and half-open source interval map to an edit start in seconds. A later edit command format needs frame-rate and track semantics. | T03.01 strengthens read-only projection. Track mutation stays under independent review. | Keep the current Episodes view usable with sparse markers. Resolve picture cuts by asset ID during editor exchange. | A marker at a shared boundary belongs to the later shot. Repeated source intervals can appear at multiple edit times. Reject nonfinite positions. |
| Undo and recovery | A revision needs a project owner, immutable revision ID, parent revision, and explicit files in its snapshot. | Review-only until persistent undo and recovery semantics are approved. | Coordinate plan, preview, voiceover metadata and queued jobs at the project boundary. | Exercise interrupted snapshot, stale revision, incomplete files and an active render. Compare original media fingerprints. |
| Style DNA | Preserve separately measured source and edit timing. A missing trait stays unknown. Learned settings require explicit editor approval. | L04.01 compares partial or older measurements. | Show comparable metrics in review and hold preference application at the approval boundary. | Verify a missing trait produces no inferred delta, while compatible coverage still reports percentage points. |
| Asset library | Use Stable Studio asset IDs and distinguish unique source use, unused duration and rights. | M02.04 adds a coverage fraction to the existing source usage data. | Feed search and usage summaries from read-only picture planning. Retain licensed-asset checks when a track is selected. | Use overlapping edits, unused assets, unknown duration and zero-length media. Count source overlap once. |
| Multitrack audio | Distinguish source clock, edit clock, track ID and role. Keep analysis eligibility separate from export permission. | Review-only until cross-track edits and mix rules are approved. | Map existing authorized stems to the same time ranges in preview and export. | Cover empty tracks, gaps, offsets of both signs, split clips, sample-rate mismatch and unapproved stems. |
| Visual automation | Version the node schema. Edges carry typed outputs and refer to approved job types by stable ID. | Review-only until graph execution and recovery are approved. | Plan a dry run before it can submit work to the existing durable queue. | Reject cycles, unknown nodes or edges, permission changes, and duplicate actions after restart. |

Each proposal has at most two admission attempts. Each implementation and repair remains subject to the existing repair budget, fixed scope, and local review. The worker can move on when one task is parked. Any new callable, file, capability or invariant needs a reviewed policy change.


## Studio draft handoff

Episodes exposes separate episode and Short drafts. The matching local API is `/api/projects/{id}/timeline-drafts/{episode|short}`. Initialization can import an existing episode plan or an explicitly selected Short candidate. Each write supplies the current revision, and a conflicting client receives HTTP 409. Undo and redo are persisted and a new edit after undo replaces the redo branch. A damaged primary autosave falls back to the previous valid file.

Commands operate on integer timeline frames at 24, 25, 30, 50 or 60 fps. Tracks preserve identity and source ownership. Source intervals are half-open; adjacent clips can touch and overlapping clips on the same track are rejected. Ripple deletion is scoped to its track. The draft review reports uncovered picture frames and active audio clips. Rendering or mixing a multitrack draft requires the separate track adapter and evidence from disposable export parity tests.

## Reviewed production stages

`sc0rdev/production_stages.json` declares scopes and prerequisite edges. `standing_checks.py` owns the isolated acceptance fixtures. The standing receipt includes both. The worker regenerates its ready set from the latest committed snapshot, admits independent work while a stage is blocked, and promotes follow-ups only after evidence is available. Scope and fixture files are outside candidate write permissions. The current audit report records the proposal classification, named source components, direct task prerequisites and formal release roots for all imported proposals.
