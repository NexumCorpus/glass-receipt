"""Five offline checks through the public CLI, with temporary copies only."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLE = HERE / "bundle-protoprimer-143"
ROOT = "209eab8facfd85798cd08f557224e48a55bf3ba76982f814568b1c0a49658be2"


def write_copy(bundle, edits=None, omit=()):
    """Make a modified test fixture and independently rebuild its manifest."""
    bundle.mkdir()
    lines = []
    for source in sorted(BUNDLE.rglob("*"), key=lambda p: p.as_posix().casefold()):
        name = source.relative_to(BUNDLE).as_posix()
        if not source.is_file() or name == "MANIFEST.sha256" or name.startswith(omit):
            continue
        dest = bundle / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        if edits and name in edits:
            before, after = edits[name]
            if before not in data:
                raise ValueError(f"missing edit marker in {name}")
            data = data.replace(before, after, 1)
        dest.write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
    manifest = "".join(lines).encode("utf-8")
    (bundle / "MANIFEST.sha256").write_bytes(manifest)
    return hashlib.sha256(manifest).hexdigest()


def main():
    cases = [
        ("original", BUNDLE, ROOT, "VERIFIED", "PASS", "PASS", 53),
        ("count changed", "count", ROOT, "NOT VERIFIED", "FAIL", "FAIL", 53),
        ("prose changed without pin", "prose", None, "CONSISTENT", "PASS", "NOT CHECKED", 53),
        ("same prose with original pin", "prose", ROOT, "NOT VERIFIED", "PASS", "FAIL", 53),
        ("all evidence omitted, matching new pin", "empty", None, "NOT VERIFIED", "FAIL", "PASS", 0),
    ]
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        write_copy(path / "count", {"report.md": (b"| 1462 pass |", b"| 1463 pass |")})
        write_copy(path / "prose", {"report.md": (b"Correct, minimal", b"Correct, elegant")})
        empty_root = write_copy(path / "empty", omit=("evidence/",))
        for name, folder, pin, verdict, replay, root, checked in cases:
            if folder == "empty":
                pin = empty_root
            cmd = [sys.executable, "-I", str(HERE / "verify.py"), "--bundle", str(path / folder), "--json"]
            proc = subprocess.run(cmd + (["--root", pin] if pin else []), capture_output=True, text=True)
            result = json.loads(proc.stdout)
            ok = (proc.returncode == (1 if verdict == "NOT VERIFIED" else 0)
                  and (result["verdict"], result["replay"], result["root_check"], result["checked"])
                  == (verdict, replay, root, checked) and result["integrity"] == "PASS")
            failed += not ok
            print(f"{'ok' if ok else 'FAIL'}  {name}: {result['verdict']}, "
                  f"replay {result['replay']} ({result['checked']}/{result['expected']}), "
                  f"root {result['root_check']}")
            if folder == "count" and result["errors"]:
                print(f"    {result['errors'][0]}")
            if not ok:
                print(result["errors"][:3], proc.stderr)
    print("SELFTEST:", "FAIL" if failed else "PASS")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
