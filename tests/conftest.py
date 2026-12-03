import sys
from pathlib import Path

# Make tests/helpers.py importable as "helpers".
sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _session_cache(tmp_path_factory):
    """Servers made by module- or session-scoped fixtures are built before any function fixture runs, so the cache
    folder has to be private for the whole run too: otherwise they write autosave copies and the recent-files list
    into the user's real cache, and test runs in parallel (other worktrees) race on that one recent.json."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("OPENDOCS_HWP_CACHE", str(tmp_path_factory.mktemp("cache-session")))
        mp.setenv("OPENDOCS_HWP_TEMPLATES", str(tmp_path_factory.mktemp("templates-session")))
        yield


@pytest.fixture(autouse=True)
def _private_cache(_session_cache, tmp_path_factory, monkeypatch):
    """The editor's autosave copies and recent-files list go to a temporary folder, never the user's cache."""
    monkeypatch.setenv("OPENDOCS_HWP_CACHE", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture(autouse=True)
def _private_templates(tmp_path_factory, monkeypatch):
    """The user's 문서마당 (templates) folder is a temporary one, never ``~/.opendocs-hwp``."""
    monkeypatch.setenv("OPENDOCS_HWP_TEMPLATES", str(tmp_path_factory.mktemp("templates")))


@pytest.fixture(autouse=True)
def _old_memo_layout(monkeypatch):
    """The HWP 5.0 writer refuses new memos (한글 rejected the guessed layout); the tests that look at memos in HWP
    files need them as older versions wrote them, so the guessed layout is switched on, except in the refusal tests."""
    monkeypatch.setattr("opendocs_hwp.app.memo.WRITE_HWP5", True)
