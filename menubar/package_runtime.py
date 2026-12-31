"""Package only reviewed runtime paths. Never recurse into user directories."""
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
SENSITIVE = re.compile(
    rb"/Users/[A-Za-z0-9_.-]+/|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"
    rb"|sk-[A-Za-z0-9_-]{32,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|SQLite format 3\x00"
)


def package(root, app):
    dest = app / "Contents/Resources"
    for line in (root / "menubar/runtime-files.txt").read_text().splitlines():
        rel = Path(line)
        source = root / rel
        if (rel.is_absolute() or ".." in rel.parts or source.resolve() != source
                or not source.is_file() or SENSITIVE.search(source.read_bytes())):
            raise ValueError(f"Unsafe or missing runtime file: {rel}")
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    (dest / ".second-brain-runtime").touch()


if __name__ == "__main__":
    package(ROOT, Path(sys.argv[1]))
