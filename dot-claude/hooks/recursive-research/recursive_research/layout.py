"""Decide where the READMEs and Markdown copies go: in the folder itself, or in a separate context folder."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from . import files

STATE_DIR = ".recursive-research"
CONTEXT_DIR = ".context"
MEMORY_DIR = "memories"  # in the context folder, where the agent-memory plugin keeps an agent's own notes


class LayoutError(Exception):
    """The folder cannot be set up as asked. The message says why."""


@dataclass
class Layout:
    root: Path
    out: Path

    @property
    def mirror(self):
        """True when everything is written to a context folder, and nothing beside the originals."""
        return self.out != self.root

    @property
    def start(self):
        """The page to read first."""
        return self.out / ("index.md" if self.mirror else "README.md")

    @property
    def state(self):
        return self.out / STATE_DIR


def outside(root):
    """The context folder for a folder whose own .context would be uploaded by a sync app."""
    return Path.home() / STATE_DIR / f"{root.name}-{files.digest(str(root))[:8]}"


def existing(root):
    """How this folder was set up by an earlier run, if it was."""
    for out in (root / CONTEXT_DIR, outside(root), root):
        if (out / STATE_DIR).is_dir() and out != Path.home():
            return Layout(root, out)
    return None


def choose(root, context, share):
    now = existing(root)
    if now:
        if (context or share) and not now.mirror:
            raise LayoutError("this folder has READMEs beside its files. Run --clean first, then --context.")
        if share and now.out != root / CONTEXT_DIR:
            raise LayoutError("this folder's context is kept outside it. Run --clean first, then --share-context.")
        return now
    service = sync_service(root)
    if share or (context and not service):
        out = root / CONTEXT_DIR
        if out.is_symlink() or (out.exists() and [p.name for p in out.iterdir()] != [MEMORY_DIR]):
            raise LayoutError(f"there is already a {CONTEXT_DIR} folder here that this tool did not make.")
        return Layout(root, root / CONTEXT_DIR)
    if service:
        return Layout(root, outside(root))
    return Layout(root, root)


def covering(path):
    """The context that covers this path, whether the path is an original or already inside the context folder."""
    home = Path.home() / STATE_DIR
    for folder in (path, *path.parents):
        if folder.name == CONTEXT_DIR and (folder / STATE_DIR).is_dir():
            return Layout(folder.parent, folder)
        if folder.parent == home and (folder / STATE_DIR / "source").is_file():
            return Layout(Path(files.read(folder / STATE_DIR / "source")), folder)
        layout = existing(folder)
        if layout and layout.mirror:
            return layout
    return None


def _known(where):
    return Path.home() / STATE_DIR / "known" / files.digest(f"{where.root}\n{where.out}")[:16]


def remember(where):
    """Note that someone set up this context on this computer. The hooks act only on those, not on downloaded ones."""
    if where.mirror:
        _known(where).parent.mkdir(parents=True, exist_ok=True)
        files.write(_known(where).resolve(), str(where.root))


def is_known(where):
    return where.mirror and _known(where).is_file()


def forget(where):
    _known(where).unlink(missing_ok=True)


def sync_service(root):
    """The name of the app that uploads this folder, if one does."""
    home = Path.home()
    places = [(home / "Library/Mobile Documents", "iCloud Drive"), (home / "Dropbox", "Dropbox")]
    places += [(Path(os.environ[k]), "OneDrive") for k in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")
               if os.environ.get(k)]
    places += [(Path(p), "OneDrive or SharePoint") for p in _windows_mounts()]
    mac = home / "Library/CloudStorage"
    if mac in root.parents:
        return root.relative_to(mac).parts[0].split("-")[0]
    for place, name in places:
        if place == root or place in root.parents:
            return name
    return None


def _windows_mounts():
    """Synced SharePoint libraries on Windows sit in ordinary-looking folders, which only the registry names."""
    if sys.platform != "win32":
        return []
    import winreg
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SyncEngines\Providers\OneDrive") as key:
            for n in range(winreg.QueryInfoKey(key)[0]):
                with winreg.OpenKey(key, winreg.EnumKey(key, n)) as mount:
                    found.append(winreg.QueryValueEx(mount, "MountPoint")[0])
    except OSError:
        pass
    return found
