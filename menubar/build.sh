#!/bin/sh
# Сборка Second Brain.
set -e
cd "$(dirname "$0")"
out=$(mktemp -d)
DESKTOP="$out/Second Brain.app"
mkdir -p "$DESKTOP/Contents/MacOS" "$DESKTOP/Contents/Resources" build
/usr/bin/python3 -B version.py "$DESKTOP/Contents/Info.plist"
/usr/bin/python3 - "$DESKTOP/Contents/Resources/Brain.icns" <<'ICON'
import struct, subprocess, sys, pathlib
chunks = bytearray()
for size, tag in [(16,b'icp4'), (32,b'icp5'), (64,b'icp6'), (128,b'ic07'), (256,b'ic08'), (512,b'ic09')]:
    path = pathlib.Path("build/icon.png")
    subprocess.run(["sips", "-z", str(size), str(size), "../brain/app/dist/brain.png", "--out", str(path)], check=True, stdout=subprocess.DEVNULL)
    data = path.read_bytes()
    chunks.extend(struct.pack(">4sI", tag, len(data)+8) + data)
pathlib.Path(sys.argv[1]).write_bytes(struct.pack(">4sI", b"icns", len(chunks)+8) + chunks)
ICON
xcrun swiftc -O -swift-version 5 -parse-as-library -module-cache-path "$PWD/build/module-cache" \
    -o "$DESKTOP/Contents/MacOS/SecondBrain" Desktop.swift Briefing.swift BrainBar.swift MenuViews.swift ModelSettings.swift

/usr/bin/python3 package_runtime.py "$DESKTOP"
xcrun swiftc -O -parse-as-library -module-cache-path "$PWD/build/module-cache" ../maintenance/AppleReader.swift \
    -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker ../maintenance/AppleReader.plist \
    -o "$DESKTOP/Contents/Resources/brain/connectors/AppleReader"
codesign --force --sign - "$DESKTOP"
codesign --verify --deep --strict "$DESKTOP"
archive="${BRAIN_OUTPUT:-$PWD/build/Second-Brain.zip}"
ditto -c -k --keepParent "$DESKTOP" "$archive"
echo "Built: $archive"
if [ "${1:-}" != "--build-only" ]; then
    /usr/bin/python3 -B install.py "$DESKTOP"
fi
rm -rf "$out"
