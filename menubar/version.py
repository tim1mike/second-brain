"""Set native metadata from the same source as /api/status."""
import plistlib
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parent))
from brain import __version__, __build__

if not re.fullmatch(r"\d+\.\d+\.\d+", __version__) or not isinstance(__build__, int) or __build__ < 1:
    raise ValueError("Invalid version or build")
out = Path(sys.argv[1])
info = plistlib.loads((out if out.exists() else root / "Info.plist").read_bytes())
info.update(CFBundleDevelopmentRegion="en", CFBundleShortVersionString=__version__, CFBundleVersion=str(__build__))
out.write_bytes(plistlib.dumps(info))
