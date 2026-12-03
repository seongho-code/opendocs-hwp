"""Command line. Every command takes .hwpx and .hwp (5.0) files.

    opendocs-hwp validate FILE [...]             check structure and id references
    opendocs-hwp text FILE [--fields]            print the text, one line per paragraph
    opendocs-hwp fill IN OUT 이름=홍길동 [--replace OLD=NEW ...]
                                                 fill 누름틀 fields and replace text
    opendocs-hwp convert IN.hwpx OUT.hwp         write an HWPX document as HWP 5.0
    opendocs-hwp convert IN.hwp OUT.hwpx         write an HWP 5.0 document as HWPX
    opendocs-hwp convert IN OUT.hwp --distribution [--password PW] [--no-print] [--no-copy]   write a 배포용 문서
    opendocs-hwp convert OLD.hwp OUT.hwpx|.hwp   an HWP 3.0 file (found by its signature) as HWPX or HWP 5.0
    opendocs-hwp edit [FILE] [--port N] [--no-browser]
                                                 edit in the browser (local server on 127.0.0.1)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .hwp5.cfb import SIGNATURE as CFB_SIGNATURE
from .hwp5.document import HwpFile
from .hwp5.records import HwpError
from .hwp5.validate import validate_hwp
from .hwp3 import convert_ex as hwp3_convert_ex, is_hwp3
from .hwp5.writer import hwpx_to_hwp
from .hwpx.editor import HwpxFile
from .hwpx.validate import Issue, validate_hwpx


def _is_hwp5(path: str) -> bool:
    with open(path, "rb") as f:
        return f.read(8) == CFB_SIGNATURE


def _is_hwp3(path: str) -> bool:
    with open(path, "rb") as f:
        return is_hwp3(f.read(32))


def _open(path: str) -> HwpFile | HwpxFile:
    if _is_hwp3(path):
        from .hwp3 import convert

        return HwpxFile.open(convert(path))  # read-only view of the converted document
    return HwpFile.open(path) if _is_hwp5(path) else HwpxFile.open(path)


def _check(path: str) -> list[Issue]:
    return validate_hwp(path) if _is_hwp5(path) else validate_hwpx(path)


def _pairs(values: list[str], what: str) -> list[tuple[str, str]]:
    pairs = []
    for value in values:
        if "=" not in value:
            raise SystemExit(f"{what} must look like NAME=VALUE, got {value!r}")
        key, _, rest = value.partition("=")
        pairs.append((key, rest))
    return pairs


def _validate(args: argparse.Namespace) -> int:
    failed = False
    for path in args.files:
        issues = _check(path)
        errors = [i for i in issues if i.severity == "error"]
        failed = failed or bool(errors)
        status = "FAIL" if errors else "OK"
        print(f"{status} {path} ({len(errors)} error(s), {len(issues) - len(errors)} warning(s))")
        for issue in issues:
            print(f"  {issue}")
    return 1 if failed else 0


def _text(args: argparse.Namespace) -> int:
    doc = _open(args.file)
    print(doc.text)
    if args.fields:
        for name, value in doc.fields.items():
            print(f"[{name}] {value}")
    return 0


def _fill(args: argparse.Namespace) -> int:
    doc = _open(args.input)
    if Path(args.output).suffix.lower() in (".hwp", ".hwpx"):
        wanted = ".hwp" if isinstance(doc, HwpFile) else ".hwpx"
        if Path(args.output).suffix.lower() != wanted:
            print(f"{args.input} is {wanted[1:].upper()}; the output keeps that format, name it *{wanted}",
                  file=sys.stderr)
            return 1
    for name, value in _pairs(args.fields, "field"):
        try:
            doc.fields[name] = value
        except KeyError:
            print(f"no field named {name!r}; fields: {', '.join(doc.fields) or '(none)'}", file=sys.stderr)
            return 1
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    for old, new in _pairs(args.replace, "--replace"):
        count = doc.replace_text(old, new)
        print(f"replaced {old!r} {count} time(s)")
    doc.save(args.output)
    errors = [i for i in _check(args.output) if i.severity == "error"]
    print(f"wrote {args.output}" + (f" ({len(errors)} validation error(s))" if errors else ""))
    return 1 if errors else 0


def _convert_hwp3(args: argparse.Namespace, suffix: str) -> int:
    if suffix not in (".hwpx", ".hwp"):
        print("an HWP 3.0 input needs an output name ending in .hwpx or .hwp", file=sys.stderr)
        return 1
    try:
        data, warnings = hwp3_convert_ex(args.input)
        for line in warnings:
            print(f"warning: {line}", file=sys.stderr)
        if suffix == ".hwp":
            data = hwpx_to_hwp(data)
    except ValueError as exc:  # Hwp3Error and HwpError are ValueErrors
        print(f"cannot convert {args.input}: {exc}", file=sys.stderr)
        return 1
    Path(args.output).write_bytes(data)
    errors = [i for i in (validate_hwp(data) if suffix == ".hwp" else validate_hwpx(data)) if i.severity == "error"]
    print(f"wrote {args.output} (from HWP 3.0)" + (f" ({len(errors)} validation error(s))" if errors else ""))
    return 1 if errors else 0


def _convert_distribution(args: argparse.Namespace) -> int:
    """convert --distribution: write IN (.hwpx, .hwp or HWP 3.0) as an HWP 5.0 배포용 문서."""
    from .hwp5.distribution import make_distribution

    if Path(args.output).suffix.lower() != ".hwp":
        print("the output name must end in .hwp", file=sys.stderr)
        return 1
    if Path(args.output).resolve() == Path(args.input).resolve():
        print("write the 배포용 문서 to a new file, not over the source", file=sys.stderr)
        return 1
    try:
        if _is_hwp3(args.input):
            data = hwpx_to_hwp(hwp3_convert_ex(args.input)[0])
        elif _is_hwp5(args.input):
            data = HwpFile.open(args.input).to_bytes()
        else:
            data = hwpx_to_hwp(args.input)
        data = make_distribution(data, password=args.password, no_print=args.no_print, no_copy=args.no_copy)
    except HwpError as exc:
        print(f"cannot convert {args.input}: {exc}", file=sys.stderr)
        return 1
    Path(args.output).write_bytes(data)
    errors = [i for i in validate_hwp(data) if i.severity == "error"]
    print(f"wrote {args.output} (배포용 문서" + (", 인쇄 제한" if args.no_print else "") + (", 복사 제한" if args.no_copy else "")
          + ")" + (f" ({len(errors)} validation error(s))" if errors else ""))
    return 1 if errors else 0


def _convert(args: argparse.Namespace) -> int:
    if args.distribution:
        return _convert_distribution(args)
    for flag in ("password", "no_print", "no_copy"):
        if getattr(args, flag):
            print("--password, --no-print and --no-copy need --distribution", file=sys.stderr)
            return 1
    suffix = Path(args.output).suffix.lower()
    if _is_hwp3(args.input):
        return _convert_hwp3(args, suffix)
    to_hwpx = _is_hwp5(args.input)
    if to_hwpx and suffix == ".hwp":
        print(f"{args.input} is already HWP 5.0", file=sys.stderr)
        return 1
    if to_hwpx and suffix != ".hwpx":
        print("an HWP 5.0 input needs an output name ending in .hwpx", file=sys.stderr)
        return 1
    if not to_hwpx and suffix != ".hwp":
        print("the output name must end in .hwp", file=sys.stderr)
        return 1
    try:
        if to_hwpx:
            from .hwp5.to_hwpx import convert_ex

            data, warnings = convert_ex(args.input)
            for line in warnings:
                print(f"warning: {line}", file=sys.stderr)
        else:
            data = hwpx_to_hwp(args.input)
    except HwpError as exc:
        print(f"cannot convert {args.input}: {exc}", file=sys.stderr)
        return 1
    Path(args.output).write_bytes(data)
    errors = [i for i in (validate_hwpx(data) if to_hwpx else validate_hwp(data)) if i.severity == "error"]
    print(f"wrote {args.output}" + (f" ({len(errors)} validation error(s))" if errors else ""))
    return 1 if errors else 0


def _edit(args: argparse.Namespace) -> int:
    from .app.server import ApiError, run

    try:
        run(args.file, port=args.port, browser=not args.no_browser, verbose=args.verbose)
    except ApiError as exc:
        print(exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"cannot start the editor: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="opendocs-hwp")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("validate", help="check HWPX/HWP structure and id references")
    check.add_argument("files", nargs="+")
    check.set_defaults(run=_validate)

    text = sub.add_parser("text", help="print the text of an HWPX/HWP file")
    text.add_argument("file")
    text.add_argument("--fields", action="store_true", help="also list 누름틀 fields and their values")
    text.set_defaults(run=_text)

    fill = sub.add_parser("fill", help="fill 누름틀 fields and replace text, writing a new file")
    fill.add_argument("input")
    fill.add_argument("output")
    fill.add_argument("fields", nargs="*", metavar="NAME=VALUE")
    fill.add_argument("--replace", action="append", default=[], metavar="OLD=NEW")
    fill.set_defaults(run=_fill)

    convert = sub.add_parser("convert", help="convert between HWPX and HWP 5.0 (by the input kind: .hwpx -> .hwp, .hwp -> .hwpx)")
    convert.add_argument("input")
    convert.add_argument("output")
    convert.add_argument("--distribution", action="store_true",
                         help="write OUTPUT (.hwp) as a 배포용 문서 (read-only in 한글); the input may be .hwpx, .hwp or HWP 3.0")
    convert.add_argument("--password", help="with --distribution: password needed to lift the distribution")
    convert.add_argument("--no-print", action="store_true", help="with --distribution: 인쇄 제한")
    convert.add_argument("--no-copy", action="store_true", help="with --distribution: 복사 제한")
    convert.set_defaults(run=_convert)

    edit = sub.add_parser("edit", help="edit documents in the browser (local server, nothing leaves this machine)")
    edit.add_argument("file", nargs="?")
    edit.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    edit.add_argument("--no-browser", action="store_true", help="only print the address")
    edit.add_argument("--verbose", action="store_true", help="log requests")
    edit.set_defaults(run=_edit)

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
