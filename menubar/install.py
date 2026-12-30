"""Install a verified build without merging bundles or changing user data."""
import ctypes
import os
from pathlib import Path
import plistlib
import subprocess as sp
import sys
import tempfile
import time

HOME = Path.home()
DEST = HOME / "Applications/Second Brain.app"
SUPPORT = HOME / "Library/Application Support/Second Brain"
AGENT = HOME / "Library/LaunchAgents/local.brain.sync.plist"


def verify(app):
    sp.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
    info = plistlib.loads((app/"Contents/Info.plist").read_bytes())
    if info["CFBundleIdentifier"] != "local.brain.desktop" or any(app.rglob("*.app")):
        raise ValueError("Unexpected app layout")
    return int(info["CFBundleVersion"])


def swap(a, b):
    lib = ctypes.CDLL(None, use_errno=True)
    if lib.renamex_np(os.fsencode(a), os.fsencode(b), 2):
        raise OSError(ctypes.get_errno(), "Cannot exchange application bundles")


def install(source, target=DEST):
    build = verify(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    exists = target.exists()
    if exists:
        info = plistlib.loads((target/"Contents/Info.plist").read_bytes())
        if info["CFBundleIdentifier"] != "local.brain.desktop" or int(info["CFBundleVersion"]) > build:
            raise ValueError("Unexpected application or newer build")
    if target == DEST and exists:
        paths = sp.check_output(["ps","-axo","comm="],text=True).splitlines()
        if any(Path(line.strip()).name in ("SecondBrain","BrainBar","DropboxSync") for line in paths):
            raise RuntimeError("Quit Second Brain and wait for sync to finish before upgrading.")
    scheduled = target == DEST and AGENT.exists()
    if scheduled:
        status = sp.run(["launchctl","print",f"gui/{os.getuid()}/local.brain.sync"], capture_output=True,text=True)
        if "state = running" in status.stdout:
            raise RuntimeError("Sync in progress. Retry after completion.")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp)/"candidate.bundle"
        sp.run(["ditto",source,stage],check=True)
        verify(stage)
        if exists:
            recovery = SUPPORT/"recovery"
            recovery.mkdir(mode=0o700,parents=True,exist_ok=True)
            archive = recovery/f"app-{time.time_ns()}.zip"
            sp.run(["ditto","-c","-k","--keepParent",target,archive],check=True)
            swap(stage,target)
        else:
            stage.rename(target)
        try:
            verify(target)
            if scheduled:
                sp.run([target/"Contents/Resources/bin/brain","autostart","on"],check=True)
        except BaseException:
            if exists:
                swap(stage,target)
            else:
                target.rename(stage)
            raise


if __name__ == "__main__":
    install(Path(sys.argv[1]))
