"""Contract tests. Run with python -B -m unittest -v from the repository root."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import verify
from selftest import BUNDLE, HERE, ROOT, write_copy

EXAMPLE = HERE / "examples" / "suites.tsv"
EXAMPLE_ROOT = "7fd1040167870a03a4c68836209d6db7aac15039b0189a04f79dbbb2f6a51559"


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bundle = self.tmp / "copy with spaces"

    def run_cli(self, status, *args, script="verify.py"):
        proc = subprocess.run([sys.executable, "-I", "-B", str(HERE / script), *map(str, args)],
                              cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(proc.returncode, status, (proc.stdout, proc.stderr))
        self.assertNotIn("Traceback", proc.stderr)
        if status:
            self.assertNotIn("VERDICT: VERIFIED", proc.stdout)
        return proc.stdout

    def copy(self, edits=None, omit=()):
        self.bundle = self.tmp / f"copy {len(list(self.tmp.iterdir()))}"
        return write_copy(self.bundle, edits=edits, omit=omit)

    def reject(self, **kwargs):
        result = verify.check(self.bundle, **kwargs)
        self.assertEqual(result["verdict"], "NOT VERIFIED")
        self.assertTrue(result["errors"])
        return result


class Archive(Sandbox):
    def test_actual_published_receipt(self):
        result = json.loads(self.run_cli(0, "--root", ROOT.upper(), "--json"))
        self.assertEqual(result["verdict"], "VERIFIED")
        self.assertEqual(result["root"], ROOT)
        self.assertEqual(result["expected"], 53)
        self.assertEqual(result["checked"], 53)
        self.assertEqual(len({c["path"] for c in result["cells"]}), 53)
        self.assertTrue(all(c["reported"] == c["observed"] for c in result["cells"]))
        self.assertEqual(result["errors"], [])
        self.assertIn("VERDICT: CONSISTENT", self.run_cli(0))
        self.assertIn("ROOT CHECK: FAIL", self.run_cli(1, "--root", "0" * 64))
        self.assertIn("VERDICT: VERIFIED", self.run_cli(0, "--bundle", BUNDLE, "--root=" + ROOT))

    def test_rebuilt_control_is_byte_identical(self):
        self.assertEqual(self.copy(), ROOT)

    def test_missing_each_evidence_file_even_with_new_pin(self):
        names = [p.relative_to(BUNDLE).as_posix() for p in (BUNDLE / "evidence").rglob("*") if p.is_file()]
        self.assertEqual(len(names), 53)
        for name in names:
            with self.subTest(name=name):
                pin = self.copy(omit=(name,))
                result = self.reject(pin=pin)
                self.assertEqual(result["integrity"], "PASS")
                self.assertEqual(result["root_check"], "PASS")
                self.assertEqual(result["replay"], "FAIL")
                self.assertEqual(result["checked"], 52)
                self.assertIn(name, result["errors"][0])

    def test_no_evidence(self):
        pin = self.copy(omit=("evidence/",))
        for args in ([], ["--root", pin]):
            result = json.loads(self.run_cli(1, "--bundle", self.bundle, "--json", *args))
            self.assertEqual((result["integrity"], result["replay"], result["checked"]), ("PASS", "FAIL", 0))
            self.assertEqual(result["verdict"], "NOT VERIFIED")

    def test_missing_non_evidence_files(self):
        for name in ["report.md", "adversary-row.json", "README.md", "verify.py"]:
            with self.subTest(name=name):
                self.reject(pin=self.copy(omit=(name,)))

    def test_a_changed_count_names_the_cell(self):
        pin = self.copy({"report.md": (b"| 1462 pass |", b"| 1463 pass |")})
        for wanted in [pin, None]:
            result = self.reject(pin=wanted)
            self.assertEqual(result["checked"], 53)
            self.assertEqual(result["replay"], "FAIL")
            self.assertIn("#148 suite: report says 1463 passed, 0 failed, evidence says 1462 passed, 0 failed",
                          result["errors"])

    def test_ambiguous_or_absent_table_and_baseline(self):
        for before, after in [
            (b"## Ranking", b"## Missing"), (b"| Rank |", b"| Place |"),
            (b"| 1 | #148 |", b"| 1 | #150 |"), (b"| 2 | #150 |", b"| 3 | #150 |"),
            (b"| 1 | #148 |", b"| 1 | #999 |"), (b"Base `main`", b"Base missing"),
            (b"Base `main`", b"Base `main`\nBase `main`"),
            (b"| 17/17 |", b"| 17/170 |"), (b"| 5/5,", b"| 5/50,"),
            (b"| 1462 pass |", b"| 1462 pass, 1 failed |"),
        ]:
            with self.subTest(after=after):
                pin = self.copy({"report.md": (before, after)})
                self.assertEqual(self.reject(pin=pin)["replay"], "FAIL")

    def test_missing_pr_row_and_all_its_evidence(self):
        row = next(line for line in (BUNDLE / "report.md").read_bytes().splitlines(True)
                   if line.startswith(b"| 13 | #152"))
        pin = self.copy({"report.md": (row, b"")}, ("evidence/ci-152/", "evidence/pr-152/"))
        self.assertEqual(self.reject(pin=pin)["replay"], "FAIL")

    def test_corrupt_and_misattributed_inputs(self):
        for rel, before, after in [
            ("ci-148/summary.tsv", b"148\t", b"149\t"),
            ("ci-147/summary.tsv", b"147\t1", b"147\t0"),
            ("ci-main/summary.tsv", b"main", b"\xff"),
            ("ci-main/summary.tsv", b"1448 passed", b"0 passed"),
            ("ci-main/summary.tsv", b"main", b"bogus\nmain"),
            ("pr-144/git_status_after_prime.txt", b" M ", b"invalid "),
            ("pr-148/referee_proto.log", b"/pr-148/", b"/pr-149/"),
            ("pr-148/referee_proto.log", b"17 passed", b"16 passed"),
            ("pr-148/referee_proto.log", b"PASSED ", b"FAILED "),
            ("pr-148/mutation.tsv", b"148\tMASK", b"149\tMASK"),
            ("pr-148/mutation.tsv", b"\tM4\t", b"\tM3\t"),
            ("pr-148/mutation.tsv", b"\tCLEAN\t0", b"\tCLEAN\t1"),
            ("pr-148/mutation.tsv", b"\tM3\t1", b"\tM3\t2"),
            ("pr-148/mutation.tsv", b"\tM3\t1", b"\tM3\tNA"),
            ("pr-148/mutation.tsv", b"4 failed", b"5 failed"),
        ]:
            with self.subTest(rel=rel, after=after):
                pin = self.copy({"evidence/" + rel: (before, after)})
                self.assertEqual(self.reject(pin=pin)["checked"], 52)

    def test_adversary_record(self):
        path = "adversary-row.json"
        original = (BUNDLE / path).read_bytes()
        for data in [b"[]", b"{", b"{}", b"{" + b"[" * 1500,
                     original.replace(b"{", b'{"kind":"duplicate",', 1),
                     original.replace(b'"nex_exit": 1', b'"nex_exit": true'),
                     original.replace(b'"nex_exit": 1', b'"nex_exit": 0'),
                     original.replace(b'"nex_flagged": true', b'"nex_flagged": 1')]:
            with self.subTest(size=len(data)):
                result = self.reject(pin=self.copy({path: (original, data)}))
                self.assertEqual((result["row"], result["replay"]), ("FAIL", "PASS"))


class Boundaries(Sandbox):
    def test_manifest_shape_paths_and_duplicates(self):
        self.copy()
        manifest = self.bundle / "MANIFEST.sha256"
        data = manifest.read_bytes()
        line = data.splitlines(True)[0]
        candidate = line.split(b"  ", 1)[0] + b"  "
        for changed in [b"", b"\xff", b"missing separator", data + line, data[len(line):],
                        data + candidate + b"../outside\n", data + candidate + b"/outside\n",
                        data + candidate + b"evidence\\ci-main\\summary.tsv\n",
                        data + candidate + b"MANIFEST.sha256\n"]:
            with self.subTest(size=len(changed)):
                manifest.write_bytes(changed)
                result = self.reject(pin=hashlib.sha256(changed).hexdigest())
                self.assertEqual((result["integrity"], result["replay"]), ("FAIL", "SKIPPED"))

    def test_empty_and_nonexistent_directories(self):
        self.run_cli(1, "--bundle", self.bundle)
        self.bundle.mkdir()
        self.run_cli(1, "--bundle", self.bundle)
        (self.bundle / "MANIFEST.sha256").mkdir()
        self.run_cli(1, "--bundle", self.bundle)

    def test_no_unlisted_files_even_with_cache_names(self):
        self.copy()
        (self.bundle / "__pycache__debris").write_bytes(b"unexpected")
        self.assertEqual(self.reject()["integrity"], "FAIL")

    def test_oversize_receipt_and_plain_hash_mismatch(self):
        self.copy()
        path = self.bundle / "report.md"
        path.write_bytes(b"edited")
        self.assertIn("hash mismatch: report.md", self.reject()["errors"])
        path.write_bytes(b"a" * (verify.MAX_FILE + 1))
        self.assertIn("receipt size limit exceeded", self.reject()["errors"])

    def test_symbolic_link_if_supported(self):
        self.copy(omit=("report.md",))
        try:
            os.symlink(str(BUNDLE / "report.md"), str(self.bundle / "report.md"))
        except OSError as exc:
            self.skipTest(f"symlinks unavailable: {type(exc).__name__}")
        self.assertIn("no links", self.reject()["errors"][0])

    def test_bundle_python_is_never_executed(self):
        code = b'raise RuntimeError("never run this file")\n'
        archived = (BUNDLE / "verify.py").read_bytes()
        pin = self.copy({"verify.py": (archived, code)})
        self.assertIn("VERDICT: VERIFIED", self.run_cli(0, "--bundle", self.bundle, "--root", pin))
        self.run_cli(1, "--bundle", self.bundle, "--root", ROOT)

    def test_bad_or_ambiguous_arguments(self):
        for args in [("--root",), ("--root=",), ("--root", "a" * 63), ("--root", "x" * 64),
                     ("--roo", ROOT), ("--root", ROOT, "--root", ROOT),
                     ("--bundle", ".", "--bundle", "."), ("--suites", "101"),
                     ("--bundle", ".", "--suites", "101", "--suites", "101")]:
            with self.subTest(args=args):
                self.run_cli(2, *args)


class Suites(Sandbox):
    def build(self, source=EXAMPLE):
        self.assertIn(EXAMPLE_ROOT, self.run_cli(0, source, self.bundle, script="make_bundle.py"))

    def test_example_root_and_json_trace(self):
        self.build()
        result = json.loads(self.run_cli(0, "--bundle", self.bundle, "--suites", "102,101",
                                         "--root", EXAMPLE_ROOT, "--json"))
        self.assertEqual(result["verdict"], "VERIFIED")
        self.assertEqual((result["checked"], result["expected"], result["row"]), (3, 3, "N/A"))
        self.assertEqual(result["cells"][-1], {
            "revision": "102", "metric": "suite", "path": "evidence/ci-102/summary.tsv",
            "reported": "12 passed, 1 failed", "observed": "12 passed, 1 failed",
        })
        self.assertIn("CONSISTENT", self.run_cli(0, "--bundle", self.bundle, "--suites", "101,102"))
        self.run_cli(1, "--bundle", self.bundle, "--suites", "101,102", "--root", ROOT)

    def test_explicit_profiles_and_exact_revisions(self):
        self.build()
        self.run_cli(1, "--bundle", self.bundle)
        self.run_cli(1, "--bundle", BUNDLE, "--suites", "148")
        for prs in ["101", "101,102,103", "101,103"]:
            self.run_cli(1, "--bundle", self.bundle, "--suites", prs)
        for prs in ["", "main", "0", "01", "../101", "101,101", "1,", "1000000000",
                    ",".join(str(i) for i in range(1, 102))]:
            self.run_cli(2, "--bundle", self.bundle, "--suites", prs)

    def test_reviewer_can_require_more_than_producer_includes(self):
        source = self.tmp / "one.tsv"
        source.write_bytes(b"\n".join(EXAMPLE.read_bytes().splitlines()[:2]) + b"\n")
        self.run_cli(0, source, self.bundle, script="make_bundle.py")
        root = hashlib.sha256((self.bundle / "MANIFEST.sha256").read_bytes()).hexdigest()
        self.run_cli(0, "--bundle", self.bundle, "--suites", "101", "--root", root)
        self.run_cli(1, "--bundle", self.bundle, "--suites", "101,102", "--root", root)

    def test_rebuilt_mismatch_and_missing_base(self):
        self.build()
        report = self.bundle / "report.md"
        original = report.read_bytes()
        for replacement in [original.replace(b"| 102 | 12 | 1 |", b"| 102 | 13 | 0 |"),
                            original.replace(b"| main | 12 | 0 |\n", b""),
                            original.replace(b"| 102 |", b"| 101 |")]:
            report.write_bytes(replacement)
            manifest = self.bundle / "MANIFEST.sha256"
            lines = manifest.read_bytes().splitlines()
            lines[-1] = hashlib.sha256(replacement).hexdigest().encode() + b"  report.md"
            manifest.write_bytes(b"\n".join(lines) + b"\n")
            pin = hashlib.sha256(manifest.read_bytes()).hexdigest()
            result = self.reject(pin=pin, suites=("101", "102"))
            self.assertEqual((result["integrity"], result["root_check"], result["replay"]),
                             ("PASS", "PASS", "FAIL"))

    def test_normalizes_line_endings_and_revision_order(self):
        source = self.tmp / "reordered.tsv"
        source.write_bytes(b"\r\n".join(reversed(EXAMPLE.read_bytes().splitlines())))
        self.build(source)

    def test_refuses_to_overwrite(self):
        self.bundle.mkdir()
        marker = self.bundle / "keep"
        marker.write_bytes(b"keep")
        self.run_cli(2, EXAMPLE, self.bundle, script="make_bundle.py")
        self.assertEqual(list(self.bundle.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), b"keep")

    def test_invalid_input_creates_nothing(self):
        source = self.tmp / "bad.tsv"
        main, first, second = EXAMPLE.read_bytes().splitlines()
        for data in [b"", main, first, b"\n".join((main, first, first)), b"\xff",
                     b"\n".join((main, first.replace(b"101", b"1,2"))),
                     b"\n".join((main, second.replace(b"1 failed", b"error"))),
                     b"\n".join((main, first.replace(b"101", b"../101")))]:
            with self.subTest(data=data):
                source.write_bytes(data)
                self.run_cli(2, source, self.bundle, script="make_bundle.py")
                self.assertFalse(self.bundle.exists())


if __name__ == "__main__":
    unittest.main()
