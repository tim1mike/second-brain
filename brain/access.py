"""Interactive desktop checks. Return only status codes to the native guide."""
from pathlib import Path
import subprocess

from . import config, connectors

FOLDERS = {"dropbox", "kimi", "codex", "claude_code"}
EXPORTS = {"apple_journal": "Journal", "chatgpt_export": "", "spotify": "spotify"}
AUTOMATION = {"apple_notes": ("Notes", "folders"), "apple_reminders": ("Reminders", "lists")}


def check(args, cfg):
    name = args.name
    try:
        if args.inbox:
            root = Path(cfg["inbox"]).expanduser() / EXPORTS[name]
            root.mkdir(parents=True, exist_ok=True)
            return subprocess.run(["/usr/bin/open", str(root)]).returncode
        if args.folder:
            path = Path(args.folder)
            if name not in FOLDERS or not path.is_absolute() or not path.is_dir():
                return 64
            roots = cfg["sources"][name].get("roots", [])
            candidate = connectors.ALL[name](cfg)
            candidate.settings = dict(candidate.settings, roots=[str(path)])
            candidate.check()
            if path not in [Path(r).expanduser() for r in roots]:
                config.save_sources({name: {"roots": roots + [str(path)]}})
        elif name in AUTOMATION:
            app, collection = AUTOMATION[name]
            probe = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e",
                                    f"Application('/System/Applications/{app}.app').{collection}.length"],
                                   capture_output=True, timeout=45)
            if probe.returncode:
                return 77 if b"-1743" in probe.stderr else 1
        else:
            connectors.ALL[name](cfg).check()
        return 0 if cfg["sources"][name].get("enabled") else 3
    except PermissionError:
        return 77
    except Exception:
        return 1
