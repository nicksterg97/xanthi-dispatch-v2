"""Produce a deterministic source-only package for the NAS release supervisor."""
from pathlib import Path
import hashlib
import zipfile

root = Path(__file__).resolve().parents[1]
out = root / "dist"
out.mkdir(exist_ok=True)
bundle = out / "app-release.zip"
with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as z:
    for p in sorted((root / "app").rglob("*")):
        if not p.is_file() or p.is_symlink() or "__pycache__" in p.parts or p.suffix in (".pyc",".pem",".key",".dump") or p.name.startswith(".env"):
            continue
        z.write(p, p.relative_to(root).as_posix())
(out/"app-release.sha256").write_text(hashlib.sha256(bundle.read_bytes()).hexdigest()+"  app-release.zip\n", encoding="ascii")
print("Release bundle generated.")
