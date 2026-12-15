"""Opt-in OVMF test of distinct GRUB launchers on a single read-only ISO."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import stat
import subprocess as sp
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def wait_serial(process, log, marker):
    end = time.monotonic() + 55
    while time.monotonic() < end and process.poll() is None:
        if log.exists() and marker in log.read_bytes():
            return
        time.sleep(0.1)
    raise RuntimeError(f"missing {marker!r}: {log.read_bytes() if log.exists() else b''}")


def boot(image, mode, root, expect_missing):
    firmware = Path(os.environ.get("OVMF_DIR", "/usr/share/OVMF"))
    code = (firmware / "OVMF_CODE_4M.fd").resolve(strict=True)
    vars_template = firmware / "OVMF_VARS_4M.fd"
    variables = root / "vars.fd"
    serial = root / "serial.log"
    serial.unlink(missing_ok=True)
    shutil.copyfile(vars_template, variables)
    command = [os.environ.get("QEMU", "qemu-system-x86_64")]
    if "QEMU_DATA_DIR" in os.environ:
        command += ["-L", os.environ["QEMU_DATA_DIR"]]
    image_fd = os.open(image, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        assert stat.S_ISREG(os.fstat(image_fd).st_mode)
        command += [
            "-no-user-config", "-machine", "q35,accel=tcg", "-m", "256",
            "-nodefaults", "-nic", "none", "-display", "none", "-device", "VGA",
            "-monitor", "none", "-serial", f"file:{serial}", "-qmp", "stdio", "-no-reboot",
            "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={code}",
            "-drive", f"if=pflash,unit=1,format=raw,file={variables}",
            "-drive", f"if=none,id=cd,format=raw,readonly=on,media=cdrom,file=/proc/self/fd/{image_fd}",
            "-device", "ide-cd,drive=cd,bus=ide.1,bootindex=1",
        ]
        vm = sp.Popen(command, stdin=sp.PIPE, stdout=sp.PIPE, pass_fds=(image_fd,), bufsize=0)
        try:
            def read_qmp():
                end = time.monotonic() + 10
                data = bytearray()
                while not data.endswith(b"\n"):
                    delay = end - time.monotonic()
                    if delay <= 0 or not select.select([vm.stdout], [], [], delay)[0]:
                        raise RuntimeError("QMP response timed out")
                    byte = vm.stdout.read(1)
                    if not byte or len(data) > 65536:
                        raise RuntimeError("QMP closed or exceeded response limit")
                    data.extend(byte)
                return json.loads(data)
            def request(cmd, **kwargs):
                vm.stdin.write(json.dumps({"execute": cmd, "arguments": kwargs}).encode() + b"\n")
                while True:
                    message = read_qmp()
                    if "return" in message:
                        return
                    if "error" in message:
                        raise RuntimeError(message)
            assert "QMP" in read_qmp()
            request("qmp_capabilities")
            wait_serial(vm, serial, b"Selecting an entry does not authorize disk changes.")
            request("send-key", keys=[{"type": "qcode", "data": {"GRAPH": "1", "TTY": "2"}[mode]}])
            marker = (b"LUNISO_EFI_MEDIA_NOT_FOUND" if expect_missing
                      else f"LUNISO_EFI_PROBE_{mode}".encode())
            wait_serial(vm, serial, marker)
            observed = serial.read_bytes()
            assert ("LUNISO_EFI_PROBE_" + {"GRAPH": "TTY", "TTY": "GRAPH"}[mode]).encode() not in observed
            if expect_missing:
                assert b"LUNISO_EFI_PROBE_" not in observed
            print(marker.decode())
        finally:
            vm.kill()
            vm.wait(timeout=10)
            vm.stdin.close()
            vm.stdout.close()
    finally:
        os.close(image_fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lunara-boot", required=True, type=Path)
    parser.add_argument("--grub-directory", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="luniso-ovmf-") as work:
        root = Path(work)
        good = root / "good.iso"
        wrong = root / "wrong.iso"
        for name in ("vmlinuz", "initrd", "filesystem.squashfs"):
            (root / name).write_text(f"non-bootable payload fixture: {name}\n")
        cmd = [str(ROOT / "scripts/stage-efi-iso.py"), "--probe", "--payload", str(root),
               "--lunara-boot", str(args.lunara_boot), "--out", str(good)]
        if args.grub_directory:
            cmd += ["--grub-directory", str(args.grub_directory)]
        sp.run(cmd, check=True)
        before = hashlib.sha256(good.read_bytes()).digest()
        for mode in ("GRAPH", "TTY"):
            boot(good, mode, root, False)
        # Reuse the exact FAT launchers but make a separate marker-less optical
        # fixture. No replay or modification of an existing production image.
        esp = root / "luniso-esp.img"
        sp.run(["xorriso", "-osirrox", "on", "-indev", str(good), "-extract",
                "/luniso-esp.img", str(esp)], check=True)
        sp.run(["xorriso", "-as", "mkisofs", "-quiet", "-R", "-e", esp.name,
                "-no-emul-boot", "-o", str(wrong), str(esp)], check=True)
        boot(wrong, "GRAPH", root, True)
        assert before == hashlib.sha256(good.read_bytes()).digest()


if __name__ == "__main__":
    main()
