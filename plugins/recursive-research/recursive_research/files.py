"""Small file helpers."""
import hashlib
import os
import tempfile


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
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".recursive-research-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8", "surrogateescape"))
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        os.unlink(temp)
        raise
