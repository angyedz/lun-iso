import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "stage_efi", Path(__file__).parents[1] / "scripts/stage-efi-iso.py")
efi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(efi)


class StageTests(unittest.TestCase):
    def test_exact_source_and_separate_boot_args(self):
        for mode, name in (("GRAPH", "graphical"), ("TTY", "tty")):
            config = efi.launcher_config(mode, "f" * 64)
            self.assertIn("if search --no-floppy --file --set=lunara_media /.lunara/" + "f" * 64, config)
            self.assertIn("linux ($lunara_media)/casper-" + "f" * 64 + "/vmlinuz ", config)
            self.assertIn("live-media-path=/casper-" + "f" * 64, config)
            self.assertIn("initrd ($lunara_media)/casper-" + "f" * 64 + "/initrd && boot", config)
            self.assertIn("lunara.install=" + name, config)
            self.assertNotIn("chainloader", config)
            probe = efi.launcher_config(mode, "f" * 64, True)
            self.assertIn("LUNISO_EFI_PROBE_" + mode, probe)
            self.assertNotIn("linux ", probe)
        self.assertIn("systemd.unit=multi-user.target", efi.ARGS["TTY"])
        self.assertNotIn("systemd.unit=", efi.ARGS["GRAPH"])

    def test_no_special_file_reads_or_output_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("application", "existing"):
                (root / name).write_bytes(b"fixture")
            with self.assertRaisesRegex(ValueError, "already exists"):
                efi.stage(root, root / "application", root / "existing", None)
            self.assertEqual((root / "existing").read_bytes(), b"fixture")
            (root / "link").symlink_to(root / "application")
            with self.assertRaises(OSError):
                efi.copy_digest(root / "link", root / "output")
            os.mkfifo(root / "fifo")
            with self.assertRaisesRegex(ValueError, "ordinary"):
                efi.copy_digest(root / "fifo", root / "output")
