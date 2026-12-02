import sys
from pathlib import Path

# Make tests/helpers.py importable as "helpers".
sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _private_cache(tmp_path_factory, monkeypatch):
    """The editor's autosave copies and recent-files list go to a temporary folder, never the user's cache."""
    monkeypatch.setenv("OPENDOCS_HWP_CACHE", str(tmp_path_factory.mktemp("cache")))
