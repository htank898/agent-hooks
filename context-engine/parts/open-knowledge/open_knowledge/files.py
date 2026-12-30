"""Small file helpers."""
import contextlib
import hashlib
import os
import tempfile
import time


def digest(data):
    return hashlib.sha256(data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data).hexdigest()


def file_digest(path):
    sha = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            sha.update(chunk)
    return sha.hexdigest()


def read(path):
    """The text with its line endings and any undecodable bytes intact, so it can be written back unchanged."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def write(path, text):
    """Write in one step, so a stopped run never leaves half a file."""
    if path.is_symlink():
        raise OSError(f"{path} is a link, so it was left alone")
    if os.path.realpath(path.parent) != str(path.parent):
        raise OSError(f"{path.parent} leads somewhere else through a link, so nothing was written there")
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".open-knowledge-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8", "surrogateescape"))
        os.chmod(temp, mode)
        _replace(temp, path)
    except BaseException:
        os.unlink(temp)
        raise


def _replace(temp, path):
    for left in range(20, -1, -1):
        try:
            return os.replace(temp, path)
        except PermissionError:  # Windows, while another process reads it
            if os.name != "nt" or not left:
                raise
            time.sleep(0.05)


class Busy(Exception):
    """Another run is working on the same folder."""


@contextlib.contextmanager
def lock(folder):
    """Keep two runs from writing the same state. The system lets go of it if the run dies."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "lock", "a") as f:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Busy("another run is working on this folder.") from None
        yield


def read_text(path, limit=-1):
    """The text of a file in whichever Unicode encoding it uses."""
    with open(path, "rb") as f:
        data = f.read(limit)
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return data.decode(encoding, "replace")
