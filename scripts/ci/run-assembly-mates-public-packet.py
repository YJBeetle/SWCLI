"""Verify and install a frozen wheel into a fresh ticket, then run it once."""
import argparse
import ctypes
from ctypes import wintypes
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, durable, require


def check_console():
    kernel = ctypes.WinDLL("kernel32",use_last_error=True)
    session = wintypes.DWORD()
    get_session = kernel.ProcessIdToSessionId
    get_session.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    get_session.restype = wintypes.BOOL
    active = kernel.WTSGetActiveConsoleSessionId
    active.argtypes = ()
    active.restype = wintypes.DWORD
    require(get_session(os.getpid(),ctypes.byref(session)) and session.value == active() == 1,
            "ticket requires active Console 1")


def main():
    started = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet-sha",required=True)
    parser.add_argument("--grant",required=True,type=Path)
    args = parser.parse_args()
    packet = Path(__file__).resolve().parent
    metadata = packet/"packet.json"
    require(digest(metadata) == args.packet_sha, "packet digest differs")
    data = json.loads(metadata.read_bytes())
    require(type(data["admission_only"]) is bool and type(data["write_authorized"]) is bool
            and not (data["admission_only"] and data["write_authorized"]), "exact admission/write mode is required")
    grant = dict(authorized=True,write_authorized=data["write_authorized"],case=data["case"],
                 packet_sha=args.packet_sha,source_commit=data["source_commit"],
                 admission_only=data["admission_only"])
    actual = json.loads(args.grant.read_bytes())
    require(actual == grant and all(actual[field] is grant[field]
            for field in ("authorized","write_authorized","admission_only")), "exact coordinator grant absent")
    require(sys.platform == "win32" and sys.flags.isolated == 1, "pinned Windows Python -I required")
    require(os.path.samefile(sys.executable,data["python"]["path"])
            and digest(sys.executable) == data["python"]["sha256"]
            and ".".join(map(str,sys.version_info[:3])) == data["python"]["version"], "base Python differs")
    require(all(version(name) == value for name,value in data["dependencies"].items()),
            "base Python dependency versions differ")
    for relative, expected in data["files"].items():
        path = packet/relative
        require(path.resolve().is_relative_to(packet) and not path.is_symlink() and digest(path) == expected,
                "frozen packet file differs: "+relative)
    check_console()
    run = Path(data["run_root"]).resolve()
    run.mkdir(parents=False,exist_ok=False)
    receipt = dict(exit=1,supervisor_exit=None,packet_sha=args.packet_sha,case=data["case"],
                   install_only=True,first_error=None)
    try:
        approved=run/"grant.json"
        durable(approved,grant)
        fixtures=run/"fixtures"
        fixtures.mkdir()
        for name, expected in data["fixtures"].items():
            target=fixtures/name
            shutil.copyfile(packet/"fixtures"/name,target)
            target.chmod(0o444)
            require(digest(target)==expected and target.stat().st_file_attributes & 1,"local readonly fixture differs")
        venv=run/"venv"
        python=venv/"Scripts/python.exe"

        def launch(label, argv, *, timeout):
            remaining = started+1840-time.monotonic()
            require(remaining > 0,"outer budget exhausted")
            durable(run/(label+"-intent.json"),dict(argv=argv))
            with (run/(label+".stdout")).open("xb") as stdout,(run/(label+".stderr")).open("xb") as stderr:
                result=subprocess.run(argv,stdout=stdout,stderr=stderr,timeout=min(remaining,timeout))
            durable(run/(label+"-exit.json"),dict(exit=result.returncode))
            return result.returncode

        require(launch("venv",[sys.executable,"-I","-m","venv","--system-site-packages",str(venv)],timeout=90)==0,
                "could not create isolated installed-wheel environment")
        require(launch("install",[str(python),"-I","-m","pip","--disable-pip-version-check","install",
                                  "--no-index","--no-deps","--ignore-installed",str(packet/data["wheel"])],timeout=60)==0,
                "exact SWCLI wheel installation failed")
        if data["case"] in ("anti-coincident", "pose-cylinder"):
            frontend = data["frontend_wheels"]
            require("mcp" in frontend and all(name in data["files"] for name in frontend.values()),
                    "frontend install must use exactly frozen wheels")
            require(launch("install-frontend",[str(python),"-I","-m","pip","--disable-pip-version-check","install",
                        "--no-index","--no-deps","--ignore-installed",*(str(packet/name) for name in frontend.values())],
                        timeout=90)==0, "exact SDK/MCP frontend dependency installation failed")
        require(time.monotonic()<started+1810,"window expired before native supervisor")
        check_console()
        receipt["install_only"]=False
        receipt["supervisor_exit"]=launch("supervisor",[str(python),"-I","-B",str(packet/"verify-assembly-mates-public.py"),
            "run","--case",data["case"],"--packet",str(packet),"--packet-sha",args.packet_sha,
            "--output",str(run/"output"),"--fixtures",str(fixtures),
            "--expected-image",data["host"]["path"],"--grant",str(approved),
            "--outer-stop",str(started+1810)],timeout=1840)
        receipt["exit"]=receipt["supervisor_exit"]
    except BaseException as error:
        receipt["first_error"]=dict(type=type(error).__name__,message=str(error))
        raise
    finally:
        receipt["elapsed_seconds"]=time.monotonic()-started
        durable(run/"bootstrap-exit.json",receipt)
        print(json.dumps(dict(case=data["case"],run_root=str(run),result=receipt)))
    return receipt["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
