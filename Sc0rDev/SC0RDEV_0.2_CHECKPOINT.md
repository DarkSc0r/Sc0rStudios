# Sc0rDev 0.2.0-beta.1

The standing watcher is paused at an idle boundary. Its queue, proposal artifacts, failed picker attempt budget and the Pillow release hold remain intact. The unattended and independent branches are retained. The reviewed navigation and layout from the unattended branch were reconciled through the independent review branch.

## Verified development results

- bf68c28 lets a reimport apply an explicit recording-start correction to unchanged media without rehashing or probing. It retains explicit or inferred starts on replacement. Marker diagnostics distinguish missing clocks, ambiguous matches and events outside the recording. A synthetic InfoWriter test proves that supplying the missing OBS recording clock aligns the marker at 12 seconds and exposes a Short candidate. It does not infer a clock or claim the real recording has been repaired.
- 27a2f8d adds Chromium checks using a separately pinned Playwright image, the same Docker limits, an offline simulated Studio API and no native dialog or real media access.
- The user-approved S01.04–S01.06 batch maps bounded contracts from the imported proposal IDs. It uses exact approved replacements, preserves the original dependency graph, caps repairs at two and requires Docker unit tests, Chromium and local Ollama review before a review-branch checkpoint. Other expansion entries remain unbound or dependent.
- Local Qwen checkpointed all three consecutive implementation tasks on their first attempts: efbd6aa save feedback, 346b24d keyboard focus, 138e06e picker pending and cancellation feedback. All three passed isolated unit and Chromium checks. The blocked S01.02 picker-guidance work was never retried. The browser emulates the chooser response, so native Windows chooser performance remains open.
- The dashboard is a read-only loopback server. It shows task stages, attempts, checkpoints, queue availability, blockers and resource use. Remote monitoring can reuse its snapshot function only behind an independently reviewed authenticated transport. There is no remote listener or mutating HTTP route.

## Local operations

Run the toolkit from the Sc0rDev folder. The existing Control script manages the original standing watcher. It remains paused. The independent review batch is already authorized and finished. Its persistent evidence is stored under the original runs folder in review-v020.

- Local dashboard: run the Studio Python with -m sc0rdev dashboard and open http://127.0.0.1:8766.
- Browser verification: use --config sc0rdev.local.json browser-check --repo ../Sc0rStudios from the active Sc0rDev folder. Keep the pinned browser image in local configuration. The approval for the disposable image did not change Studio requirements.
- To prepare another batch, review and bind its exact low-risk scope to the expansion and obtain authorization where required. The current three-draft policy does not grant blanket permissions for the 392 proposal records. No push, publication, release or stable gate approval occurred.

Next: test the corrected clock with the actual recording's verified OBS start and InfoWriter log. Keep the picker-guidance failure parked. Review any future proposed policy or browser coverage change before resuming the standing watcher.
