"""Black-box tests for the read-only authoring CLI."""
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FILES = ("BRIEF.md", "instruction.md", "SPECIFICATION.md", "public_cases.json",
         "AUTHOR_NOTES.zh-CN.md", "check_draft.py", "tests/test_draft.py")


class DraftTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.outside = Path(temp.name)
        self.draft = self.outside / "copy"
        (self.draft / "tests").mkdir(parents=True)
        for name in FILES:
            shutil.copyfile(ROOT / name, self.draft / name)
        self.path = self.draft / "public_cases.json"
        self.cases = json.loads(self.path.read_text(encoding="utf-8"))
        self.fixture = {
            "id": "validator-test-fixture",
            "requirement_ids": [self.cases[0]["requirement_ids"][0]],
            "initial_files": {"helper.py": "raise RuntimeError('fixture executed')\n"},
            "manifest": {"targets": [{"id": "T", "argv": ["python3", "helper.py"],
                                      "inputs": ["helper.py"], "outputs": ["result"]}]},
            "steps": [{"op": "build", "expect": {
                "exit_code": 1, "statuses": {"T": "failed"}, "files": {"out/result": None}}}],
        }
        self.cases.append(self.fixture)
        self.save()
        self.check(valid=True)

    def save(self):
        self.path.write_text(json.dumps(self.cases, ensure_ascii=True), encoding="utf-8")

    def check(self, *, valid=False, implicit=False):
        # Run from outside the draft for both forms of the CLI.
        args = [sys.executable, str(self.draft / "check_draft.py")] if implicit else [
            sys.executable, str(ROOT / "check_draft.py"), str(self.draft)]
        result = subprocess.run(args, cwd=self.outside, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, valid, result.stdout + result.stderr)
        self.assertTrue((result.stdout + result.stderr).strip())
        return result

    def test_default_root_read_only(self):
        def snapshot():
            return {p.relative_to(self.draft): p.read_bytes() if p.is_file() else None
                    for p in self.draft.rglob("*")}
        before = snapshot()
        self.check(valid=True, implicit=True)
        self.assertEqual(before, snapshot())

    def test_missing_deliverable(self):
        (self.draft / "instruction.md").unlink()
        self.check()

    def test_undefined_reference(self):
        self.fixture["requirement_ids"] = ["R987654321"]
        self.save()
        self.check()

    def test_heading_removed_leaving_citations(self):
        rid = self.fixture["requirement_ids"][0]
        spec = self.draft / "SPECIFICATION.md"
        body, count = re.subn(r"(?m)^(#{1,6}\s+)" + rid + r"\b", r"\1Former " + rid,
                              spec.read_text(encoding="utf-8"))
        self.assertEqual(count, 1)
        spec.write_text(body, encoding="utf-8")
        self.check()

    def test_duplicate_heading(self):
        with (self.draft / "SPECIFICATION.md").open("a", encoding="utf-8") as spec:
            spec.write("\n### " + self.fixture["requirement_ids"][0] + " Duplicate\n")
        self.check()

    def test_duplicate_case(self):
        self.cases.append(copy.deepcopy(self.fixture))
        self.save()
        self.check()

    def test_duplicate_nested_json_key(self):
        # Dump wrote this sentinel map exactly once. Duplicate an otherwise valid key.
        text = self.path.read_text(encoding="utf-8")
        key = '"T": "failed"'
        self.assertEqual(text.count(key), 1)
        self.path.write_text(text.replace(key, key + ", " + key), encoding="utf-8")
        self.check()

    def test_initial_paths(self):
        files = self.fixture["initial_files"]
        for path in ("", "/abs", "a//b", "a/./b", "a/../b", "bad\0x", r"a\b", "D:rel",
                     "tail/", ".forge/cache/x", "helper.py/child"):
            with self.subTest(path=path):
                files[path] = ""
                self.save()
                self.check()
                del files[path]

    def test_expected_path_and_conflicts(self):
        expect = self.fixture["steps"][0]["expect"]
        for files in ({"out/../escape": None}, {"x": "", "x/y": ""}, {"x": None, "x/y": ""}):
            with self.subTest(files=files):
                expect["files"] = files
                self.save()
                self.check()

    def test_helper_declaration_and_presence(self):
        target = self.fixture["manifest"]["targets"][0]
        target["inputs"] = []
        self.save()
        self.check()
        target["inputs"] = ["helper.py"]
        del self.fixture["initial_files"]["helper.py"]
        self.save()
        self.check()

    def test_compile_unused_python_source(self):
        self.fixture["initial_files"]["unused.py"] = "def broken(\n"
        self.save()
        self.check()

    def test_expectation_shapes(self):
        original = self.fixture["steps"][0]["expect"]
        for changes in ({"exit_code": False}, {"exit_code": 256}, {"statuses": []},
                        {"statuses": {"T": "ok"}}, {"statuses": {"unknown": "failed"}},
                        {"files": {"out/result": 4}}, {"exit_code": 2}):
            with self.subTest(changes=changes):
                self.fixture["steps"][0]["expect"] = {**original, **changes}
                self.save()
                self.check()

    def test_operation_operands(self):
        for operands in ({"op": "move"}, {"op": "touch", "path": "x/../y"},
                         {"op": "write", "path": "x"}, {"op": "build", "jobs": True},
                         {"op": "damage", "target": "T", "mode": "delete", "member": "x"},
                         {"op": "build", "unused": True}):
            with self.subTest(operands=operands):
                expect = self.fixture["steps"][0]["expect"]
                self.fixture["steps"] = [{**operands, "expect": expect}]
                self.save()
                self.check()

    def test_bad_event_relations(self):
        events = next(s["expect"]["events"] for c in self.cases
                      for s in c["steps"] if s["op"] == "trace")
        events["before"].append([events["ids"][0]] * 2)
        self.save()
        self.check()

    def test_negative_graph_is_a_valid_case(self):
        self.fixture["manifest"]["targets"][0]["deps"] = ["unknown"]
        self.fixture["steps"][0]["expect"].update(exit_code=2, statuses={})
        self.save()
        self.check(valid=True)


if __name__ == "__main__":
    unittest.main()
