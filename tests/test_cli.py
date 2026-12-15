import json
from pathlib import Path
import subprocess as sp
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "luniso"


class LunisoTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "source"
        self.src.mkdir()
        (self.src / "config").mkdir()
        (self.src / "config/packages.list").write_text("python3\n")
        (self.src / "config/desktop-packages.list").write_text("python3\nkde-plasma-desktop\n")
        (self.src / "scripts").mkdir()
        (self.src / "scripts/build-iso.sh").write_text("""#!/bin/bash
set -eu
test "$SOURCE_DATE_EPOCH" -gt 0
test ! -e ignored-working-copy
case "$1" in
  base) dist=dist; iso=lunara-amd64.iso;;
  installer-admission) dist=dist/installer-admission; iso=lunara-installer-admission-amd64.iso;;
esac
mkdir -p "$dist"
printf '%s\n' "$SOURCE_DATE_EPOCH" > "$dist/$iso"
(cd "$dist" && sha256sum "$iso" > SHA256SUMS)
if [[ $1 == installer-admission ]]; then
    printf '{}\n' > "$dist/payload-manifest.json"
    cat config/desktop-packages.list config/packages.list
else
    cat config/packages.list
fi | sort -u | awk '{print $0 "\\t1"}' > "$dist/packages.tsv"
""")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "-qm", "seed trusted backend fixture")
        self.commit = self.git("rev-parse", "HEAD").strip()
        (self.src / "ignored-working-copy").touch()
        (self.src / "config/packages.list").write_text("must-not-copy\n")
        self.profile = self.root / "profile.json"
        self.cfg = {"schema": 1, "name": "test", "preset": "base", "source_commit": self.commit,
                    "extra_packages": ["htop"]}
        self.out = self.root / "output"

    def git(self, *args):
        return sp.check_output(["git", "-C", str(self.src), *args], text=True)

    def cli(self, action, *args, status=0):
        result = sp.run([str(CLI), action, *map(str, args)], capture_output=True, text=True)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def write(self):
        self.profile.write_text(json.dumps(self.cfg))

    def test_base_plan_build_verify_and_detect_tamper(self):
        self.write()
        args = (self.profile, "--source", self.src)
        plan = json.loads(self.cli("plan", *args).stdout)
        self.assertEqual(plan["requested_packages"], ["htop", "python3"])
        self.assertFalse(plan["tested_boot"])
        self.assertFalse(self.out.exists())
        self.cli("build", *args, "--out", self.out)
        self.cli("verify", self.out)
        self.assertEqual((self.src / "config/packages.list").read_text(), "must-not-copy\n")
        self.cli("build", *args, "--out", self.out, status=1)
        (self.out / "lunara-amd64.iso").write_text("tampered")
        self.cli("verify", self.out, status=1)

    def test_admission_stages_separate_payload_manifest(self):
        self.cfg["preset"] = "installer-admission"
        self.write()
        self.cli("build", self.profile, "--source", self.src, "--out", self.out)
        self.assertTrue((self.out / "payload-manifest.json").is_file())
        self.cli("verify", self.out)
        (self.out / "payload-manifest.json").unlink()
        self.cli("verify", self.out, status=1)

    def test_refuses_untrusted_shape(self):
        for name in ("--allow-unauthenticated", "../foo", "python3", "pkg=1", "pkg:all"):
            self.cfg["extra_packages"] = [name]
            self.write()
            self.cli("plan", self.profile, "--source", self.src, status=1)
        self.cfg["extra_packages"] = []
        self.cfg["source_commit"] = self.commit[:8]
        self.write()
        self.cli("plan", self.profile, "--source", self.src, status=1)
        self.profile.write_text('{"schema":1,"schema":1}')
        self.cli("plan", self.profile, "--source", self.src, status=1)
