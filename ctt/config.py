"""Paths and layered TOML config (defaults shipped in the repo, overridden per user)."""
import contextlib
import os
import tempfile
import time
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULTS_DIR = REPO_ROOT / "defaults"


def ctt_home():
    """Per-user folder for the user's own policy, prices and reports."""
    return Path(os.environ.get("CTT_HOME") or Path.home() / ".claude" / "claude-token-tools")


def long_path(path):
    """`path` as a Path that Windows opens past 260 characters (the `\\\\?\\` form); unchanged elsewhere.

    A session opened without a folder lives in a project folder whose name alone is ~190 characters, so its
    subagent transcripts sit past MAX_PATH: without this they are neither listed nor opened, and every figure
    read from them (per-agent tokens, agent budgets, delegation, reports) silently comes out as zero."""
    if os.name != "nt":
        return Path(path)
    text = os.path.abspath(str(path))
    if text.startswith("\\\\?\\"):
        return Path(text)
    if text.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + text[2:])
    return Path("\\\\?\\" + text)


def projects_dir():
    """Where Claude Code keeps session transcripts."""
    return Path(os.environ.get("CTT_CLAUDE_PROJECTS") or Path.home() / ".claude" / "projects")


def reports_dir():
    return ctt_home() / "reports"


def load_toml(path):
    with open(path, "rb") as handle:
        return tomllib.load(handle)


def deep_merge(base, override):
    """Merge override into base; nested tables merge, anything else is replaced."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_layered(file_name, explicit=None):
    """defaults/<file_name>, then the user's copy in ctt_home() (or an explicit file) on top."""
    data = load_toml(DEFAULTS_DIR / file_name)
    override = Path(explicit) if explicit else ctt_home() / file_name
    if override.exists():
        data = deep_merge(data, load_toml(override))
    return data


def write_atomic(path, text, encoding="utf-8", newline=None):
    """Write `text` to `path` so a reader sees either the old file or the whole new one, never half of it
    (0.24.0: parallel `ship-step` calls left the run's JSON empty or doubled). Windows refuses the replace while
    another process has the file open, so it is retried for a moment before giving up."""
    path = Path(path)
    if path.is_symlink():  # a dotfiles link stays a link: the file it points to is the one rewritten
        path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as handle:
            handle.write(text)
        with contextlib.suppress(OSError):  # keep the old file's permissions (mkstemp makes it owner-only)
            os.chmod(temp, path.stat().st_mode & 0o7777)
        for wait in (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, None):
            try:
                os.replace(temp, path)
                return path
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
    return path


_HELD = {}


@contextlib.contextmanager
def file_lock(path, timeout=30.0):
    """An exclusive lock between processes on `path` (a side file `<path>.lock`), re-entrant within one process,
    for read-modify-write of a shared state file. TimeoutError after `timeout` seconds."""
    lock = Path(f"{path}.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock.resolve())  # the same key however the path was spelled, so a nested call re-enters
    if _HELD.get(key):
        _HELD[key] += 1
        try:
            yield
        finally:
            _HELD[key] -= 1
        return
    handle = open(lock, "a+b")
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"đang có tiến trình khác giữ {lock}; thử lại sau") from None
                time.sleep(0.02)
        _HELD[key] = 1
        try:
            yield
        finally:
            _HELD.pop(key, None)
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()
