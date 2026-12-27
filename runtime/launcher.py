"""Non-root application supervisor. Initial dependency installation is offline.
Optional deployment pulls trusted release bundles; never uses Docker socket.
"""
import hashlib
import io
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

BASE = Path("/app")
STATE = Path("/runtime-state")
WHEELS = Path("/wheels")
UID = GID = 10001
STOP = False
CHILD = None
MAX_ARCHIVE = 16 * 1024 * 1024
MAX_EXTRACT = 40 * 1024 * 1024
HEALTH_URL = "http://127.0.0.1:8080/health"


def log(message):
    print("[dispatch-runtime] " + message, flush=True)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def drop_privileges():
    STATE.mkdir(parents=True, exist_ok=True)
    if os.geteuid() == 0:
        os.chown(STATE, UID, GID)
        STATE.chmod(0o700)
        os.setgroups([])
        os.setgid(GID)
        os.setuid(UID)
    if os.geteuid() == 0:
        raise RuntimeError("Cannot run application as root")
    os.umask(0o077)


def child_env(deps):
    env = os.environ.copy()
    # Do not expose GitHub credential to application, tests or pip.
    env.pop("GITHUB_READ_TOKEN", None)
    env.pop("GITHUB_REPOSITORY", None)
    env.update(PYTHONPATH=str(deps), HOME=str(STATE), PYTHONDONTWRITEBYTECODE="1",
               PYTHONUNBUFFERED="1", PYTHONNOUSERSITE="1",
               PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    return env


def wheel_dir():
    arch = platform.machine().lower()
    choice = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(arch)
    if not choice or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Bundled wheels require Python 3.12 and x86_64 or aarch64 Linux.")
    return WHEELS / choice


def verify_wheels(directory):
    seen = set()
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or Path(name).name != name or not name.endswith(".whl"):
            raise ValueError("Invalid wheel checksum manifest")
        if name in seen or sha(directory / name) != digest:
            raise ValueError("Wheel checksum failed: " + name)
        seen.add(name)
    if not seen or seen != {p.name for p in directory.glob("*.whl")}:
        raise ValueError("Incomplete wheelhouse")


def dependencies(appdir):
    key = sha(appdir / "requirements.txt")[:20] + "-" + wheel_dir().name
    target = STATE / ("deps-" + key)
    if (target / ".ready").is_file():
        return target
    directory = wheel_dir()
    verify_wheels(directory)
    with tempfile.TemporaryDirectory(dir=STATE, prefix="install-") as tmp:
        staged = Path(tmp) / "deps"
        log("Installing pinned packages from bundled wheels (offline).")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-index",
             "--find-links", str(directory), "--only-binary=:all:",
             "--no-compile", "--target", str(staged), "-r", str(appdir / "requirements.txt")],
            env=child_env(staged), check=True, timeout=240,
        )
        (staged / ".ready").write_text(key)
        if target.exists():
            shutil.rmtree(target)
        staged.rename(target)
    return target


def read_state():
    try:
        data = json.loads((STATE / "deploy.json").read_text())
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (OSError, ValueError):
        return {}


def write_state(data):
    tmp = STATE / "deploy.next"
    tmp.write_text(json.dumps(data))
    os.replace(tmp, STATE / "deploy.json")


def chosen_path(name):
    if isinstance(name, str) and re.fullmatch(r"release-[0-9]+", name):
        p = STATE / name / "app"
        if (p / "main.py").is_file():
            return p
    return BASE


def start_app(path, deps):
    global CHILD
    log("Starting " + ("bundled app" if path == BASE else path.parent.name))
    CHILD = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "0.0.0.0",
         "--port", "8080", "--no-access-log", "--no-proxy-headers"],
        cwd=path, env=child_env(deps),
    )
    deadline = time.monotonic() + 150
    while not STOP and time.monotonic() < deadline:
        if CHILD.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(HEALTH_URL, timeout=2) as r:
                body = json.load(r)
                if r.status == 200 and body.get("ok") is True and CHILD.poll() is None:
                    return True
        except (OSError, ValueError):
            pass
        time.sleep(2)
    return False


def stop_app():
    global CHILD
    if CHILD is not None and CHILD.poll() is None:
        CHILD.terminate()
        try:
            CHILD.wait(timeout=25)
        except subprocess.TimeoutExpired:
            CHILD.kill()
            CHILD.wait(timeout=5)
    CHILD = None


def on_stop(signum, frame):
    global STOP
    STOP = True


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlparse(newurl)
        h = p.hostname or ""
        if p.scheme != "https" or not (h == "api.github.com" or h == "github.com" or h.endswith(".githubusercontent.com")):
            raise ValueError("Unexpected GitHub asset redirect destination")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(SafeRedirect())


def github_get(path, token, accept, limit):
    req = urllib.request.Request("https://api.github.com" + path, headers={
        "Accept": accept, "User-Agent": "Xanthi-Dispatch-QNAP",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    # urllib does not forward unredirected headers to release asset CDN.
    req.add_unredirected_header("Authorization", "Bearer " + token)
    with OPENER.open(req, timeout=20) as result:
        length = result.headers.get("Content-Length")
        if length and int(length) > limit:
            raise ValueError("Release asset too large")
        body = result.read(limit + 1)
    if len(body) > limit:
        raise ValueError("Release asset too large")
    return body


def extract_checked(raw, destination):
    destination = Path(destination)
    total = 0
    seen = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.infolist()) > 300:
            raise ValueError("Too many release files")
        for item in z.infolist():
            name = item.filename
            p = PurePosixPath(name)
            if (not name.startswith("app/") or p.is_absolute() or "\\" in name
                    or ".." in p.parts or name in seen
                    or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError("Unsafe release path")
            if any(part in (".env", ".git", "__pycache__") or part.endswith((".key", ".pem", ".dump", ".pyc")) for part in p.parts):
                raise ValueError("Excluded file in release")
            seen.add(name)
            total += item.file_size
            if total > MAX_EXTRACT:
                raise ValueError("Expanded release too large")
            target = destination.joinpath(*p.parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
    app = destination / "app"
    required = ("main.py", "logic.py", "schema.sql", "requirements.txt", "Athens.tz",
                "static/index.html", "static/app.js", "static/vendor/maplibre-gl-csp.js",
                "static/vendor/maplibre-gl-csp-worker.js", "static/vendor/maplibre-gl.css")
    if not all((app / p).is_file() for p in required):
        raise ValueError("Incomplete app release")
    for py in app.rglob("*.py"):
        compile(py.read_text(), str(py.name), "exec")
    return app


def stage_release(repo, token, current, data):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid repository; use owner/repo")
    prefix = "/repos/" + repo
    release = json.loads(github_get(prefix + "/releases/latest", token, "application/vnd.github+json", 2_000_000))
    if release.get("draft") or release.get("prerelease") or not re.fullmatch(r"deploy-[0-9]+-[0-9]+", release.get("tag_name", "")):
        return None
    rid = release.get("id")
    if not isinstance(rid, int) or rid <= 0:
        raise ValueError("Invalid release ID")
    name = "release-" + str(rid)
    if name in (data.get("active"), data.get("failed"), current.parent.name):
        return None
    assets = {x["name"]: x for x in release.get("assets", []) if x.get("state") == "uploaded"}
    def download(asset, limit):
        a = assets.get(asset)
        if not a or not isinstance(a.get("id"), int):
            raise ValueError("Missing release asset: " + asset)
        return github_get(prefix + "/releases/assets/" + str(a["id"]), token, "application/octet-stream", limit)
    manifest = download("app-release.sha256", 1024).decode("ascii").strip()
    if not re.fullmatch(r"[a-f0-9]{64}  app-release.zip", manifest):
        raise ValueError("Invalid release checksum")
    raw = download("app-release.zip", MAX_ARCHIVE)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != manifest.split()[0]:
        raise ValueError("Release checksum mismatch")
    api_digest = assets["app-release.zip"].get("digest")
    if api_digest and api_digest != "sha256:" + digest:
        raise ValueError("GitHub release asset digest mismatch")
    with tempfile.TemporaryDirectory(dir=STATE, prefix="stage-") as tmp:
        app = extract_checked(raw, tmp)
        # Releasing new dependency or DB schema requires explicit administrator
        # maintenance; automatic rollback cannot undo a database migration.
        if sha(app/"requirements.txt") != sha(current/"requirements.txt"):
            raise ValueError("Dependency change: upload a new offline wheelhouse and deploy manually.")
        if sha(app/"schema.sql") != sha(current/"schema.sql"):
            raise ValueError("Schema change: database migration requires manual review and backup.")
        deps = dependencies(app)
        subprocess.run([sys.executable, "-m", "unittest", "-q", "test_logic"],
                       cwd=app, env=child_env(deps), check=True, timeout=30)
        dest = STATE / name
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir()
        app.rename(dest / "app")
    return name, dest / "app", deps


def cleanup_releases(keep):
    candidates = sorted((p for p in STATE.glob("release-*") if re.fullmatch(r"release-[0-9]+",p.name)), key=lambda p:p.stat().st_mtime,reverse=True)
    for p in candidates[3:]:
        if p.name not in keep:
            shutil.rmtree(p, ignore_errors=True)


def main():
    global STOP
    signal.signal(signal.SIGTERM, on_stop)
    signal.signal(signal.SIGINT, on_stop)
    drop_privileges()
    state = read_state()
    force = os.getenv("USE_BUNDLED_APP","false").lower() == "true"
    repo = os.getenv("GITHUB_REPOSITORY","").strip()
    token = os.getenv("GITHUB_READ_TOKEN","").strip()
    poll = max(60, min(3600,int(os.getenv("UPDATE_INTERVAL_SECONDS","300"))))
    current = BASE if force else chosen_path(state.get("active"))
    try:
        deps = dependencies(current)
        if not start_app(current,deps):
            stop_app()
            if STOP:
                return
            if current == BASE:
                raise RuntimeError("Bundled application failed health check.")
            log("Saved release failed; reverting to bundled application.")
            state["failed"] = current.parent.name
            state["active"] = "bundled"
            write_state(state)
            current = BASE
            deps = dependencies(current)
            if not start_app(current, deps):
                raise RuntimeError("Bundled application failed health check.")
        log("Application healthy.")
        enabled = bool(repo and token and not force)
        log("GitHub automatic updates " + ("enabled." if enabled else "disabled."))
        next_poll = time.monotonic() + 15
        while not STOP:
            if CHILD.poll() is not None:
                raise RuntimeError("Application process exited.")
            if enabled and time.monotonic() >= next_poll:
                next_poll = time.monotonic() + poll
                try:
                    candidate = stage_release(repo, token, current, state)
                    if candidate and not STOP:
                        name, path, new_deps = candidate
                        log("Deploying " + name)
                        previous = current
                        stop_app()
                        if start_app(path, new_deps):
                            current, deps = path, new_deps
                            state.update(active=name, failed="")
                            write_state(state)
                            cleanup_releases({name,previous.parent.name})
                            log("Release healthy: " + name)
                        else:
                            stop_app()
                            if STOP:
                                break
                            state["failed"] = name
                            write_state(state)
                            log("Release unhealthy; restarting previous application.")
                            if not start_app(previous, deps):
                                raise RuntimeError("Previous application failed health check.")
                except urllib.error.HTTPError as e:
                    log(f"GitHub check failed (HTTP {e.code}); existing application kept.")
                except Exception as e:
                    # Do not print request paths or tokens. Known validation errors are safe.
                    log("Update check failed: " + (str(e) if isinstance(e, ValueError) else type(e).__name__))
                    if CHILD is None or CHILD.poll() is not None:
                        if not STOP:
                            stop_app()
                            if not start_app(current, deps):
                                raise RuntimeError("Unable to restart previous application.")
            time.sleep(1)
    finally:
        stop_app()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        log("Fatal runtime failure: " + str(exc))
        sys.exit(1)
