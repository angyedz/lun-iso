#!/usr/bin/env python3
"""Stage a separate, unsigned, development-only El Torito UEFI image."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile


NAMES = ("vmlinuz", "initrd", "filesystem.squashfs")
BASE = ("boot=casper hostname=lunara username=lunara noprompt "
        "console=tty0 console=ttyS0,115200 ")
SERIAL_MASK = "systemd.mask=serial-getty@ttyS0.service "
ARGS = {
    "GRAPH": BASE + SERIAL_MASK + "lunara.install=graphical ---",
    "TTY": BASE + "systemd.unit=multi-user.target systemd.mask=sddm.service "
    "systemd.mask=getty@tty1.service " + SERIAL_MASK + "lunara.install=tty ---",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def open_regular(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    stream = os.fdopen(fd, "rb")
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size <= 0:
        stream.close()
        raise ValueError(f"expected a nonempty ordinary file: {path}")
    return stream


def copy_digest(source, target):
    h = hashlib.sha256()
    with open_regular(source) as src, target.open("xb") as dst:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            h.update(chunk)
            dst.write(chunk)
    return h.hexdigest()


def validate_efi(path):
    with open_regular(path) as f:
        dos = f.read(64)
        require(len(dos) == 64 and dos[:2] == b"MZ", "expected a PE/COFF EFI application")
        offset = struct.unpack_from("<I", dos, 60)[0]
        require(64 <= offset < 1024 * 1024, "invalid PE offset")
        f.seek(offset)
        pe = f.read(96)
    require(len(pe) == 96 and pe[:4] == b"PE\0\0" and
            struct.unpack_from("<H", pe, 4)[0] == 0x8664 and
            struct.unpack_from("<H", pe, 24)[0] == 0x20b and
            struct.unpack_from("<H", pe, 92)[0] == 10,
            "expected an x86-64 PE32+ EFI application")


def launcher_config(mode, marker, probe=False):
    require(mode in ARGS and len(marker) == 64 and
            all(c in "0123456789abcdef" for c in marker), "invalid launcher inputs")
    branch = ("    echo LUNISO_EFI_PROBE_" + mode + "\n    exit\n") if probe else (
        f"    if linux ($lunara_media)/casper-{marker}/vmlinuz "
        f"live-media-path=/casper-{marker} {ARGS[mode]}; then\n"
        f"        if initrd ($lunara_media)/casper-{marker}/initrd; then\n"
        "            boot\n        fi\n    fi\n"
        "    echo LUNISO_EFI_START_FAILED\n    exit\n"
    )
    return ("serial --unit=0 --speed=115200\nterminal_output console serial\n"
            "unset lunara_media\n"
            f"if search --no-floppy --file --set=lunara_media /.lunara/{marker}; then\n"
            + branch + "fi\necho LUNISO_EFI_MEDIA_NOT_FOUND\nexit\n")


def stage(payload, application, output, grub_dir, probe=False):
    require(not output.exists() and not output.is_symlink(), "output already exists")
    require(stat.S_ISDIR(payload.lstat().st_mode), "payload must be a CASPER directory")
    with tempfile.TemporaryDirectory(prefix="luniso-efi-") as work:
        root = Path(work)
        tree = root / "iso"
        casper = tree / "casper"
        casper.mkdir(parents=True)
        hashes = {name: copy_digest(payload / name, casper / name) for name in NAMES}
        marker_input = {"schema": 1, "payload_sha256": hashes, "launchers": ARGS, "probe": probe}
        marker_contents = json.dumps(marker_input, sort_keys=True, separators=(",", ":")) + "\n"
        marker = hashlib.sha256(marker_contents.encode()).hexdigest()
        casper.rename(tree / f"casper-{marker}")
        (tree / ".disk").mkdir()
        (tree / ".disk/info").write_text("LunISO development-only UEFI image\n")
        (tree / ".lunara").mkdir()
        (tree / ".lunara" / marker).write_text(marker_contents)
        boot = root / "BOOTX64.EFI"
        copy_digest(application, boot)
        validate_efi(boot)
        for mode in ARGS:
            config = root / f"{mode}.cfg"
            config.write_text(launcher_config(mode, marker, probe))
            subprocess.run(["grub-script-check", str(config)], check=True)
            args = ["grub-mkstandalone", "-O", "x86_64-efi",
                    "--modules=search search_fs_file iso9660 fat serial terminal linux boot",
                    "--locales=", "--fonts=", "-o", str(root / f"{mode}.EFI")]
            if grub_dir is not None:
                args += ["--directory", str(grub_dir)]
            subprocess.run([*args, f"boot/grub/grub.cfg={config}"], check=True)
            validate_efi(root / f"{mode}.EFI")
        esp = tree / "luniso-esp.img"
        # Fixed fresh FAT filesystem; mtools edits this ordinary image in
        # place without mounting anything or calling host EFI utilities.
        with esp.open("xb") as image:
            image.truncate(48 * 1024 * 1024)
        subprocess.run(["mformat", "-i", str(esp), "-F", "::"], check=True)
        subprocess.run(["mmd", "-i", str(esp), "::/EFI", "::/EFI/BOOT", "::/EFI/LUNARA"], check=True)
        for name, folder in (("BOOTX64", "BOOT"), ("GRAPH", "LUNARA"), ("TTY", "LUNARA")):
            subprocess.run(["mcopy", "-i", str(esp), str(root / f"{name}.EFI"),
                            f"::/EFI/{folder}/{name}.EFI"], check=True)
        iso = root / "fixture.iso"
        subprocess.run(["xorriso", "-as", "mkisofs", "-quiet", "-R", "-V", "LUNISO_EFI_TEST",
                        "-e", "luniso-esp.img", "-no-emul-boot", "-o", str(iso), str(tree)],
                       check=True)
        with output.open("xb") as dst, open_regular(iso) as src:
            shutil.copyfileobj(src, dst)
    return marker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", required=True, type=Path, help="trusted CASPER build directory")
    parser.add_argument("--lunara-boot", required=True, type=Path, help="trusted native LunaraBoot x64 EFI")
    parser.add_argument("--out", required=True, type=Path, help="new ISO in a trusted output directory")
    parser.add_argument("--grub-directory", type=Path, help="optional trusted grub x86_64-efi mod directory")
    parser.add_argument("--probe", action="store_true", help="test-only EFI markers, never start Linux")
    args = parser.parse_args()
    print("LunISO EFI development media marker:", stage(
        args.payload, args.lunara_boot, args.out, args.grub_directory, args.probe))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"luniso EFI fixture: {exc}", file=sys.stderr)
        sys.exit(1)
