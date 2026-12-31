import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('swift'), 'Swift required')
class Delivery(unittest.TestCase):
    def test_midnight(self):
        code = (Path(__file__).resolve().parents[1]/'menubar/Briefing.swift').read_text()
        options = code[code.index('struct BriefOptions:'):].split('\n}',1)[0]+'\n}'
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp)/'main.swift'
            script.write_text('import Foundation\n'+options+'''
var b = BriefOptions()
b.mode = "daily"
b.days = [5]
b.minute = 23 * 60 + 45
func slot(_ time: String) -> String? {
    b.slot(ISO8601DateFormatter().date(from: time + "+03:00")!)
}
assert(slot("2026-12-31T23:44:59") == nil)
assert(slot("2026-12-31T23:45:00") == "2026-12-31")
assert(slot("2027-01-01T00:44:59") == "2026-12-31")
assert(slot("2027-01-01T00:45:00") == nil)
b.days = [6]
assert(slot("2027-01-01T00:10:00") == nil)
''')
            subprocess.run(['swift','-module-cache-path',tmp,script],check=True)
