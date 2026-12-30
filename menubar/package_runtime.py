"""Bundle executable code only. Never copy local config, databases or caches."""
from pathlib import Path
import sys, shutil
root = Path(__file__).resolve().parents[1]
dest = Path(sys.argv[1]) / "Contents/Resources"

for base in ("brain", "brain/connectors"):
    (dest/base).mkdir(exist_ok=True, parents=True)
    for source in (root/base).glob("*.py"):
        shutil.copy2(source, dest/base)
for name in ("apple.js",):
    src = root/"brain/connectors"/name
    if src.exists():
        shutil.copy2(src, dest/"brain/connectors")
for folder in ("brain/app/dist", "brain/web"):
    shutil.copytree(root/folder, dest/folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".DS_Store"))
shutil.copy2(root/"brain/revision.txt", dest/"brain")
(dest/"bin").mkdir(exist_ok=True)
shutil.copy2(root/"bin/brain", dest/"bin")
(dest/".second-brain-runtime").touch()
