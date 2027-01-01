#!/usr/bin/env python3
"""Create a first-install APFS Data seed from a read-only IPSW OS mount.

miro 26AO: preserve source owners and explicitly create/repair the iOS 26
libtrace log-store directories.  Upstream's original script attached both
the source and destination images with `-owners off` and never called
chown(); on the macOS runner that flattened /private/var/db/diagnostics to
uid 501 and omitted diagnostics/timesync and uuidtext, so _logd (272:272)
could not open its log store and launchd restarted it forever.

Run this as root (sudo) on macOS: hdiutil -owners on and chown to uid 272
require root.
"""
import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'drivers/DarwinBoot/Test'))
import packed_ramdisk

MOBILE_UID = 501
MOBILE_GID = 501
LOGD_UID = 272
LOGD_GID = 272

# Directories that must exist in the Data seed before launchd starts.
# (relative path under /private/var, uid, gid, mode, force_owner_mode)
EXPLICIT_DIRS = (
    ('db/timezone', 0, 0, 0o755, True),
    ('db/timezone/zoneinfo', 0, 0, 0o755, True),
    ('db/diagnostics', LOGD_UID, LOGD_GID, 0o711, True),
    ('db/diagnostics/timesync', LOGD_UID, LOGD_GID, 0o711, True),
    ('db/uuidtext', LOGD_UID, LOGD_GID, 0o711, True),
    ('run', 0, 1, 0o775, True),
    ('tmp', 0, 0, 0o1777, True),
    ('log', 0, 0, 0o755, True),
    ('logs', 0, 0, 0o755, True),
    ('log/com.apple.xpc.launchd', 0, 0, 0o755, True),
    ('mobile', MOBILE_UID, MOBILE_GID, 0o711, True),
    ('mobile/Library', MOBILE_UID, MOBILE_GID, 0o711, True),
    ('mobile/Library/Preferences', MOBILE_UID, MOBILE_GID, 0o755, True),
    ('mobile/Library/Caches', MOBILE_UID, MOBILE_GID, 0o700, True),
    ('mobile/Library/Logs', MOBILE_UID, MOBILE_GID, 0o775, True),
    ('mobile/Library/Logs/CrashReporter', MOBILE_UID, MOBILE_GID, 0o755, True),
    ('mobile/Library/Logs/CrashReporter/DiagnosticLogs', MOBILE_UID, MOBILE_GID, 0o755, True),
    ('mobile/tmp', MOBILE_UID, MOBILE_GID, 0o755, True),
    ('root/Library', 0, 0, 0o755, True),
    ('root/Library/Preferences', 0, 0, 0o755, True),
    ('keybags', 0, 0, 0o700, False),
    ('containers', 0, 0, 0o755, False),
    ('containers/Bundle', 0, 0, 0o755, False),
    ('containers/Data', 0, 0, 0o755, False),
    ('containers/Data/System', 0, 0, 0o755, False),
    ('containers/Shared', 0, 0, 0o755, False),
    ('containers/Shared/SystemGroup', 0, 0, 0o755, False),
    ('containers/Temp', 0, 0, 0o755, False),
)


def set_owner_mode(path, uid, gid, mode, symlink=False):
    if symlink:
        os.lchown(path, uid, gid)
    else:
        os.chown(path, uid, gid)
        os.chmod(path, mode)


def ensure_explicit_dir(mount, rel, uid, gid, mode, force):
    path = mount / 'private/var' / rel
    existed = path.exists() or path.is_symlink()
    path.mkdir(parents=True, exist_ok=True)
    if force or not existed:
        if path.is_symlink():
            raise SystemExit(f'refusing to chown symlink at explicit dir {path}')
        set_owner_mode(path, uid, gid, mode)
    st = os.lstat(path)
    print(f'SEED-DIR {rel} existed={int(existed)} uid={st.st_uid} gid={st.st_gid} '
          f'mode={stat.S_IMODE(st.st_mode):04o}', flush=True)


def check_dir(path, uid, gid, mode):
    st = os.lstat(path)
    actual = (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode))
    expected = (uid, gid, mode)
    status = 'OK' if actual == expected else 'FAIL'
    print(f'SEED-CHECK {status} {path} expected={expected} actual={actual}', flush=True)
    if status != 'OK':
        raise SystemExit(f'SEED-CHECK failed for {path}: expected {expected}, got {actual}')


def merge(mount, home, name, values):
    uid, gid = (MOBILE_UID, MOBILE_GID) if home == 'mobile' else (0, 0)
    pref_dir = mount / 'private/var' / home / 'Library/Preferences'
    pref_dir.mkdir(parents=True, exist_ok=True)
    set_owner_mode(pref_dir, uid, gid, 0o755)
    path = pref_dir / (name + '.plist')
    content = plistlib.loads(path.read_bytes()) if path.is_file() else {}
    content.update(values)
    path.write_bytes(plistlib.dumps(content, fmt=plistlib.FMT_BINARY))
    set_owner_mode(path, uid, gid, 0o644)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('os_mount', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--gib', type=int, required=True)
    parser.add_argument('--build', required=True)
    parser.add_argument('--skip-setup', action='store_true')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('run as root (sudo): hdiutil -owners on and chown require root')
    source = args.os_mount / 'private/var'
    if not (args.os_mount / 'sbin/launchd').is_file() or not source.is_dir():
        parser.error('not an IPSW OS volume')
    if args.output.exists():
        parser.error('refuse to overwrite an existing installation seed')
    if not 3 <= args.gib <= 1024:
        parser.error('--gib must be in 3..1024')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='new-data-', dir=args.output.parent) as td:
        work = Path(td)
        raw = work / 'seed.cdr'
        subprocess.run(['hdiutil', 'create', '-size', '32m', '-layout', 'NONE', '-fs', 'APFS',
                        '-volname', 'Data', '-type', 'UDTO', raw], check=True)
        mount = work / 'mount'
        mount.mkdir()
        attached = plistlib.loads(subprocess.check_output(
            ['hdiutil', 'attach', '-nobrowse', '-owners', 'on', '-mountpoint', mount, '-plist', raw]))
        device = attached['system-entities'][0]['dev-entry']
        try:
            dir_meta = []
            for current, dirs, files in os.walk(source, followlinks=False):
                dirs[:] = [name for name in dirs if name != 'staged_system_apps']
                cur = Path(current)
                st_dir = os.lstat(cur)
                rel = cur.relative_to(source)
                dest = mount if str(rel) == '.' else mount / rel
                dest.mkdir(exist_ok=True)
                # Keep temporary directories writable while copying children;
                # the final owner/mode is applied bottom-up after the walk.
                os.chown(dest, 0, 0)
                os.chmod(dest, 0o755)
                dir_meta.append((dest, st_dir.st_uid, st_dir.st_gid, stat.S_IMODE(st_dir.st_mode)))
                for name in list(dirs) + files:
                    src, dst = cur / name, dest / name
                    st = os.lstat(src)
                    if stat.S_ISLNK(st.st_mode):
                        if dst.is_symlink() or dst.is_file():
                            dst.unlink()
                        dst.symlink_to(os.readlink(src))
                        os.lchown(dst, st.st_uid, st.st_gid)
                        if name in dirs:
                            dirs.remove(name)
                    elif stat.S_ISREG(st.st_mode):
                        shutil.copy2(src, dst)
                        os.chown(dst, st.st_uid, st.st_gid)
                        os.chmod(dst, stat.S_IMODE(st.st_mode))
                    elif stat.S_ISDIR(st.st_mode):
                        pass  # handled by os.walk when it descends
            # Apply directory ownership/modes deepest-first so read-only or
            # restricted directories do not block copying their children.
            for dest, uid, gid, mode in sorted(dir_meta, key=lambda item: len(item[0].parts), reverse=True):
                set_owner_mode(dest, uid, gid, mode)

            for rel, uid, gid, mode, force in EXPLICIT_DIRS:
                ensure_explicit_dir(mount, rel, uid, gid, mode, force)
            if args.skip_setup:
                merge(mount, 'mobile', 'com.apple.purplebuddy', dict(SetupDone=True,
                      SetupFinishedAllSteps=True, SetupVersion=11, daemonizeNeedsToRun=False))
                merge(mount, 'mobile', 'com.apple.purplebuddy.notbackedup', {name: False for name in (
                    'ShouldRunDiagnosticsMiniBuddy', 'ShouldRunHSA2MiniBuddy', 'ShouldRunKeychainSyncMiniBuddy',
                    'ShouldRunMesaMiniBuddy', 'ShouldRunPaymentMiniBuddy', 'ShouldRunStandardMiniBuddy', 'SilentICDPUpgrade')})
                merge(mount, 'mobile', 'com.apple.managedconfiguration.notbackedup',
                      dict(LockdownActivationIndicatesCloudConfigurationAvailable=False))
                merge(mount, 'mobile', 'com.apple.springboard', dict(BKNoWatchdogs=True,
                      FBLaunchWatchdogExceptions={'com.apple.purplebuddy': 100.0}, MCForceShowCloudConfigurationUI=False))
                merge(mount, 'mobile', 'com.apple.migration', dict(LastSystemVersion=args.build,
                      DMUserDataDisposition=dict(SyntheticDidUpgrade=False, buildVersion=args.build)))
            for home in ('root', 'mobile'):
                for name in ('backboardd', '.GlobalPreferences'):
                    merge(mount, home, name, dict(CAEnableDeepFramebuffer=False,
                          CAEnableFramebufferCompression=False, CAEnableIOSurfaceCompression=False))

            # Verify the three libtrace directories that logd opens at startup.
            check_dir(mount / 'private/var/db/diagnostics', LOGD_UID, LOGD_GID, 0o711)
            check_dir(mount / 'private/var/db/diagnostics/timesync', LOGD_UID, LOGD_GID, 0o711)
            check_dir(mount / 'private/var/db/uuidtext', LOGD_UID, LOGD_GID, 0o711)
            check_dir(mount / 'private/var/db/timezone/zoneinfo', 0, 0, 0o755)
            check_dir(mount / 'private/var/run', 0, 1, 0o775)
            check_dir(mount / 'private/var/tmp', 0, 0, 0o1777)
            print(f'SEED-OWNER mobile={MOBILE_UID}:{MOBILE_GID} logd={LOGD_UID}:{LOGD_GID}', flush=True)
        finally:
            subprocess.run(['hdiutil', 'detach', device], check=True)
        base = work / 'base.dbr'
        packed_ramdisk.pack(raw, base)
        candidate = work / 'data.dbr'
        subprocess.run([sys.executable, ROOT / 'scripts/seed-data-grow.py', '--gib', str(args.gib), base, candidate], check=True)
        candidate.replace(args.output)
    print(json.dumps(dict(output=str(args.output), first_install=True, preserve_for_future_builds=True,
                          owners_preserved=True, log_store_dirs=['diagnostics', 'diagnostics/timesync', 'uuidtext'])))


if __name__ == '__main__':
    main()
