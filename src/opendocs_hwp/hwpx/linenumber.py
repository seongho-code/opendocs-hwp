"""줄 번호 (line numbers) of a section: ``hp:secPr``'s ``hp:visibility@showLineNumber`` and ``hp:lineNumberShape``.

The setting as a dict, with the names of the file::

    {"show": bool, "restartType": 0..3, "countBy": int, "distance": HWPUNIT, "startNumber": int}

``restartType`` [참조 구현: hwpxlib LineNumberRestartType]: 1 쪽마다, 2 구역마다, 3 앞 번호에 이어서; 0 (what a section
without line numbers has) is read as 쪽마다 [추정]. ``countBy``, ``distance`` (from the text to the numbers) and
``startNumber`` 0 mean "not set". HWP 5.0 has no publicly known place for any of this.
"""

from __future__ import annotations

from . import namespaces as ns

HP = "{%s}" % ns.HP
FIELDS = ("restartType", "countBy", "distance", "startNumber")
OFF = {"show": False, "restartType": 0, "countBy": 0, "distance": 0, "startNumber": 0}
LIMITS = {"restartType": (0, 3), "countBy": (0, 100), "distance": (0, 56692), "startNumber": (0, 65535)}  # 200 mm


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def check(setting: object) -> dict:
    """The checked setting (a copy), or ``ValueError``."""
    if not isinstance(setting, dict) or not isinstance(setting.get("show"), bool):
        raise ValueError("bad line number setting")
    out = {"show": setting["show"]}
    for k in FIELDS:
        v = setting.get(k)
        low, high = LIMITS[k]
        if not isinstance(v, int) or isinstance(v, bool) or not low <= v <= high:
            raise ValueError(f"bad line number {k}: {v!r}")
        out[k] = v
    return out


def read(sec_pr) -> dict:
    """The setting of an ``hp:secPr`` element (``xml.etree``); ``OFF`` when it has none."""
    out = dict(OFF)
    if sec_pr is None:
        return out
    visibility = sec_pr.find(HP + "visibility")
    out["show"] = visibility is not None and visibility.get("showLineNumber") in ("1", "true")
    shape = sec_pr.find(HP + "lineNumberShape")
    if shape is not None:
        out.update({k: _int(shape.get(k)) for k in FIELDS})
    return out


def write(sec_pr, setting: dict) -> bool:
    """Set the setting of an ``hp:secPr``; True when the file changed."""
    if sec_pr is None or read(sec_pr) == setting:
        return False
    setting = check(setting)
    children = list(sec_pr)
    visibility = sec_pr.find(HP + "visibility")
    if visibility is None:
        visibility = sec_pr.makeelement(HP + "visibility", {})
        sec_pr.insert(next((i + 1 for i, c in enumerate(children) if c.tag == HP + "startNum"), 0), visibility)
    visibility.set("showLineNumber", "1" if setting["show"] else "0")
    shape = sec_pr.find(HP + "lineNumberShape")
    if shape is None:
        shape = sec_pr.makeelement(HP + "lineNumberShape", {})
        sec_pr.insert(list(sec_pr).index(visibility) + 1, shape)
    for k in FIELDS:
        shape.set(k, str(setting[k]))
    return True


def shown(sections: list) -> bool:
    """Whether a section of an editor model shows line numbers."""
    return any(isinstance(s.get("lineNumbers"), dict) and s["lineNumbers"].get("show") for s in sections)


def carry(data: bytes, sections: list) -> bytes:
    """``data`` (HWPX bytes) with the settings of the editor model's ``sections`` written into its sections: a
    document held as HWP 5.0 has no place for them, so they go into what is converted from it."""
    from .editor import HwpxFile

    file = HwpxFile.open(data)
    changed = False
    for section, sec in zip(file.sections, sections):
        setting = sec.get("lineNumbers")
        if setting and write(section.root.find(f".//{HP}secPr"), setting):
            file.package.mark_dirty(section.name)
            changed = True
    if not changed:
        return data
    file._sections_changed = True
    return file.to_bytes()
