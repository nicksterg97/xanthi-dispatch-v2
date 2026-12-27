import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import launcher


def make_zip(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as archive:
        for name,content in files.items():
            archive.writestr(name,content)
    return out.getvalue()


class RuntimeTests(unittest.TestCase):
    def test_extract_real_shape(self):
        names=("main.py","logic.py","schema.sql","requirements.txt","Athens.tz",
               "static/index.html","static/app.js","static/vendor/maplibre-gl-csp.js",
               "static/vendor/maplibre-gl-csp-worker.js","static/vendor/maplibre-gl.css")
        raw=make_zip({"app/"+name: "pass\n" if name.endswith(".py") else "test" for name in names})
        with tempfile.TemporaryDirectory() as tmp:
            app=launcher.extract_checked(raw,tmp)
            self.assertTrue((app/'main.py').is_file())
    def test_traversal_and_excluded(self):
        for name in ("app/../../secret","/app/test.py","app/.env","app/a\\b.py","other/main.py"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    launcher.extract_checked(make_zip({name:"bad"}),tmp)
    def test_size_cap(self):
        with patch.object(launcher,"MAX_EXTRACT",5), tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                launcher.extract_checked(make_zip({"app/test.py":"longer"}),tmp)
    def test_wheel_checksums(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);w=p/'test.whl';w.write_bytes(b'abc')
            (p/'SHA256SUMS').write_text(hashlib.sha256(b'abc').hexdigest()+"  test.whl\n")
            launcher.verify_wheels(p)
            w.write_bytes(b'bad')
            with self.assertRaises(ValueError):launcher.verify_wheels(p)
    def test_no_token_in_child(self):
        with patch.dict(os.environ, {"GITHUB_READ_TOKEN":"test-secret","GITHUB_REPOSITORY":"test/repo"}):
            env=launcher.child_env(Path('/tmp/deps'))
            self.assertNotIn('GITHUB_READ_TOKEN',env)
            self.assertNotIn('GITHUB_REPOSITORY',env)
    def test_release_state_path(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(launcher,'STATE',Path(tmp)):
            launcher.write_state({"active":"bundled"})
            self.assertEqual(launcher.read_state(),{"active":"bundled"})
            self.assertEqual(launcher.chosen_path("../other"),launcher.BASE)

if __name__=="__main__":unittest.main()
