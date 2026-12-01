"""Exercise the private daemon worker wrapper using Windows spawn and no CAD."""
import importlib.util
import json
import multiprocessing
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support import assembly_mate_configuration_probe as probe
from gate_support.assembly_target_public_plan import durable, require


def registered_child(output):
    from swcli.daemon import server

    app = object()

    def mock_probe(current, directory, intent):
        require(current is app, "registered worker did not receive its owned application")
        if intent["phase"] == "write":
            durable(directory / "configuration-write.json", {"probe_output": True})
        else:
            raise RuntimeError("injected probe first error")

    def mock_worker():
        invoke = lambda: server.execute_operation(app, "document.list", {}, session_id="assembly-mate-public")
        durable(output / "configuration-write-intent.json", {"phase": "write"})
        require(invoke() == "catalog result", "ordinary dispatch did not return after the probe")
        require(invoke() == "catalog result", "write hook was executed again")
        durable(output / "configuration-reopen-intent.json", {"phase": "reopen"})
        try:
            invoke()
        except RuntimeError as error:
            require(str(error) == "injected probe first error", "worker replaced probe first error")
        else:
            raise RuntimeError("worker did not re-raise probe error")

    with mock.patch.object(server, "_worker_main", mock_worker), \
            mock.patch.object(server, "execute_operation", return_value="catalog result"), \
            mock.patch.object(probe, "worker", mock_probe):
        probe._worker_entry(output)


def check_first_error(output):
    entry = Path(__file__).with_name("verify-assembly-mates-public.py")
    spec = importlib.util.spec_from_file_location("assembly_mate_probe_gate", entry)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    runner = gate.Run(output, {"source_commit": "fake"}, SimpleNamespace(
        case=probe.CASE, packet_sha="fake", outer_stop=float("inf"),
    ))
    responses = [
        SimpleNamespace(returncode=1, stdout=json.dumps({"error": {"code": code}}).encode(), stderr=b"")
        for code in ("ProbeNativeError", "ActiveDocument")
    ]
    with mock.patch.object(gate.subprocess, "run", side_effect=responses):
        for label in ("probe-write-worker", "diagnostic-daemon-stop"):
            try:
                runner.cli(label, ["mock"])
            except RuntimeError:
                pass
            else:
                raise RuntimeError("expected an injected CLI failure")
    require(runner.report["first_error"]["native_error"]["code"] == "ProbeNativeError",
            "cleanup error replaced first error")
    return runner.report["first_error"]


def main():
    require(len(sys.argv) == 2, "provide a new output directory")
    output = Path(sys.argv[1]).resolve()
    output.mkdir()
    context = multiprocessing.get_context("spawn")
    process = context.Process(target=registered_child, args=(output,))
    process.start()
    process.join(60)
    if process.is_alive():
        process.terminate()
        process.join(10)
        raise RuntimeError("spawned worker did not exit")
    require(process.exitcode == 0, "spawned worker failed")
    success = json.loads((output / "configuration-write.json").read_bytes())
    failure = json.loads((output / "configuration-reopen-error.json").read_bytes())
    require(success == {"probe_output": True}, "probe output missing")
    require(failure == {"type": "RuntimeError", "message": "injected probe first error"},
            "probe first error not persisted")
    durable(output / "spawn-preflight.json", dict(
        platform=sys.platform, start_method=context.get_start_method(), exit=process.exitcode,
        probe_output=success, probe_error=failure, first_error=check_first_error(output),
    ))


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
