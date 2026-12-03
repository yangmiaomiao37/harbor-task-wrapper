"""Check the authored ForgeGraph package without running any fixture."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys


FILES = ("BRIEF.md", "instruction.md", "SPECIFICATION.md", "public_cases.json",
         "AUTHOR_NOTES.zh-CN.md", "check_draft.py", "tests/test_draft.py")
ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
COMPONENT = re.compile(r"[A-Za-z0-9_.-]+")
RESERVED = {"forge.json", "out", ".forge"}
STATUSES = {"built", "cached", "restored", "failed", "skipped"}


class Invalid(ValueError):
    """A draft structure violates the authoring format."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def reject_constant(token):
    raise Invalid(f"invalid JSON number {token}")


def check_strings(value):
    if isinstance(value, str):
        value.encode("utf-8")  # Includes strings decoded from JSON surrogate escapes.
    elif isinstance(value, dict):
        for key, item in value.items():
            check_strings(key)
            check_strings(item)
    elif isinstance(value, list):
        for item in value:
            check_strings(item)


def headings(document):
    ids = set()
    fence = None
    for line in document.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            continue
        match = re.match(r"^ {0,3}#{1,6}[ \t]+(R[0-9]{2,})\b", line)
        if match:
            rid = match[1]
            require(rid not in ids, f"duplicate requirement heading {rid}")
            ids.add(rid)
    require(ids, "no requirement headings in SPECIFICATION.md")
    return ids


def fields(obj, required, optional=()):
    require(isinstance(obj, dict), "expected an object")
    missing = set(required) - obj.keys()
    extra = obj.keys() - set(required) - set(optional)
    require(not missing and not extra, f"incorrect fields (missing {sorted(missing)}, extra {sorted(extra)})")


def distinct_strings(value, label):
    require(isinstance(value, list) and value, f"expected nonempty {label} array")
    require(all(isinstance(item, str) and item for item in value), f"invalid {label} string")
    require(len(set(value)) == len(value), f"duplicate {label}")


def file_path(path, *, workspace=False, expected=False):
    require(isinstance(path, str) and path, f"invalid file path {path!r}")
    if expected and path == "forge.json":
        return
    components = path.split("/")
    if workspace and components[0] == "out":
        components = components[1:]
    require(components and components[0] not in RESERVED, f"reserved file path {path!r}")
    require(all(COMPONENT.fullmatch(part) and part not in (".", "..") for part in components),
            f"invalid file path {path!r}")


def compile_script(path, source):
    try:
        compile(source.encode("utf-8"), path, "exec", dont_inherit=True)
    except (ValueError, SyntaxError) as exc:
        raise Invalid(f"invalid Python fixture {path!r}: {exc}") from exc


def file_map(mapping, *, expected=False):
    require(isinstance(mapping, dict), "expected file mapping")
    for path, content in mapping.items():
        file_path(path, workspace=True, expected=expected)
        if expected and content is None:
            continue
        require(isinstance(content, str), f"expected file text for {path!r}")
        parts = path.split("/")
        for end in range(1, len(parts)):
            ancestor = "/".join(parts[:end])
            require(ancestor not in mapping, f"{ancestor!r} conflicts with file {path!r}")
        if not expected and path.endswith(".py"):
            compile_script(path, content)


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def event_shape(events, names):
    fields(events, ("ids", "peak", "before"))
    ids = events["ids"]
    distinct_strings(ids, "event IDs")
    require(set(ids) <= names, "unknown event ID")
    peak = events["peak"]
    require(isinstance(peak, list) and len(peak) == 2
            and all(integer(n, 1, len(ids)) for n in peak) and peak[0] <= peak[1],
            "invalid event peak interval")
    require(isinstance(events["before"], list), "expected event pair array")
    seen = set()
    for pair in events["before"]:
        require(isinstance(pair, list) and len(pair) == 2 and all(name in ids for name in pair)
                and pair[0] != pair[1], "invalid event pair")
        edge = tuple(pair)
        require(edge not in seen, "duplicate event pair")
        seen.add(edge)


def check_step(step, names, targets):
    require(isinstance(step, dict), "expected step object")
    op = step.get("op")
    operands = {"build": (), "trace": (), "write": ("path", "text"), "touch": ("path",),
                "delete": ("path",), "damage": ("target", "member", "mode")}
    require(isinstance(op, str) and op in operands, f"unknown operation {op!r}")
    required = ("op", "expect") + operands[op]
    if op == "damage" and step.get("mode") == "overwrite":
        required += ("text",)
    fields(step, required, ("jobs", "select"))
    if "jobs" in step:
        require(integer(step["jobs"], 1, 256), "jobs outside integer range")
    if "select" in step:
        require(isinstance(step["select"], list) and all(
            isinstance(name, str) and ID.fullmatch(name) for name in step["select"]), "invalid selectors")
    if "path" in step:
        file_path(step["path"], workspace=True)
    if "text" in step:
        require(isinstance(step["text"], str), "expected text operand")
    if op == "damage":
        file_path(step["member"])
        require(step["mode"] in ("delete", "overwrite"), "invalid damage mode")
        require(any(t["id"] == step["target"] and isinstance(t.get("outputs"), list)
                    and step["member"] in t["outputs"] for t in targets), "unknown damage target/member")

    expect = step["expect"]
    required = ("exit_code", "statuses", "files")
    fields(expect, required + (("events",) if op == "trace" else ()))
    require(integer(expect["exit_code"], 0, 255), "invalid integer exit_code")
    statuses = expect["statuses"]
    require(isinstance(statuses, dict) and statuses.keys() <= names, "invalid status target mapping")
    require(all(isinstance(value, str) and value in STATUSES for value in statuses.values()),
            "unknown status value")
    require(expect["exit_code"] != 2 or not statuses, "validation failure cannot report targets")
    file_map(expect["files"], expected=True)
    if op == "trace":
        event_shape(expect["events"], names)


def check_case(case, requirements):
    fields(case, ("id", "requirement_ids", "initial_files", "manifest", "steps"))
    require(isinstance(case["id"], str) and case["id"], "expected nonempty case ID")
    refs = case["requirement_ids"]
    distinct_strings(refs, "requirement IDs")
    missing = set(refs) - requirements
    require(not missing, f"undefined requirement references {sorted(missing)}")
    initial = case["initial_files"]
    file_map(initial)
    manifest = case["manifest"]
    require(isinstance(manifest, dict) and isinstance(manifest.get("targets"), list),
            "manifest requires a targets array")
    targets = manifest["targets"]
    names = set()
    # Engine-negative examples still supply real, declared public helpers.
    for target in targets:
        require(isinstance(target, dict) and isinstance(target.get("id"), str)
                and ID.fullmatch(target["id"]), "expected public target ID")
        names.add(target["id"])
        argv = target.get("argv")
        require(isinstance(argv, list) and len(argv) >= 2 and argv[0] == "python3"
                and all(isinstance(arg, str) and "\0" not in arg for arg in argv), "invalid fixture argv")
        helper = argv[1]
        file_path(helper)
        require(helper.endswith(".py") and helper in initial, f"missing Python helper {helper!r}")
        require(isinstance(target.get("inputs"), list) and helper in target["inputs"],
                f"undeclared helper {helper!r}")
    require(isinstance(case["steps"], list) and case["steps"], "expected nonempty steps")
    for i, step in enumerate(case["steps"], 1):
        try:
            check_step(step, names, targets)
        except Invalid as exc:
            raise Invalid(f"step {i}: {exc}") from exc


def validate(root):
    for name in FILES:
        path = root / name
        require(path.is_file() and path.read_bytes().strip(), f"missing or empty file {name}")
    requirements = headings((root / "SPECIFICATION.md").read_text(encoding="utf-8"))
    cases = json.loads((root / "public_cases.json").read_bytes().decode("utf-8"),
                       object_pairs_hook=unique_object, parse_constant=reject_constant,
                       parse_float=Decimal)
    check_strings(cases)
    require(isinstance(cases, list) and len(cases) >= 10, "expected at least ten cases")
    ids = set()
    for i, case in enumerate(cases, 1):
        try:
            check_case(case, requirements)
            require(case["id"] not in ids, f"duplicate case ID {case['id']!r}")
            ids.add(case["id"])
        except Invalid as exc:
            label = case.get("id") if isinstance(case, dict) else i
            raise Invalid(f"case {label!r}: {exc}") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft_root", nargs="?", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    try:
        validate(args.draft_root)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"Invalid draft: {exc}", file=sys.stderr)
        return 1
    print("Draft structure passes. Structural checks establish neither engine behavior nor benchmark quality.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
