"""Explicit client updates from verified stable SWCLI GitHub releases."""
from __future__ import annotations

import base64
import csv
import hashlib
import http.client
import importlib.metadata as metadata
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import site
import socket
import subprocess
import sys
import sysconfig
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import zipfile

from swcli import __version__
from swcli.daemon.client import DEFAULT_ENDPOINT, parse_endpoint

REPO = "YJBeetle/SWCLI"
API = f"https://api.github.com/repos/{REPO}/releases/"
DOWNLOAD = f"https://github.com/{REPO}/releases/download/"
STABLE = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


class UpdateError(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise UpdateError(reason)


def version(value):
    require(isinstance(value, str) and STABLE.fullmatch(value), "Expected a stable X.Y.Z version")
    return tuple(map(int, value.split(".")))


def fetch(url, limit):
    with urlopen(Request(url, headers={"User-Agent": "swcli/" + __version__}), timeout=25) as response:
        require(response.geturl().startswith("https://"), "Insecure release redirect")
        data = response.read(limit + 1)
        require(len(data) <= limit, "Release response exceeds size limit")
        return data


def download(url, limit, label):
    # Only use locally constructed labels. Redirects and urllib errors can
    # contain signed URLs, proxy credentials or local certificate paths.
    try:
        return fetch(url, limit)
    except HTTPError as exc:
        raise UpdateError(f"Download failed for {label}: HTTP {exc.code}") from None
    except (OSError, http.client.HTTPException) as exc:
        cause = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(cause, (TimeoutError, socket.timeout)):
            raise UpdateError(f"Download timed out for {label}") from None
        raise UpdateError(f"Download failed for {label}: {type(cause).__name__}") from None


def release(target=None):
    if target is not None:
        version(target)
    key = "latest" if target is None else "tags/v" + target
    label = "latest release metadata" if target is None else "release metadata v" + target
    info = json.loads(download(API + key, 2**20, label))
    tag = info["tag_name"]
    require(tag.startswith("v") and info["draft"] is False and info["prerelease"] is False,
            "Expected a published stable release")
    version(tag[1:])
    require(target is None or tag == "v" + target, "Unexpected release tag")
    return info


def digest(data):
    return hashlib.sha256(data).hexdigest()


def wheel(info, directory):
    tag = info["tag_name"]
    number = tag[1:]
    filename = f"swcli-{number}-py3-none-any.whl"

    def asset(name, limit):
        rows = [a for a in info["assets"] if a["name"] == name]
        require(len(rows) == 1, "Missing or ambiguous release asset: " + name)
        data = download(DOWNLOAD + tag + "/" + name, limit, f"{tag} {name}")
        require(rows[0]["size"] == len(data) and rows[0]["digest"] == "sha256:" + digest(data),
                "GitHub digest or size mismatch: " + name)
        return data

    sums = asset("SHA256SUMS", 16384).decode("ascii").splitlines()
    proof = asset("provenance.json", 2**20)
    require(sums.count(digest(proof) + "  provenance.json") == 1, "Invalid provenance checksum")
    record = json.loads(proof)
    require(record["repository"] == REPO and record["native_verified"] is True
            and record["tag"] == tag and record["version"] == number and record["prerelease"] is False,
            "Release provenance does not certify this version")
    data = asset(filename, 64 * 2**20)
    require(record["packages"][filename] == digest(data) and sums.count(digest(data) + "  " + filename) == 1,
            "Wheel differs from verified release")
    path = directory / filename
    path.write_bytes(data)
    return path


def installation():
    dist = metadata.distribution("swcli")
    root = Path(dist.locate_file("")).resolve()
    direct = json.loads(dist.read_text("direct_url.json") or "{}")
    require(not direct.get("dir_info", {}).get("editable")
            and (dist.read_text("INSTALLER") or "").strip() == "pip"
            and dist.version == __version__
            and Path(sys.modules["swcli"].__file__).resolve() == root / "swcli/__init__.py",
            "Self-update requires a pip installation, not an editable checkout or a managed package")
    user = bool(site.ENABLE_USER_SITE and root == Path(site.getusersitepackages()).resolve())
    if not user and sys.prefix == sys.base_prefix:
        require(not (Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED").exists(),
                "Externally managed Python. Use the original package manager")
    require(user or root == Path(sysconfig.get_path("purelib")).resolve(),
            "Nonstandard install location. Update with the original package manager")
    return root


def idle(endpoint):
    targets = {parse_endpoint(DEFAULT_ENDPOINT)}
    host, port = parse_endpoint(endpoint)
    if host.lower() in ("localhost", "0.0.0.0"):
        targets.add(("127.0.0.1", port))
    else:
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            pass  # Do not resolve or probe remote hostnames.
        else:
            if address.is_loopback:
                targets.add((str(address), port))
    for host, port in sorted(targets):
        try:
            with socket.create_connection((host, port), timeout=6):
                raise UpdateError(f"Local endpoint {host}:{port} is in use. Save work and stop the daemon before updating")
        except ConnectionRefusedError:
            pass


def python(directory, *args):
    # Ignore PYTHONPATH and pip configuration that could redirect installation.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    cwd = directory / "empty"
    cwd.mkdir(exist_ok=True)
    result = subprocess.run([sys.executable, "-E", "-B", *args], cwd=cwd, env=env,
                            capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise UpdateError((result.stderr or result.stdout or "Python command failed").strip()[-900:])
    return result.stdout


def check_files(path, root):
    with zipfile.ZipFile(path) as archive:
        files = [n for n in archive.namelist() if n.startswith("swcli/") and not n.endswith("/")]
        actual = {p.relative_to(root).as_posix() for p in (root / "swcli").rglob("*")
                  if p.is_file() and not ("__pycache__" in p.parts and p.suffix == ".pyc")}
        require(files and actual == set(files)
                and all((root / name).read_bytes() == archive.read(name) for name in files),
                "Installed SWCLI files differ from the official wheel")


def verify(path, root, number, mcp):
    check_files(path, root)
    directory = path.parent
    payload = json.loads(python(directory, "-m", "swcli", "version", "--json"))
    require(payload["client_version"] == number, "CLI version mismatch")
    code = ("import swcli, pathlib; from swcli.sdk import Client; "
            "print(pathlib.Path(swcli.__file__).resolve())")
    require(Path(python(directory, "-c", code).strip()) == root / "swcli/__init__.py",
            "Python resolves a different SWCLI installation")
    if mcp:
        python(directory, "-c", "from swcli.mcp import create_server; create_server(None)")
    python(directory, "-m", "pip", "--isolated", "check")


def stage(path, lock, root, number):
    """Let pip lay out the wheel without touching active console launchers."""
    prefix = lock / "stage"
    python(path.parent, "-m", "pip", "--isolated", "install", "--no-index", "--no-deps",
           "--ignore-installed", "--no-input", "--no-compile", "--prefix", str(prefix), str(path))
    old = root / f"swcli-{__version__}.dist-info"
    new_name = f"swcli-{number}.dist-info"
    found = list(prefix.rglob(new_name))
    require(len(found) == 1 and not (root / new_name).exists(), "Unexpected staged package layout")
    new = found[0]
    require((new / "entry_points.txt").read_bytes() == (old / "entry_points.txt").read_bytes(),
            "Launchers changed. Upgrade manually with python -m pip")
    require({p.name for p in new.parent.iterdir()} == {"swcli", new_name}, "Unexpected wheel contents")

    def records(info):
        with (info / "RECORD").open(encoding="utf-8", newline="") as stream:
            return list(csv.reader(stream))

    # Keep pip's original launcher paths and hashes, including --user layouts.
    def scripts(rows):
        return [r for r in rows if r[0].startswith("../")]

    original = scripts(records(old))
    rows = records(new)
    expected = {"swcli.exe", "swcli-tray.exe"} if os.name == "nt" else {"swcli", "swcli-tray"}
    for entries in (original, scripts(rows)):
        require(len(entries) == 2 and {Path(row[0]).name for row in entries} == expected,
                "Unexpected launcher inventory")
    require(all((root / r[0]).is_file() for r in original), "Missing installed launcher")
    # pip freeze must reference the release, never the short-lived staging path.
    direct = new / "direct_url.json"
    data = json.loads(direct.read_bytes())
    data["url"] = DOWNLOAD + "v" + number + "/" + path.name
    payload = json.dumps(data, sort_keys=True).encode()
    direct.write_bytes(payload)
    entry, = [row for row in rows if row[0] == new_name + "/direct_url.json"]
    encoded = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).rstrip(b"=").decode()
    entry[1:] = ["sha256=" + encoded, str(len(payload))]
    with (new / "RECORD").open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream).writerows(original + [r for r in rows if not r[0].startswith("../")])
    check_files(path, new.parent)
    return [(root / "swcli", lock / "previous-package"), (old, lock / old.name),
            (new.parent / "swcli", root / "swcli"), (new, root / new.name)]


def apply(info, endpoint, report):
    root = installation()
    idle(endpoint)
    lock = root / ".swcli-update.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise UpdateError(f"Update lock exists: {lock}. Check for another updater before removing it")
    retain = False
    try:
        original = wheel(release(__version__), lock)
        target = wheel(info, lock)
        try:
            metadata.version("mcp")
            mcp = True
        except metadata.PackageNotFoundError:
            mcp = False
        verify(original, root, __version__, mcp)
        moves = stage(target, lock, root, report["target"])
        idle(endpoint)
        report["sha256"] = digest(target.read_bytes())
        completed = []
        retain = True
        try:
            for src, dst in moves:
                src.rename(dst)
                completed.append((src, dst))
            verify(target, root, report["target"], mcp)
        except (Exception, KeyboardInterrupt) as exc:
            if not completed:
                retain = False
                raise
            try:
                for src, dst in reversed(completed):
                    dst.rename(src)
                verify(original, root, __version__, mcp)
            except (Exception, KeyboardInterrupt) as rollback:
                report.update(rollback="failed", recovery_wheel=str(original))
                raise UpdateError(f"Update failed ({exc}). Recovery failed ({rollback}). Restore from {original}") from exc
            retain = False
            report["rollback"] = "verified"
            raise UpdateError(f"Update failed ({exc}). Restored {__version__}") from exc
        retain = False
        report["status"] = "updated"
    finally:
        if not retain:
            try:
                shutil.rmtree(lock)
            except OSError:
                report["warning"] = f"Could not remove update directory: {lock}"


def run(args):
    report = dict(current=__version__, python=sys.executable, status="error")
    try:
        current = version(__version__)
        info = release(args.version)
        target = info["tag_name"][1:]
        report.update(target=target, url=f"https://github.com/{REPO}/releases/tag/v{target}")
        if version(target) > current:
            report["status"] = "available"
            if args.yes:
                apply(info, args.endpoint, report)
        elif target == __version__:
            report["status"] = "current"
        else:
            require(not args.yes, "Downgrades are not supported")
            report["status"] = "newer-installed"
    except (UpdateError, OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError,
            metadata.PackageNotFoundError, zipfile.BadZipFile) as exc:
        report.update(status="error", error=str(exc))
    failed = report["status"] == "error"
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False))
    elif failed:
        print("SWCLI update:", report["error"], file=sys.stderr)
    else:
        print(f"SWCLI {__version__} -> {target} ({report['status']})")
        print("Python:", sys.executable)
        if report["status"] == "available":
            print(f"Run swcli update --version {target} --yes to install.")
        if report["status"] == "updated":
            print("Restart MCP clients and start the daemon when needed.")
    if not args.as_json and "warning" in report:
        print(report["warning"], file=sys.stderr)
    return int(failed)
