# Dark Sc0r Studio

Open **Start-Studio.cmd**. Keep its console open while Studio processes. If the browser does not open automatically, visit http://127.0.0.1:8765.

## Produce a video

1. In **Import Stream**, create a project and choose a production mode. Select the finished gameplay video and any matching microphone audio, vertical capture or InfoWriter log. The file picker references your files in place.
2. Set the actual local recording start and role if Studio cannot infer them from the filename. Choose **Produce Episode**.
3. In **Voiceover Studio**, record or import the requested blocks. Use your own wording if you prefer. Saving the last block normally queues final editing automatically. Settings can switch back to **Continue Production**.
4. Review the video, captions and QA in **Episodes**, plus Shorts, thumbnails and publishing copy. Approve locally when satisfied and upload through your platform. The publishing files are drafts until checked.

The file picker references existing recordings in place, while drag-and-drop copies files into Studio.

A diagnostic preview means Studio needs stronger footage evidence before it can produce an edit. Check the recording time and marker log rather than approving the preview.

## Ollama and Whisper

In **Settings**, open **Local AI**. The endpoint defaults to `http://127.0.0.1:11434`. **Test connection** refreshes the installed model list. Select a model and use **Test inference** to check model loading and a real response separately. The inference timeout is in seconds. **Save settings** applies the endpoint and model to production. Studio checks Ollama before analysis and describes any fallback in the project.

The current installation includes local Whisper and Qwen. Studio starts the existing Ollama executable when analysis needs it and the default endpoint has no listener. Alternate endpoints must be local loopback addresses.

## Automatic imports

In **Settings**, enter one watched folder per line. You can label a dedicated source by using a role and vertical bar before its path, for example `clean | D:/OBS/Clean`. Roles include clean, vod, vertical, replay, microphone, and game_audio. Set the InfoWriter folder separately. Enable file detection and choose whether production starts after import. Studio waits for stable, closed files and checks the readable end. Files already present at the first scan can be imported manually.

Choose **Low resource**, idle-only, or overnight processing when appropriate. Desktop notifications work while Studio is open in a supported browser. Jobs persist at checkpoints.

## Preferences, revisions and outputs

- Edit series details and creator preferences in **Settings**. Add an optional confirmed milestone or unfinished goal at approval for future narration drafts. Repeated approved revisions can update future defaults. The preferences screen can reset that history.
- Try *Shorten the intro*, *Remove clip 2*, *Add more building progress*, *Reduce music volume*, or *Find a better thumbnail*. With a clip selected, use *Replace this clip*. To correct caption text, use `In captions, replace "a notion" with "an ocean"`. Use *Undo* or restore an earlier saved version from the review screen.
- Add explicitly approved local music in **Settings**, with the license, attribution and allowed platforms. Enable it on the project if desired. Studio retains a music-free export. Shorts include clean and captioned copies when audio is available, with separate caption files and metadata.
- Series templates can use `{{title}}`, `{{series}}`, `{{description}}`, `{{twitch}}`, and `{{discord}}`.

## Project management and Script Studio

The Project Library can rename or archive an episode and duplicate its configuration into a new episode. Clean cache shows its targets first. Permanent deletion names the project and previews its targets. If a project holds imported copies or voiceovers, archive it to preserve those files. Archived projects can be restored.

Script Studio works with an empty project list. Choose a format and enter a brief, then queue generation. Open the saved result in Script Studio to edit sections, regenerate one section, or request alternatives. Reference text is limited to 12,000 characters. Export a saved TXT or Markdown copy, or attach the draft to an existing episode.

## Setup and updates

If refreshing dependencies, run **Setup-Studio.ps1** in PowerShell. It uses uv or an existing Python 3.12 environment and downloads the open Whisper model only if its local files are missing. Keep `Data`, `Models` and the referenced source recordings when updating.

See **DEVELOPMENT_STATUS.md** for test evidence and current limitations.
