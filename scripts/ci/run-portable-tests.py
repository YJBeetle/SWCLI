"""Run independent unittest modules in two processes on a single CI runner."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
# Both lanes include slow suites. Unknown modules always join the full plan.
HISTORY = ("_audit", "_calibration", "_proof", "_evidence", "_workflow", "_ci")
SMOKE = {"test_cli", "test_protocol", "test_daemon", "test_installed_command",
         "test_secure_transport", "test_export_validation", "test_runtime_sets"}


def branch_selection(paths, modules):
    """Only narrow a test-only development push. Helpers or deletions need discovery."""
    changed = set()
    by_path = {"tests/" + name + ".py": name for name in modules}
    for path in paths:
        if path in by_path:
            changed.add(by_path[path])
        elif not (path.startswith("docs/") or path.endswith(".md")):
            return modules
    return sorted(changed | SMOKE) if changed else modules


def plan():
    modules = sorted(p.stem for p in TESTS.glob("test*.py"))
    if (not modules or not SMOKE.issubset(modules) or any(not name.isidentifier() for name in modules)
            or any(p.parent != TESTS for p in TESTS.rglob("__init__.py"))):
        return None
    ref = os.getenv("GITHUB_REF", "")
    if (os.getenv("GITHUB_EVENT_NAME") == "push" and ref.startswith("refs/heads/")
            and ref != "refs/heads/main"):
        diff = subprocess.run(["git", "diff", "--no-renames", "--name-only", "-z",
                               "refs/remotes/origin/main...HEAD"], cwd=ROOT, stdout=subprocess.PIPE)
        if diff.returncode == 0:
            paths = os.fsdecode(diff.stdout).rstrip("\0").split("\0")
            modules = branch_selection(paths, modules)
    return modules


def split(modules):
    history = [m for m in modules if m.endswith(HISTORY)]
    product = [m for m in modules if not m.endswith(HISTORY)]
    print(f"Product and integration modules: {len(product)}, workflow and evidence modules: {len(history)}", flush=True)
    return [lane for lane in (product[::2] + history[1::2], product[1::2] + history[::2]) if lane]


def run_lane(modules):
    with tempfile.TemporaryDirectory(prefix="swcli-tests-") as directory:
        env = dict(os.environ, TEMP=directory, TMP=directory, TMPDIR=directory)
        # Match unittest discovery's import order, including its tests/ helpers.
        paths = [str(TESTS), str(ROOT)]
        if env.get("PYTHONPATH"):
            paths.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(paths)
        return subprocess.call([sys.executable, "-m", "unittest", "-v", *modules], cwd=ROOT, env=env)


def main():
    modules = plan()
    if modules is None:
        return subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=ROOT)
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(run_lane, split(modules)))
    return int(any(codes))


if __name__ == "__main__":
    sys.exit(main())
