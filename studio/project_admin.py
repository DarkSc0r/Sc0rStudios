from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import core, jobs

CLEAN_FOLDERS = {"Cache", "Logs"}
KEEP_SOURCE = {"Incoming", "Voiceovers"}


def idle(project_id: str):
    if any(job["state"] in jobs.ACTIVE for job in jobs.list_jobs(project_id)):
        raise ValueError("Wait for the running project operation to finish")


def inventory(root: Path):
    for directory, folders, files in os.walk(root, followlinks=False):
        base = Path(directory)
        for name in [*folders, *files]:
            path = base / name
            info = path.lstat()
            if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("Project contains a link or junction. Review it before removing files.")
        for name in files:
            yield base / name


def change(project_id: str, action: str, title: str = "", confirm: str = ""):
    # Share the job lock so a render cannot start between validation and removal.
    with jobs._guard:
        idle(project_id)
        data = core.project(project_id)
        root = core.project_path(project_id).resolve()
        if not root.is_relative_to(core.PROJECTS.resolve()) or root.name != project_id:
            raise ValueError("Project folder is outside Studio storage")
        if action == "rename":
            if not title.strip():
                raise ValueError("Enter a project name")
            data["title"] = title.strip()[:150]
        elif action == "duplicate":
            duplicate = core.create_project(data["series_id"], title.strip() or data["title"] + " copy",
                                            data.get("mode", "full_package"))
            for key in ("music_enabled", "music_gain", "thumbnail_max_words", "thumbnail_frame_fraction"):
                if key in data:
                    duplicate[key] = data[key]
            core.save_project(duplicate)
            return duplicate
        elif action in {"archive", "restore"}:
            data["archived"] = action == "archive"
        elif action in {"preview-delete", "delete", "preview-clean", "clean"}:
            cleaning = "clean" in action
            files = list(inventory(root))
            protected = [path for path in files if path.relative_to(root).parts[0] in KEEP_SOURCE]
            for project_file in core.PROJECTS.glob("*/Episodes/*/project.json"):
                project = core.read_json(project_file, {})
                for asset in project.get("assets", []):
                    source = Path(asset["path"]).resolve()
                    if source.is_relative_to(root) and source.is_file() and source not in protected:
                        protected.append(source)
            if cleaning:
                targets = [path for path in files if path not in protected and
                           (path.relative_to(root).parts[0] in CLEAN_FOLDERS or ".partial." in path.name
                            or path.name.endswith(".tmp"))]
            else:
                targets = [path for path in files if path not in protected]
            summary = {"count": len(targets), "bytes": sum(path.stat().st_size for path in targets),
                       "files": [path.relative_to(root).as_posix() for path in targets[:50]],
                       "protected": [path.relative_to(root).as_posix() for path in protected],
                       "confirmation": ("CLEAN " if cleaning else "DELETE ") + project_id}
            if action.startswith("preview"):
                return summary
            if confirm != summary["confirmation"]:
                raise ValueError("Confirm the removal after reviewing its file list")
            if cleaning:
                for path in targets:
                    path.unlink()
                return summary
            if protected:
                raise ValueError("This project holds imported media or voiceovers. Archive it to keep those files.")
            shutil.rmtree(root)
            with jobs._connect() as db:
                db.execute("DELETE FROM job_payloads WHERE id IN (SELECT id FROM jobs WHERE project_id=?)", (project_id,))
                db.execute("DELETE FROM jobs WHERE project_id=?", (project_id,))
            (core.DATA / "ClipIndex" / (project_id + ".json")).unlink(missing_ok=True)
            return summary
        else:
            raise ValueError("Unknown project operation")
        core.save_project(data)
        return data
