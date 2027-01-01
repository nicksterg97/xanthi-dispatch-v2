import hashlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import sync


def bundle(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, value in entries.items():
            z.writestr(name, value)
    return b.getvalue()


class SyncTest(unittest.TestCase):
    def test_seed_and_two_updates(self):
        with tempfile.TemporaryDirectory() as t:
            state, boot = Path(t)/"state", Path(t)/"boot"
            boot.mkdir()
            (boot/"index.html").write_text("offline")
            sync.seed(state, boot)
            self.assertEqual((state/"current/index.html").read_text(), "offline")
            for value in ("first", "second"):
                raw = bundle({"index.html": value, "assets/test.css": "a{}"})
                sync.install(raw, hashlib.sha256(raw).hexdigest(), state)
                self.assertEqual((state/"current/index.html").read_text(), value)

    def test_invalid_archive_preserves_current(self):
        with tempfile.TemporaryDirectory() as t:
            state = Path(t)
            raw = bundle({"index.html": "good"})
            sync.install(raw, hashlib.sha256(raw).hexdigest(), state)
            for raw in (bundle({"../index.html":"bad"}), bundle({"assets/.secret.txt":"bad"}),
                        bundle({"style.css":"no index"}), bundle({"index.html":"bad","test.exe":"bad"})):
                with self.assertRaises(ValueError):
                    sync.install(raw, hashlib.sha256(raw).hexdigest(), state)
                self.assertEqual((state/"current/index.html").read_text(), "good")
            with self.assertRaises(ValueError):
                sync.install(bundle({"index.html":"bad"}), "0"*64, state)
            self.assertEqual((state/"current/index.html").read_text(), "good")

    def test_release_selection(self):
        commit = "a"*40
        def asset(id, digest, timestamp):
            return {"id":id,"name":f"website-{commit}-{digest}.zip","state":"uploaded","size":100,"created_at":timestamp}
        release = {"tag_name":sync.TAG,"assets":[asset(1,"b"*64,"2027-01-01"),asset(2,"c"*64,"2027-01-02"),
                   {"name":"app-release.zip","state":"uploaded","size":20}]}
        _, c, digest = sync.latest_asset(release)
        self.assertEqual(c, commit)
        self.assertEqual(digest, "c"*64)
        with self.assertRaises(ValueError):
            sync.latest_asset({"tag_name":"deploy-123","assets":release["assets"]})

    def test_update_downloads_only_new(self):
        raw = bundle({"index.html":"hello"})
        digest = hashlib.sha256(raw).hexdigest()
        commit = "a"*40
        name = f"website-{commit}-{digest}.zip"
        a = {"id":1,"name":name,"state":"uploaded","size":len(raw),"created_at":"2027-01-01",
             "browser_download_url":f"https://github.com/{sync.REPO}/releases/download/{sync.TAG}/{name}","digest":"sha256:"+digest}
        import json
        release = json.dumps({"tag_name":sync.TAG,"assets":[a]}).encode()
        with tempfile.TemporaryDirectory() as t, patch.object(sync,"STATE",Path(t)), patch.object(sync,"get",side_effect=[release,raw,release]) as get:
            sync.update()
            sync.update()
            self.assertEqual(get.call_count,3)
            self.assertEqual((Path(t)/"current/index.html").read_text(),"hello")


if __name__ == "__main__":
    unittest.main()
