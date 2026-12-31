"""GitHub Releases updater for the per-user, Apple Silicon desktop bundle."""
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import stat
import subprocess as sp
import sys
import tempfile
import time
import zipfile

HOME = Path.home()
APP = HOME / "Applications/Second Brain.app"
SUPPORT = HOME / "Library/Application Support/Second Brain"
REPO = "tim1mike/second-brain"
API = "repos/" + REPO
LIMIT = 100 * 1024 * 1024
VERSION = re.compile(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", re.ASCII)


class Failure(Exception):
    pass


def require(value, reason="invalid"):
    if not value:
        raise Failure(reason)


def version(value):
    require(isinstance(value, str) and VERSION.fullmatch(value))
    return tuple(map(int, value.split(".")))


def metadata(app):
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    require(info["CFBundleIdentifier"] == "local.brain.desktop")
    require(info["CFBundleExecutable"] == "SecondBrain")
    return version(info["CFBundleShortVersionString"]), int(info["CFBundleVersion"])


def github(path, output=None):
    # The endpoint and hostname are never taken from release text or user input.
    paths = [SUPPORT / "tools/gh", Path("/opt/homebrew/bin/gh"), Path("/usr/local/bin/gh")]
    gh = next((p for p in paths if p.is_file() and os.access(p, os.X_OK)), None)
    accept = "application/octet-stream" if output else "application/vnd.github+json"
    endpoint = API + path
    if gh:
        args = [gh, "api", "--hostname", "github.com", "-H", "Accept: " + accept, endpoint]
    else:
        args = ["/usr/bin/curl", "-q", "--fail", "--silent", "--location",
                "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "3",
                "--max-filesize", str(LIMIT), "-H", "Accept: " + accept,
                "https://api.github.com/" + endpoint]
    try:
        result = sp.run(args, stdout=output or sp.PIPE, stderr=sp.DEVNULL,
                        stdin=sp.DEVNULL, check=True, timeout=120 if output else 25,
                        env={**os.environ, "GH_PROMPT_DISABLED":"1", "GH_NO_UPDATE_NOTIFIER":"1"})
    except (OSError, sp.SubprocessError):
        raise Failure("network") from None
    if not output:
        return json.loads(result.stdout)


def select(release, installed):
    require(release["draft"] is False and release["prerelease"] is False)
    tag = release["tag_name"]
    require(tag.startswith("v"))
    number = tag[1:]
    if version(number) <= installed:
        return None
    name = "Second-Brain-" + number + "-macOS-arm64.zip"
    matches = [a for a in release["assets"] if a["name"] == name]
    require(len(matches) == 1)
    asset = matches[0]
    require(asset["state"] == "uploaded" and 0 < asset["size"] <= LIMIT)
    require(type(asset["id"]) is int and asset["id"] > 0)
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", asset.get("digest") or ""))
    return number, asset["id"], asset["digest"][7:], asset["size"]


def latest(installed):
    require(github("")["id"] == 1474800593)
    return select(github("/releases/latest"), installed)


def archive_check(path, digest, size):
    require(path.stat().st_size == size)
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    require(h.hexdigest() == digest)
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        require(0 < len(entries) <= 5000 and sum(e.file_size for e in entries) <= 4 * LIMIT)
        seen = set()
        for entry in entries:
            name = entry.filename
            parts = name.rstrip("/").split("/")
            require(parts[0] == APP.name and not set(parts).intersection(("", ".", "..")))
            require("\\" not in name and name.casefold() not in seen)
            seen.add(name.casefold())
            require(stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFDIR, stat.S_IFREG))
        require(z.testzip() is None)


def verify(app):
    require(not app.is_symlink() and not any(p.is_symlink() or p.suffix == ".app" for p in app.rglob("*")))
    sp.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True, timeout=45)
    for file in ("Contents/MacOS/SecondBrain", "Contents/Resources/bin/brain",
                 "Contents/Resources/brain/app/dist/index.html", "Contents/Resources/brain/updater.py"):
        require((app / file).is_file())
    return metadata(app)


def swap(a, b):
    lib = ctypes.CDLL(None, use_errno=True)
    if lib.renamex_np(os.fsencode(a), os.fsencode(b), 2):
        raise OSError(ctypes.get_errno(), "Cannot exchange application bundles")


def wait_for_exit(pid):
    for _ in range(150):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.2)
    raise Failure("busy")


def launch_and_check(app):
    ticket = secrets.token_hex(16)
    marker = SUPPORT / ("ready-" + ticket)
    process = sp.Popen([app / "Contents/MacOS/SecondBrain", "--update-ticket", ticket],
                       stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                       cwd=HOME, start_new_session=True)
    try:
        for _ in range(180):
            if process.poll() is not None:
                raise Failure("startup")
            if marker.is_file() and marker.read_text() == str(process.pid):
                return
            time.sleep(0.5)
        raise Failure("startup")
    except BaseException:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except sp.TimeoutExpired:
                process.kill()
                process.wait()
        raise
    finally:
        marker.unlink(missing_ok=True)


def exchange(app, candidate, expected):
    swap(candidate, app)
    try:
        require(verify(app) == expected)
        launch_and_check(app)
    except BaseException:
        swap(candidate, app)
        raise


def perform(release, installed, parent):
    number, asset_id, digest, size = release
    recovery = SUPPORT / "recovery"
    recovery.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=APP.parent, prefix=".brain-update-") as tmp:
        archive = Path(tmp) / "update.zip"
        with archive.open("xb") as stream:
            github("/releases/assets/" + str(asset_id), stream)
        archive_check(archive, digest, size)
        sp.run(["/usr/bin/ditto", "-x", "-k", archive, tmp], check=True, timeout=60)
        candidate = Path(tmp) / APP.name
        expected = verify(candidate)
        require(expected[0] == version(number) and expected[1] > installed[1])
        config = SUPPORT / "config.json"
        cfg = json.loads(config.read_text()) if config.exists() else {}
        db = Path(cfg.get("db_path", SUPPORT / "data/brain.db")).expanduser()
        with db.with_name(db.name + ".sync.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Failure("busy") from None
            require(verify(APP) == installed)
            backup = recovery / ("app-" + str(time.time_ns()) + ".zip")
            sp.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", APP, backup],
                   check=True, timeout=60)
            with zipfile.ZipFile(backup) as z:
                require(z.testzip() is None)
            print("ready", flush=True)
            wait_for_exit(parent)
            try:
                require(metadata(APP) == installed)
                exchange(APP, candidate, expected)
            except BaseException:
                (SUPPORT / "update-failed").write_text("Update failed. Check the recovery folder.")
                sp.Popen(["/usr/bin/open", APP], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
                raise


def main(args):
    os.umask(0o077)
    require(Path(__file__).resolve() == APP / "Contents/Resources/brain/updater.py", "location")
    require(APP.resolve() == APP, "location")
    installed = metadata(APP)
    release = latest(installed[0])
    if args == ["check"]:
        print("available " + release[0] + " " + release[2] if release else "current")
        return
    require(release and args == ["install", release[0], release[2]], "changed")
    perform(release, installed, os.getppid())


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as error:
        code = str(error) if isinstance(error, Failure) else "invalid"
        try:
            print("error " + code, flush=True)
        except BrokenPipeError:
            pass
        sys.exit(1)
