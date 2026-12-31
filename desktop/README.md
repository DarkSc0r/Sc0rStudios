# Windows desktop development builds

Open Dark Sc0r Launcher from the desktop or Start Menu. Select Development, check for approved builds, and launch Studio. Launcher settings select the existing Studio Data directory, a local FFmpeg/FFprobe folder, and the private signed build feed. Installation files and project data use separate directories. The installed copy uses its bundled CPython 3.12. Windows .NET Desktop Runtime 10 and Evergreen WebView2 are prerequisites. FFmpeg, FFprobe, Ollama, model weights and user media stay external.

Studio starts a private loopback backend for its embedded window. Closing Studio pauses running production work and stops the backend. The desktop and updated command-line entry points hold an exclusive lock on the chosen data folder. Close a legacy server before starting the desktop app. Diagnostics require neither Ollama nor Sc0rDev. The Sc0rDev shortcut opens the separately configured monitor address.

The source checkout uses the existing startup path. Beta and Stable remain locked under the present review policy and the Pillow hold. Development builds are explicitly signed for private local testing. Source commits and unsigned build candidates never enter the approved feed automatically.

## Build and review

1. Restore the pinned WebView2 package using `dotnet restore desktop/DarkSc0rLauncher.csproj --locked-mode`. Build on Windows with the pinned local CPython and dependency versions. Each package includes its exact runtime dependency versions in `App/BUILD.json`.
2. Generate draft release notes with `python tools/draft_desktop_notes.py --from-ref BASE --ref REVIEWED --out notes.md`. Edit the draft to describe user-facing changes and verify the testing instructions. Categories include New features, Improvements, Bug fixes, Performance, and Known issues.
3. Run `python tools/build_desktop.py --ref REVIEWED --version 0.4.0-alpha.1 --date YYYY-MM-DD --notes notes.md --out PRIVATE_FEED --whisper`. A pinned commit, input files and runtime produce the same ZIP. Verify and test it before approval. The package builder emits unsigned metadata.
4. Initialize a private review authority once using PowerShell 7 and `tools/Approve-DesktopBuild.ps1 -Initialize -Authority PRIVATE_AUTHORITY`. Store the authority in a private per-user folder outside Git and the feed. Approve an internally reviewed package explicitly with the same script using `-Candidate VERSION.candidate.json -ApproveReviewedInternalBuild -Authority PRIVATE_AUTHORITY`. Publish only the ZIP and signed manifest to the private feed. Keep the signing key offline when not reviewing.
5. Publish the launcher using `dotnet publish desktop/DarkSc0rLauncher.csproj -c Release --no-restore -o OUTPUT -p:ReviewPublicKey=PUBLIC_PEM -p:LauncherIcon=ICO`. Use `desktop/Install-Launcher.ps1` for a per-user installation. The installer registers optional desktop and Start Menu shortcuts. Launcher program updates are distributed separately from Studio backend packages.
6. The installed launcher can exercise update, failure, cancellation, rollback and repair against two approved builds in scratch storage with `--exercise-updates --result REPORT.json`. Run Studio and Docker Chromium regression checks separately.

## Recovery and trust

The launcher checks the pinned review signature, downloaded ZIP hash, and every file in its signed inventory. It extracts into staging and starts an authenticated, disposable Studio backend before changing the active version pointer. An interrupted or failed update leaves the previous installation selected. Start the same update again. A forced exit can leave an unused temporary staging directory inside the installation folder. Retained versions are available for rollback and remain separate from project data. Keep projects backed up independently before testing future releases that change data schemas.

The HTTPS feed option accepts a direct signed manifest and its same-directory package. Private local builds are the current delivery channel. The launcher makes no public release, uploads no feedback, and does not use AI services. Feedback and optional screenshots stay local. Sanitized diagnostic exports omit project paths, media, configuration contents and authentication data. Review screenshots before sharing them.

To prepare an unsigned candidate and Git-derived draft notes in one step, use `--draft-notes-from REVIEWED_BASELINE` in place of `--notes`. The signer refuses generated drafts. Provide a reviewed notes file to replace the draft. The optional `--reviewed-roadmap` input for the notes tool accepts explicitly reviewed, publishable task titles.

The five release-tooling tasks under `Sc0rDev/tasks/launcher-*-tests.json` are test-only proposals. Their allowed source is the dedicated Python regression module. Native installer execution, production verifier changes, dependency additions and signing are outside their autonomous scope.

## Version conventions

Studio uses the repository VERSION and its signed package metadata. Launcher has its own assembly version in the desktop project. Sc0rDev reports its independent version from its CLI. Use MAJOR.MINOR.PATCH with alpha, beta or rc and a numeric counter for new internal prereleases. The Launcher can still read previously signed legacy dev packages. Internal prereleases remain part of the Development channel. Stable approval remains a separate release decision. Use component-scoped Git tags such as studio/v0.4.0-alpha.1, launcher/v0.1.0-alpha.1 or sc0rdev/v0.4.0-beta.1 only after reviewing the relevant component and its release authorization.
