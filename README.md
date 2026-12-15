# luniso

A small, profile-driven Lunara Linux image builder. Repository: `lun-iso`.
Command: `luniso`. It reuses Lunara's Ubuntu amd64 builder rather than porting
Archiso's Pacman, boot modes or release pipeline.

## Try it

Provide a **trusted** local checkout of [Lunara Linux](https://github.com/angyedz/Lunara-Linux)
that contains the exact source commit named in the profile. If necessary, fetch
`features/lmr-platform` first. The checkout's current branch need not match.

```sh
./luniso plan profiles/base.json --source ../Lunara-Linux
sudo ./luniso build profiles/base.json --source ../Lunara-Linux --out ./out-base
./luniso verify ./out-base
```

Build requires an amd64 Debian/Ubuntu VM or build host with root and the tools
used by Lunara's CI: Git, Python 3, mmdebstrap, Ubuntu archive keyring,
squashfs-tools, xorriso, GRUB common/BIOS/amd64 UEFI binaries, and mtools.
Use a trusted checkout and profile: the pinned repository's build scripts
and the selected repository packages run as root. The CLI does not download
source code, elevate itself, or accept a USB/disk device. Give it a new
directory under a trusted build-output parent.

Copy a profile to customize `name`, the full `source_commit` and
`extra_packages` (exact package names from the configured Ubuntu archive;
no versions, URL, shell code, or repository overrides). `plan` reads only
the pinned Git object and lists requested packages. `build` exports pinned
files to a private temporary directory; it doesn't use modified/untracked
files in the source checkout or overwrite existing output. `packages.tsv`
records exact installed package versions, not just requested packages.

## Offline admission fixture

```sh
./luniso plan profiles/installer-fixture.json --source ../Lunara-Linux
sudo ./luniso build profiles/installer-fixture.json --source ../Lunara-Linux --out ./out-admission
./luniso verify ./out-admission
```

This preset calls Lunara's `installer-admission` backend: the **test-only**
ISO embeds an offline filesystem archive with its kernel, initramfs and
checksums, and the bundle retains the backend's payload manifest as a
sidecar. Building still downloads Ubuntu packages; the payload is offline
after the ISO exists. This preset does not install an OS, change partitions,
configure a bootloader on a disk, or imply hardware/Secure Boot readiness.
`verify` checks the whole ISO's bytes and other bundle hashes; it does not
independently extract or boot the embedded installer fixture. Use Lunara's
existing admission QEMU test to check its behavior. Desktop live with
Lunara's precompiled Qt/branding assets is outside this initial wrapper.

## Reproducibility and design references

The input pins the Git commit, derives `SOURCE_DATE_EPOCH` from its commit
time, normalizes locale/time zone, and records the output lengths and SHA-256
hashes in an unsigned manifest. Live Ubuntu mirrors and host tool versions
are **not** pinned: don't claim byte-for-byte reproduction or signed
provenance. A dated Ubuntu snapshot and two independent matching builds
would be a separate verification step.

- [Official mkarchiso manual](https://man.archlinux.org/man/extra/archiso/mkarchiso.1.en):
  a useful model for an explicit profile and separate build modes, not a
  compatibility target.
- [Archiso issue FS#63683](https://bugs.archlinux.org/task/63683?project=6):
  the historic reproducible-image effort is a concrete reminder that
  changing repository inputs need to be controlled, not just timestamps.
- [ArchWiki Archiso build warnings](https://wiki.archlinux.org/title/archiso):
  interrupted mount cleanup can endanger host data. This wrapper does not
  add host mounts; the trusted Lunara backend delegates its rootfs work to
  mmdebstrap. Use a disposable build VM and don't manually delete a
  directory still containing a mount.

```sh
python3 -m unittest discover -s tests -v
```
