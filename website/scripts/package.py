"""Build deterministic site-only ZIP for the independent marketing release."""
import hashlib
import os
import re
import sys
import zipfile
from pathlib import Path
from html.parser import HTMLParser
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from sync import safe_relative, unpack, MAX_ARCHIVE
import tempfile

ROOT = Path(__file__).resolve().parents[1]


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = []
        self.ids = set()
        self.anchors = []
    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if "id" in d:
            if d["id"] in self.ids:
                raise ValueError("Duplicate HTML id")
            self.ids.add(d["id"])
        if tag in {"img", "script"} and "src" in d:
            self.references.append(d["src"])
        if tag == "link" and d.get("rel") in {"stylesheet", "icon"}:
            self.references.append(d["href"])
        if tag == "a" and d.get("href", "").startswith("#") and len(d["href"]) > 1:
            self.anchors.append(d["href"][1:])


def validate_site(site):
    page = Page()
    page.feed((site / "index.html").read_text(encoding="utf-8"))
    for ref in page.references:
        if "://" in ref or ref.startswith("data:"):
            continue
        if not (site / safe_relative(ref)).is_file():
            raise ValueError(f"Missing asset {ref}")
    for anchor in page.anchors:
        if anchor not in page.ids:
            raise ValueError(f"Missing anchor {anchor}")


def build(commit, dist):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Expected full git commit")
    site = ROOT / "site"
    validate_site(site)
    dist.mkdir(parents=True, exist_ok=True)
    pending = dist / "website-pending.zip"
    with zipfile.ZipFile(pending, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for p in sorted(site.rglob("*")):
            if p.is_symlink():
                raise ValueError(f"Symlink: {p}")
            if not p.is_file():
                continue
            name = p.relative_to(site).as_posix()
            safe_relative(name)
            item = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            item.compress_type = zipfile.ZIP_DEFLATED
            item.external_attr = 0o100644 << 16
            z.writestr(item, p.read_bytes())
    raw = pending.read_bytes()
    if len(raw) > MAX_ARCHIVE:
        raise ValueError("Bundle too big")
    with tempfile.TemporaryDirectory() as tmp:
        unpack(raw, Path(tmp))
        validate_site(Path(tmp))
    digest = hashlib.sha256(raw).hexdigest()
    result = dist / f"website-{commit}-{digest}.zip"
    pending.replace(result)
    return result


if __name__ == "__main__":
    print(build(os.environ["GITHUB_SHA"], Path("dist-website")))
