"""Per-user local state of the editor: autosave copies and the list of recent files.

Everything lives in one private folder (mode 0700; files 0600) under the user's cache directory
(``~/Library/Caches/opendocs-hwp`` on macOS, ``$XDG_CACHE_HOME`` or ``~/.cache`` elsewhere, ``%LOCALAPPDATA%`` on
Windows; ``OPENDOCS_HWP_CACHE`` overrides it). The real document is never touched here.

An autosave record is a JSON file named after a hash of the document's path (or of the session and document id for
a document that has no file yet)::

    {"v": 1, "name", "path", "savedAt", "session", "saves", "fileStat": [mtime_ns, size] | null, "payload": {...}}

``payload`` is whatever the browser sent (its in-memory document and bookkeeping); the server only stores it.
The keys that the model uses to name original objects belong to one server session, so a record is *usable* when
it comes from this session, or from an earlier one for a document that was not saved in between and whose file
has not changed since (the keys come out the same when the same file is read again).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

MAX_PAYLOAD = 64 * 1024 * 1024
MAX_RECENT = 20


def cache_root() -> Path:
    override = os.environ.get("OPENDOCS_HWP_CACHE")
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "opendocs-hwp"


def _private_dir(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        if (path.stat().st_mode & 0o777) != 0o700 and path.stat().st_uid == os.getuid():
            os.chmod(path, 0o700)
    except (OSError, AttributeError):
        pass
    return path


def _write_private(target: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".~", dir=target.parent)  # mkstemp creates the file with mode 0600
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def file_stat(path: Path | None) -> list[int] | None:
    try:
        st = path.stat() if path else None
    except OSError:
        return None
    return [st.st_mtime_ns, st.st_size] if st else None


class Store:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or cache_root()

    # -- autosave --

    def _dir(self) -> Path:
        return _private_dir(_private_dir(self.root) / "autosave")

    @staticmethod
    def key(path: Path | None, session: str, doc_id: str) -> str:
        ident = f"file:{path.resolve()}" if path else f"new:{session}:{doc_id}"
        return hashlib.sha256(ident.encode("utf-8", "surrogateescape")).hexdigest()[:40]

    def write(self, key: str, *, name: str, path: Path | None, session: str, saves: int, payload: dict) -> dict:
        record = {"v": 1, "name": name, "path": str(path) if path else None, "savedAt": time.time(),
                  "session": session, "saves": saves, "fileStat": file_stat(path), "payload": payload}
        data = json.dumps(record, ensure_ascii=False).encode()
        if len(data) > MAX_PAYLOAD:
            raise ValueError("the autosave copy is too large")
        _write_private(self._dir() / f"{key}.json", data)
        return {"savedAt": record["savedAt"], "size": len(data)}

    def read(self, key: str) -> dict | None:
        try:
            record = json.loads((self._dir() / f"{key}.json").read_bytes())
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) and record.get("v") == 1 and isinstance(record.get("payload"), dict) else None

    def clear(self, key: str) -> bool:
        try:
            (self._dir() / f"{key}.json").unlink()
            return True
        except OSError:
            return False

    @staticmethod
    def usable(record: dict, *, session: str, path: Path | None, saves: int) -> tuple[bool, str]:
        if record.get("session") == session:
            return True, ""
        if record.get("saves"):
            return False, "문서를 저장한 뒤 서버가 끝나 복구할 수 없습니다."
        if path is None:
            return False, "다른 실행에서 만든 새 문서입니다."
        if record.get("fileStat") != file_stat(path):
            return False, "복구본을 만든 뒤 파일이 바뀌었습니다."
        return True, ""

    # -- recent files --

    def _recent_path(self) -> Path:
        return _private_dir(self.root) / "recent.json"

    def recent(self, limit: int = 12) -> list[dict]:
        try:
            items = json.loads(self._recent_path().read_bytes())
        except (OSError, ValueError):
            return []
        out = []
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and isinstance(it.get("path"), str) and Path(it["path"]).is_file():
                out.append({"path": it["path"], "name": str(it.get("name") or Path(it["path"]).name),
                            "time": float(it.get("time") or 0)})
        return out[:limit]

    def remember(self, path: Path) -> None:
        path = path.resolve()
        items = [it for it in self.recent(MAX_RECENT) if it["path"] != str(path)]
        items.insert(0, {"path": str(path), "name": path.name, "time": time.time()})
        _write_private(self._recent_path(), json.dumps(items[:MAX_RECENT], ensure_ascii=False).encode())

    def forget_recent(self) -> None:
        try:
            self._recent_path().unlink()
        except OSError:
            pass
