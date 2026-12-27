# Dark Sc0r Studio

A Windows desktop workflow for turning local recordings into reviewable episodes and vertical Shorts. The local web interface includes project management, a music library, and a standalone Script Studio.

**Status:** beta. The core workflow has passed short real-media tests. Full unattended multi-hour production still needs validation.

## Start

Install Python 3.12 or uv and FFmpeg with FFprobe. Put the media tools on PATH, in a local `Tools/` folder, or set `STUDIO_FFMPEG_DIR`. Run `Setup-Studio.ps1`, then `Start-Studio.cmd`. Optional local services are Ollama and faster-whisper. To also install the English Whisper model, run setup with `-WithWhisper`.

See [START_HERE.md](START_HERE.md), [CHANGELOG.md](CHANGELOG.md), and [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).

## Test and package

- `python -m unittest discover -s tests -v`
- `node --check web/app.js` and `node --check web/workspace.js`
- `python tools/build_release.py --out dist`

Media and live-model tests are opt-in. CI uses fixtures and mocks. Tests and packages exclude local media, settings, model weights and databases.

License selection is pending. See [LICENSE-PENDING.md](LICENSE-PENDING.md).
