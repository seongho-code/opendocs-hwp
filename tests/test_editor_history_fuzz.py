"""Odd bodies (fuzz style) for the 문서 이력 endpoints and the privacy flag of the save: a 400 or a clean answer, never a 500, the file
stays valid, a refused request leaves the adapter as it was, and the session keeps working."""

from __future__ import annotations

import random

import pytest

from opendocs_hwp import history as H
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_history import FORMATS, opened, save_version, server  # noqa: F401  (fixtures)
from test_editor_server import request

ODD = [None, True, False, 0, 1, -1, 2, 10**12, 1.5, "", "x", "1", "\x00", "\ud800", "a" * 3000, [], [1], {}, {"a": 1}, "<script>"]


@pytest.mark.parametrize("seed", range(4))
@FORMATS
def test_history_endpoints_with_odd_bodies_never_give_a_500(server, tmp_path, hwp, seed):
    rng = random.Random(seed * 7 + hwp)
    doc, path = opened(server, tmp_path, hwp)
    save_version(server, doc, "하나")
    held = server.session.doc(doc["id"])
    for _ in range(60):
        name = rng.choice(["list", "text", "open", "compare", "save", "delete", "clear", "nothing"])
        body = {}
        for key in ("n", "model", "description", "author", "path", "newer"):
            if rng.random() < 0.7:
                body[key] = rng.choice(ODD + ([doc["model"]] if key == "model" else []))
        if name == "clear" and rng.random() < 0.8:
            continue  # keep the history around for the other calls most of the time
        status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/history/{name}", body)
        assert status in (200, 400, 404), (name, body, status, out)
        if status != 200:
            assert isinstance(out, dict) and out.get("error"), (name, status, out)
        assert held.restore_failures == 0
        errs = validate_hwp(path.read_bytes()) if hwp else validate_hwpx(path.read_bytes())
        assert [i for i in errs if i.severity == "error"] == []
        assert H.list_versions(H.open_bytes(path.read_bytes())) is not None
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"]})
    assert status == 200


@pytest.mark.parametrize("value", ODD)
def test_a_save_with_an_odd_privacy_value_is_a_200_or_a_400(server, tmp_path, value):
    doc, path = opened(server, tmp_path, True)
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "privacy": value})
    assert status == (200 if value is None or isinstance(value, bool) else 400), out
    if status == 400:
        assert out["error"]
    assert [i for i in validate_hwp(path.read_bytes()) if i.severity == "error"] == []
