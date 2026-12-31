import tempfile
import unittest
from pathlib import Path
from menubar.package_runtime import package


class Packaging(unittest.TestCase):
    def test_private_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/'menubar').mkdir()
            (root/'menubar/runtime-files.txt').write_text('brain/web/app.js\n')
            web = root/'brain/web'
            web.mkdir(parents=True)
            script = web/'app.js'
            script.write_text('export {}')
            (web/'profile.json').write_text('{}')
            package(root, root/'app')
            self.assertFalse((root/'app/Contents/Resources/brain/web/profile.json').exists())
            for content in ('/Users/example/test', 'ghp_'+'x'*35, 'SQLite format 3\0'):
                script.write_text(content)
                with self.assertRaises(ValueError):
                    package(root, root/'app')
            script.unlink()
            script.symlink_to(web/'profile.json')
            with self.assertRaises(ValueError):
                package(root, root/'app')
