# Pillow dependency reachability and release hold

The dependency audit resolved Pillow 13.0.0 and flagged CVE-2026-137940. The [maintainer advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) identifies ImageMath integer division and modulo and lists no patched release. This is a denial-of-service finding for callers that reach the affected operation.

## Studio exposure

- The production source has no import of PIL.ImageMath or PIL._imagingmath and no calls to their image arithmetic APIs. Studio's Pillow uses are image decode and conversion, crop/resize, drawing and fonts, PNG/JPEG output, and channel statistics. See studio/media.py and studio/jobs.py. The application's frame paths use decoded images for those operations.
- Pillow 13.0.0 in the actual Windows environment still contains both modules. A process-level import guard recorded no attempts to load either module during actual Studio thumbnail rendering and PNG output from synthetic JPEG frames or during the ImageStat calculation. All three 1280×720 thumbnail options passed. FFmpeg frame extraction was substituted with fixtures. The smoke test did not exercise every production path.
- There is no affected Studio arithmetic to remove, replace or switch off. Removing Pillow would remove functionality Studio uses for thumbnails, Shorts artwork, frame preparation and quality checks. Stripping files from the installed package or adding a process-wide import hook would change the dependency outside its supported packaging and would leave the audit finding unresolved. The import guard was used only for validation.
- Keep the audit finding and the release hold. Close the hold through independent review of an audited upstream fix or a supported replacement. Rebuild the validation image from reviewed dependencies, rerun the dependency audit, isolation canary, Studio regression suite and package checks, then obtain explicit release review. No audit exclusions or vulnerability suppressions were added.

## Work permitted during the hold

The hold blocks formal verification of GATE-0.2.1. The owner explicitly approved the S01 navigation draft for isolated proposal generation only. Sc0rDev records this separately from release verification. The local proposal is restricted to the exact reviewed scope and checkout revision, with a fresh Docker check, one task at a time and a two-repair maximum. The held gate must be the only missing dependency, and its own prerequisites must already be verified.

Incoming proposals stay in a detached worktree. Advancing the local queue cannot verify S01, verify a milestone, apply a patch to the source branch, push or publish. Review the proposal and baseline/patch logs before deciding about integration. Keep formal S01 acceptance and the later gates open while the earlier release hold remains.

The local canary and baseline run use the existing pinned image and normal security settings. Audit results and the Windows reachability smoke result remain under runs/bootstrap-review.
