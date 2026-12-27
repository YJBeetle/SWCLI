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
import stat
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


def wheel_name(number):
    version(number)
    return f"swcli-{number}-py3-none-any.whl"


def verified_files(number, read_asset):
    """Verify the same provenance chain for live GitHub assets and pinned offline files."""
    filename = wheel_name(number)
    manifest = read_asset("SHA256SUMS", 16384)
    sums = manifest.decode("ascii").splitlines()

    def matches(name, data):
        entries = [line for line in sums if line.endswith("  " + name)]
        return entries == [digest(data) + "  " + name]

    proof = read_asset("provenance.json", 2**20)
    require(matches("provenance.json", proof), "Invalid provenance checksum")
    record = json.loads(proof)
    require(record["repository"] == REPO and record["native_verified"] is True
            and record["tag"] == "v" + number and record["version"] == number and record["prerelease"] is False,
            "Release provenance does not certify this version")
    data = read_asset(filename, 64 * 2**20)
    require(record["packages"][filename] == digest(data) and matches(filename, data),
            "Wheel differs from verified release")
    return {"SHA256SUMS": manifest, "provenance.json": proof, filename: data}


def release_files(info):
    tag = info["tag_name"]

    def asset(name, limit):
        rows = [a for a in info["assets"] if a["name"] == name]
        require(len(rows) == 1, "Missing or ambiguous release asset: " + name)
        data = download(DOWNLOAD + tag + "/" + name, limit, f"{tag} {name}")
        require(rows[0]["size"] == len(data) and rows[0]["digest"] == "sha256:" + digest(data),
                "GitHub digest or size mismatch: " + name)
        return data

    return verified_files(tag[1:], asset)


def write_wheel(number, files, directory):
    name = wheel_name(number)
    path = directory / name
    with path.open("xb") as stream:
        stream.write(files[name])
    return path


def wheel(info, directory):
    return write_wheel(info["tag_name"][1:], release_files(info), directory)


def prepare(directory, source, info, report):
    target = info["tag_name"][1:]
    require(version(target) > version(source), "Offline bundles require a newer target version")
    require(not directory.exists(), "Choose a new directory for the offline update")
    # Authenticate both versions before creating any files. Never overwrite a previous download.
    packages = [(source, release_files(release(source))), (target, release_files(info))]
    directory.mkdir()
    for number, files in packages:
        folder = directory / ("v" + number)
        folder.mkdir()
        for name, data in files.items():
            with (folder / name).open("xb") as stream:
                stream.write(data)
    report.update(status="downloaded", from_version=source, directory=str(directory),
                  sums_sha256=[digest(files["SHA256SUMS"]) for _, files in packages])


def local_files(directory, number, pin):
    """Read only the named files. Caller pins each official manifest outside the directory."""
    folder = directory / ("v" + number)

    def checked(path, predicate):
        entry = path.lstat()
        require(predicate(entry.st_mode) and not (
            getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ), f"Expected a regular offline file or directory: {path.name}")
        return entry

    checked(directory, stat.S_ISDIR)
    checked(folder, stat.S_ISDIR)

    def asset(name, limit):
        path = folder / name
        size = checked(path, stat.S_ISREG).st_size
        require(0 < size <= limit, f"Invalid offline file size: v{number} {name}")
        with path.open("rb") as stream:
            data = stream.read(size + 1)
        require(len(data) == size, f"Offline file size changed: v{number} {name}")
        if name == "SHA256SUMS":
            require(digest(data) == pin.lower(), f"Incorrect SHA256SUMS digest for v{number}")
        return data

    return verified_files(number, asset)


def offline_packages(args):
    require(version(args.version) > version(__version__), "Offline updates require a newer target version")
    require(all(re.fullmatch("[0-9a-fA-F]{64}", pin) for pin in args.sums_sha256),
            "Expected two SHA-256 digests of official SHA256SUMS files")
    directory = Path(args.offline)
    return (local_files(directory, __version__, args.sums_sha256[0]),
            local_files(directory, args.version, args.sums_sha256[1]))


def installation():
    dist = metadata.distribution("swcli")
    root = Path(dist.locate_file("")).resolve()
    direct = json.loads(dist.read_text("direct_url.json") or "{}")
    source = sys.modules["swcli"].__file__
    require(not direct.get("dir_info", {}).get("editable")
            and (dist.read_text("INSTALLER") or "").strip() == "pip"
            and dist.version == __version__
            and source is not None and Path(source).resolve() == root / "swcli/__init__.py",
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


def apply(info, endpoint, report, *, offline=None):
    root = installation()
    idle(endpoint)
    lock = root / ".swcli-update.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise UpdateError(f"Update lock exists: {lock}. Check for another updater before removing it")
    retain = False
    try:
        if offline is None:
            original = wheel(release(__version__), lock)
            target = wheel(info, lock)
        else:
            # Use the exact verified bytes, even if the transfer directory changes.
            original = write_wheel(__version__, offline[0], lock)
            target = write_wheel(report["target"], offline[1], lock)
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
        if args.from_version is not None:
            version(args.from_version)
        if args.offline is not None:
            report.update(offline=True, target=args.version)
            packages = offline_packages(args)
            target = args.version
            info = None
            report["sha256"] = digest(packages[1][wheel_name(target)])
        else:
            packages = None
            info = release(args.version)
            target = info["tag_name"][1:]
        report.update(target=target, url=f"https://github.com/{REPO}/releases/tag/v{target}")
        if args.download_dir is not None:
            prepare(Path(args.download_dir), args.from_version or __version__, info, report)
        elif version(target) > current:
            report["status"] = "available"
            if args.yes:
                apply(info, args.endpoint, report, offline=packages)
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
    elif report["status"] == "downloaded":
        print(f"Prepared SWCLI {report['from_version']} -> {target} in {report['directory']}")
        print("Transfer these SHA256SUMS digests via a trusted channel (installed, target):")
        print("--sums-sha256", *report["sums_sha256"])
    else:
        print(f"SWCLI {__version__} -> {target} ({report['status']})")
        print("Python:", sys.executable)
        if report["status"] == "available":
            if report.get("offline"):
                print("Repeat the same offline command with --yes instead of --check to install.")
            else:
                print(f"Run swcli update --version {target} --yes to install.")
        if report["status"] == "updated":
            print("Restart MCP clients and start the daemon when needed.")
    if not args.as_json and "warning" in report:
        print(report["warning"], file=sys.stderr)
    return int(failed)
