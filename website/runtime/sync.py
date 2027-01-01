"""Install validated public marketing-site releases, without Docker socket or credentials."""
import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

STATE = Path(os.environ.get("WEBSITE_STATE", "/state"))
BOOTSTRAP = Path(os.environ.get("WEBSITE_BOOTSTRAP", "/bootstrap"))
REPO = os.environ.get("GITHUB_REPOSITORY", "nicksterg97/xanthi-dispatch-v2")
TAG = "deliuno-website-production"
INTERVAL = max(60, int(os.environ.get("UPDATE_INTERVAL_SECONDS", "300")))
MAX_ARCHIVE = 20 * 1024 * 1024
MAX_EXPANDED = 60 * 1024 * 1024
ASSET = re.compile(r"website-([0-9a-f]{40})-([0-9a-f]{64})\.zip\Z")
ALLOWED = {".html", ".css", ".js", ".svg", ".webp", ".png", ".jpg", ".jpeg", ".gif",
           ".ico", ".avif", ".woff", ".woff2", ".ttf", ".json", ".txt", ".xml", ".webmanifest", ".pdf", ".mp4", ".webm"}


def log(message):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), message, flush=True)


def safe_host(url):
    p = urllib.parse.urlparse(url)
    return p.scheme == "https" and (
        p.hostname in {"api.github.com", "github.com"} or
        (p.hostname or "").endswith(".githubusercontent.com"))


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not safe_host(newurl):
            raise ValueError("Unexpected download redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(SafeRedirect())


def get(url, limit, accept):
    if not safe_host(url):
        raise ValueError("Unexpected download host")
    req = urllib.request.Request(url, headers={"User-Agent": "Deliuno-Website-Updater/1", "Accept": accept})
    with OPENER.open(req, timeout=35) as res:
        if not safe_host(res.geturl()):
            raise ValueError("Unexpected final host")
        raw = res.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Response exceeds size limit")
    return raw


def latest_asset(release):
    if release.get("tag_name") != TAG or release.get("draft") or release.get("prerelease"):
        raise ValueError("Invalid production release")
    candidates = []
    for a in release.get("assets", []):
        match = ASSET.fullmatch(a.get("name", ""))
        if match and a.get("state") == "uploaded" and 0 < int(a.get("size", 0)) <= MAX_ARCHIVE:
            candidates.append((a.get("created_at", ""), int(a.get("id", 0)), a, match))
    if not candidates:
        raise ValueError("No complete site bundle yet")
    _, _, a, match = max(candidates, key=lambda x: (x[0], x[1]))
    return a, match.group(1), match.group(2)


def safe_relative(name):
    p = PurePosixPath(name)
    if (p.is_absolute() or "\\" in name or not p.parts or
        any(x in (".", "..") or x.startswith(".") for x in name.split("/")) or
        p.suffix.lower() not in ALLOWED):
        raise ValueError(f"Forbidden archive path: {name}")
    return p


def unpack(raw, dest):
    seen = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        if len(infos) > 1000 or sum(i.file_size for i in infos) > MAX_EXPANDED:
            raise ValueError("Archive exceeds limits")
        for i in infos:
            if i.is_dir():
                continue
            p = safe_relative(i.filename)
            if p in seen or stat.S_ISLNK(i.external_attr >> 16):
                raise ValueError("Duplicate or symbolic link in archive")
            seen.add(p)
            target = dest.joinpath(*p.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as r, target.open("xb") as w:
                shutil.copyfileobj(r, w)
            target.chmod(0o644)
    if not (dest / "index.html").is_file() or not (dest / "index.html").stat().st_size:
        raise ValueError("Site lacks index.html")


def promote(state, release_dir):
    """Same-filesystem atomic symlink replacement: Nginx keeps the last good site on failure."""
    temp = state / ".current-next"
    temp.unlink(missing_ok=True)
    temp.symlink_to(Path("releases") / release_dir.name)
    os.replace(temp, state / "current")


def current(state):
    try:
        p = state / "current"
        if p.is_symlink() and (p / "index.html").is_file():
            return Path(os.readlink(p)).name
    except OSError:
        pass
    return None


def seed(state, bootstrap):
    if current(state):
        return
    releases = state / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    final = releases / "bootstrap"
    if not final.exists():
        temp = Path(tempfile.mkdtemp(prefix=".bootstrap-", dir=releases))
        try:
            if not (bootstrap / "index.html").is_file():
                raise ValueError("Missing bootstrap site — upload the QNAP package")
            for p in bootstrap.rglob("*"):
                if p.is_file() and not p.is_symlink():
                    safe_relative(p.relative_to(bootstrap).as_posix())
                    target = temp / p.relative_to(bootstrap)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p, target)
            temp.chmod(0o755)
            os.replace(temp, final)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
    promote(state, final)
    log("Bootstrap website ready")


def install(raw, digest, state):
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Bundle SHA256 mismatch")
    releases = state / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    final = releases / digest
    if not final.exists():
        temp = Path(tempfile.mkdtemp(prefix=".incoming-", dir=releases))
        try:
            unpack(raw, temp)
            temp.chmod(0o755)
            os.replace(temp, final)
        finally:
            if temp.exists():
                shutil.rmtree(temp)
    if not (final / "index.html").is_file():
        raise ValueError("Invalid stored release")
    promote(state, final)
    # Retain the active version, a few recent releases, and the offline bootstrap.
    versions = sorted((p for p in releases.iterdir()
                       if p.is_dir() and re.fullmatch(r"[a-f0-9]{64}", p.name)),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    keep = {final.name, *(p.name for p in versions[:3])}
    for path in versions:
        if path.name not in keep:
            shutil.rmtree(path)


def update():
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", REPO):
        raise ValueError("Invalid repository")
    url = f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}"
    release = json.loads(get(url, 2_000_000, "application/vnd.github+json"))
    a, commit, digest = latest_asset(release)
    if current(STATE) == digest:
        log("Website up to date")
        return
    api_digest = a.get("digest")
    if api_digest and api_digest != "sha256:" + digest:
        raise ValueError("Release asset digest disagrees with filename")
    download = a["browser_download_url"]
    expected = f"/{REPO}/releases/download/{TAG}/{a['name']}"
    if urllib.parse.urlparse(download).hostname != "github.com" or urllib.parse.unquote(urllib.parse.urlparse(download).path) != expected:
        raise ValueError("Unexpected release URL")
    raw = get(download, MAX_ARCHIVE, "application/octet-stream")
    install(raw, digest, STATE)
    log(f"Published website commit {commit[:12]} (sha256 {digest[:12]})")


def main():
    os.umask(0o022)
    STATE.mkdir(parents=True, exist_ok=True)
    seed(STATE, BOOTSTRAP)
    while True:
        try:
            update()
        except Exception as exc:
            log(f"Update deferred; keeping current website: {type(exc).__name__}: {exc}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
