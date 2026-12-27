"""Lifecycle commands for the resident SWCLI service."""

from __future__ import annotations

import argparse
import errno
import ipaddress
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from ..background_runtime import background_python
from ..secure_transport import ServerSecurity
from .client import DEFAULT_ENDPOINT, call_daemon, parse_endpoint
from .server import SwclidServer, WorkerManager, WorkerStartupError
from .target import SharedTarget, check_options, pin
from .timeouts import validate_timeout


def configure_parser(parser: argparse.ArgumentParser) -> None:
    """Add daemon lifecycle commands to a parser."""

    commands = parser.add_subparsers(dest="daemon_command", required=True)

    serve = commands.add_parser("serve", help="run the local protocol service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=18495)
    serve.add_argument(
        "--allow-remote",
        action="store_true",
        help="explicitly allow an unauthenticated non-loopback listener",
    )
    serve.add_argument("--tls-cert", default=os.environ.get("SWCLI_SERVER_TLS_CERT"))
    serve.add_argument("--tls-key", default=os.environ.get("SWCLI_SERVER_TLS_KEY"))
    serve.add_argument("--auth-token-file", default=os.environ.get("SWCLI_SERVER_AUTH_TOKEN_FILE"))
    serve.add_argument("--workspace", default=os.environ.get("SWCLI_WORKSPACE"), help="existing directory exposed to workspace transfers")
    serve.add_argument("--workspace-max-bytes", type=int,
                       default=os.environ.get("SWCLI_WORKSPACE_MAX_BYTES", 1024 ** 3))
    serve.add_argument("--visible", action="store_true")
    serve.add_argument("--tray", choices=("auto", "on", "off"), default="auto",
                      help="notification icon: auto shows on native Windows, off on Wine")
    serve.add_argument(
        "--attach-existing",
        action="store_true",
        help="explicitly share an already running interactive SOLIDWORKS instance",
    )
    serve.add_argument("--startup-timeout", type=float, default=120.0)
    serve.add_argument(
        "--host-platform",
        choices=("windows", "macos-wine", "linux-wine"),
        default=os.environ.get("SWCLI_HOST_PLATFORM", "windows"),
    )

    start = commands.add_parser("start", help="start the service in the background")
    start.add_argument("--endpoint", dest="daemon_endpoint")
    start.add_argument("--visible", action="store_true")
    start.add_argument("--tray", choices=("auto", "on", "off"), default="auto",
                      help="notification icon: auto shows on native Windows, off on Wine")
    start.add_argument(
        "--attach-existing",
        action="store_true",
        help="explicitly share an already running interactive SOLIDWORKS instance",
    )
    start.add_argument("--startup-timeout", type=float, default=120.0)
    start.add_argument("--json", action="store_true", dest="as_json")

    for command in (serve, start):
        command.add_argument(
            "--attach-pid", type=int, metavar="PID",
            help="with --attach-existing, require this SOLIDWORKS PID in the current native Windows session (127.0.0.1)",
        )
    serve.add_argument("--attach-filetime", type=int, help=argparse.SUPPRESS)

    restart = commands.add_parser(
        "restart", help="restart the service and explicitly recover its host"
    )
    restart.add_argument("--endpoint", dest="daemon_endpoint")
    restart.add_argument("--visible", action="store_true")
    restart.add_argument("--tray", choices=("auto", "on", "off"), default="auto",
                      help="notification icon: auto shows on native Windows, off on Wine")
    restart.add_argument(
        "--attach-existing",
        action="store_true",
        help="explicitly share an already running interactive SOLIDWORKS instance",
    )
    restart.add_argument("--startup-timeout", type=float, default=120.0)
    restart.add_argument("--json", action="store_true", dest="as_json")

    status = commands.add_parser("status", help="query a running service")
    status.add_argument("--endpoint", dest="daemon_endpoint")
    status.add_argument("--json", action="store_true", dest="as_json")
    status.add_argument("--details", action="store_true", help="observe daemon, SW ownership and current windows without starting anything")

    stop = commands.add_parser("stop", help="stop a running service")
    stop.add_argument("--endpoint", dest="daemon_endpoint")
    stop.add_argument("--json", action="store_true", dest="as_json")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m swcli.daemon",
        description="Resident SOLIDWORKS COM service for SWCLI",
    )
    configure_parser(parser)
    return parser


def is_local_endpoint(endpoint: str) -> bool:
    try:
        host, _ = parse_endpoint(endpoint)
    except (TypeError, ValueError):
        return False
    return host.casefold() in {"127.0.0.1", "localhost"}


def require_remote_bind_opt_in(host: str, *, allow_remote: bool, secured: bool = False) -> None:
    """Reject unauthenticated non-loopback listeners unless explicitly allowed."""

    if secured or host.casefold() == "localhost":
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    if not allow_remote:
        raise SystemExit(
            "swcli daemon serve: refusing unauthenticated non-loopback bind; "
            "pass --allow-remote only behind a trusted network boundary or tunnel"
        )


def is_local_daemon_unreachable_error(exc: BaseException) -> bool:
    """Return whether a local health probe failed before reaching swclid.

    Some Windows networking stacks, including Windows on Parallels, time out
    loopback connects to an unused port instead of returning WSAECONNREFUSED.
    Both outcomes mean automatic startup should be attempted for an explicitly
    local endpoint.
    """

    return isinstance(
        exc, (ConnectionRefusedError, ConnectionResetError, TimeoutError)
    ) or (
        isinstance(exc, OSError)
        and (
            getattr(exc, "errno", None) == errno.ECONNREFUSED
            or getattr(exc, "winerror", None) in {10054, 10061}
        )
    )


def _listener_refused(exc: BaseException) -> bool:
    # A timeout or reset can also occur after shutdown has been submitted.
    return isinstance(exc, ConnectionRefusedError) and getattr(exc, "_swcli_transport_phase", None) == "connect"


def _shutdown_error(exc: BaseException) -> Dict[str, Any]:
    result = _failure(type(exc).__name__, str(exc))
    phase = getattr(exc, "_swcli_transport_phase", None)
    if phase:
        result["error"]["transport_phase"] = phase
    result["outcome_unknown"] = phase not in ("connect", "configuration", "tls", "authenticate")
    return result


def _failure(code: str, message: str, **details: Any) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": code, "message": message}
    error.update(details)
    return {"success": False, "error": error}


def _read_startup_failure(
    log_path: Path, *, start_offset: int = 0
) -> Optional[Dict[str, str]]:
    """Read the current launch's last structured failure from the daemon log."""

    try:
        with log_path.open("rb") as log:
            log.seek(start_offset)
            lines = log.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            payload = json.loads(line)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict) or payload.get("action") != "daemon.serve" or payload.get("ok") is not False:
            continue
        error = payload.get("error") or {}
        if isinstance(error, dict) and isinstance(error.get("code"), str) and isinstance(
            error.get("message"), str
        ):
            return {"code": error["code"], "message": error["message"]}
    return None


def _read_startup_host(
    log_path: Path, *, start_offset: int = 0
) -> Optional[Dict[str, Any]]:
    """Read the host ownership and PID reported during the current launch."""

    try:
        with log_path.open("rb") as log:
            log.seek(start_offset)
            lines = log.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            payload = json.loads(line)
        except (TypeError, ValueError):
            continue
        if (
            not isinstance(payload, dict)
            or payload.get("action") != "daemon.startup"
            or payload.get("phase") != "host-acquired"
        ):
            continue
        host = payload.get("host")
        if not isinstance(host, dict):
            continue
        process_id = host.get("process_id")
        owned_by_daemon = host.get("owned_by_daemon")
        if (
            type(process_id) is int
            and process_id > 0
            and isinstance(owned_by_daemon, bool)
        ):
            return {
                "process_id": process_id,
                "owned_by_daemon": owned_by_daemon,
            }
    return None


# Allow the supervisor to finish joining its worker and waiting on its retained
# CAD handle. The outer launcher has no such handle and must not reopen by PID.
_STARTUP_EXIT_GRACE = 8


def _terminate_spawned_daemon(process: subprocess.Popen[Any]) -> Optional[str]:
    """Wait for inner cleanup, then stop only this Popen's Windows process."""
    try:
        process.wait(timeout=_STARTUP_EXIT_GRACE)
        return None
    except subprocess.TimeoutExpired:
        pass
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Daemon exit unconfirmed: {exc}. Inspect the daemon before retrying."

    try:
        # Popen.terminate uses the original process handle on Windows.
        process.terminate()
        process.wait(timeout=5.0)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Daemon exit unconfirmed: {exc}. Inspect the daemon before retrying."
    return "Stopped only the launched daemon. Worker exit unconfirmed. Inspect before retrying."


def _startup_host_warning(log: Path, *, attach_existing: bool, code: str) -> Optional[str]:
    """Logs are diagnostic only. Even a precise PID does not prove ownership or exit."""
    if attach_existing:
        return None  # Shared hosts are expected to survive detachment.
    host = _read_startup_host(log)
    if host is None and code in {
        "ExistingHostRequiresAttach", "ExistingHostNotFound", "TrayUnavailable", "InvalidRuntimeConfiguration",
    }:
        return None  # These failures precede creation of an owned instance.
    label = f" (reported PID {host['process_id']})" if host else ""
    return f"SOLIDWORKS exit unconfirmed{label}. Inspect the host before retrying."


def _startup_failure(log: Path, code: str, message: str, *, attach_existing: bool,
                     cleanup_error: Optional[str] = None) -> Dict[str, Any]:
    details: Dict[str, Any] = {"log": str(log)}
    warning = _startup_host_warning(log, attach_existing=attach_existing, code=code)
    if warning or cleanup_error:
        details["cleanup_error"] = " ".join(item for item in (cleanup_error, warning) if item)
    return _failure(code, message, **details)


def _startup_preflight(
    endpoint: str, startup_timeout_seconds: float
) -> Optional[Dict[str, Any]]:
    """Check whether the requested new host can start before stopping an old one."""
    if sys.platform != "win32":
        return _failure(
            "UnsupportedPlatform",
            "daemon startup requires native Windows or Windows Python under Wine",
        )
    try:
        parse_endpoint(endpoint)
        local = is_local_endpoint(endpoint)
    except (TypeError, ValueError) as exc:
        return _failure("InvalidEndpoint", str(exc))
    if not local:
        return _failure(
            "NonLocalEndpoint",
            "daemon startup is limited to localhost endpoints",
        )
    try:
        validate_timeout(startup_timeout_seconds, name="startup timeout", margin=15)
    except ValueError as exc:
        return _failure("InvalidTimeout", str(exc))
    return None


def _attach_conflict(health, attach_existing, target: Optional[SharedTarget] = None):
    if not attach_existing and target is None:
        return None
    if target is not None and (health.get("host_connected") is not True
                               or health.get("worker_alive") is not True or health.get("recovery_required")):
        return _failure("HostNotReady", "The requested SOLIDWORKS host is not ready")
    host = health.get("host")
    if not isinstance(host, dict):
        host = {}
    owned, shared = host.get("owned_by_daemon"), host.get("shared_interactive")
    pid = host.get("process_id")
    if owned is False and shared is True:
        if target is not None and (type(pid) is not int or pid != target.pid):
            return _failure(
                "HostTargetConflict",
                f"Requested SOLIDWORKS PID {target.pid}, daemon reports PID {pid}. Check the endpoint.",
                process_id=pid, requested_pid=target.pid,
            )
        return None
    return _failure(
        "HostModeConflict",
        f"--attach-existing requires a shared host. Current PID {pid}, "
        f"owned_by_daemon={owned}, shared_interactive={shared}. Inspect daemon status before switching.",
        process_id=pid, owned_by_daemon=owned, shared_interactive=shared,
    )


def start_daemon(
    *,
    endpoint: str = DEFAULT_ENDPOINT,
    visible: bool = False,
    startup_timeout_seconds: float = 120.0,
    attach_existing: bool = False,
    tray: str = "auto",
    target: Optional[SharedTarget] = None,
) -> Dict[str, Any]:
    """Idempotently start a detached local daemon and wait for readiness."""
    from ..windows_tray import validate_mode
    validate_mode(tray)
    failure = _startup_preflight(endpoint, startup_timeout_seconds)
    if failure is not None:
        return failure

    try:
        response = call_daemon(
            "daemon.health", endpoint=endpoint, timeout_seconds=1.0,
            **({"connect_timeout_seconds": 3.0} if target is not None else {}),
        )
    except Exception as exc:
        if (target is not None and not _listener_refused(exc)) or not is_local_daemon_unreachable_error(exc):
            return _failure(type(exc).__name__, str(exc))
    else:
        if response.get("success"):
            health = response.get("result") or {}
            if not health.get("host_connected") or not health.get("worker_alive") or health.get("recovery_required"):
                return _failure("HostNotReady", "Check the tray or explicitly restart the disconnected daemon", health=health)
            conflict = _attach_conflict(health, attach_existing, target)
            if conflict:
                return conflict
            return {
                "success": True,
                "result": {
                    "started": False,
                    "already_running": True,
                    "endpoint": endpoint,
                    "health": response.get("result"),
                },
            }
        error = response.get("error") or {}
        return _failure(
            error.get("code", "DaemonError"),
            error.get("message", "daemon health check failed"),
        )

    host, port = parse_endpoint(endpoint)
    log_root = Path(
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("TEMP")
        or tempfile.gettempdir()
    )
    log_path = log_root / "SWCLI" / "logs" / f"daemon-{uuid.uuid4().hex}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "swcli",
        "daemon",
        "serve",
        "--host",
        host,
        "--port",
        str(port),
        "--startup-timeout",
        str(startup_timeout_seconds),
    ]
    if tray != "auto":
        command.extend(("--tray", tray))
    if visible:
        command.append("--visible")
    if attach_existing:
        command.append("--attach-existing")
    if target is not None:
        command.extend(target.arguments())

    creationflags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
    )
    try:
        command[0] = background_python()
        with log_path.open("xb") as log:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=creationflags,
            )
    except Exception as exc:
        return _failure(type(exc).__name__, str(exc), log=str(log_path))

    # The worker owns the operation timeout plus five seconds for startup IPC.
    # Leave another ten seconds for supervisor cleanup before the final wait.
    deadline = time.monotonic() + startup_timeout_seconds + 15.0
    last_error: Optional[BaseException] = None
    while time.monotonic() < deadline:
        try:
            response = call_daemon(
                "daemon.health", endpoint=endpoint, timeout_seconds=1.0
            )
            if response.get("success"):
                health = response.get("result") or {}
                if not health.get("host_connected") or not health.get("worker_alive") or health.get("recovery_required"):
                    return _failure("HostNotReady", "Check the tray or explicitly restart the disconnected daemon", health=health)
                conflict = _attach_conflict(health, attach_existing, target)
                if conflict:
                    return conflict
                return {
                    "success": True,
                    "result": {
                        "started": True,
                        "already_running": False,
                        "endpoint": endpoint,
                        "log": str(log_path),
                        "health": response.get("result"),
                    },
                }
        except Exception as exc:
            last_error = exc
        if process.poll() is not None:
            startup_error = _read_startup_failure(log_path) or {
                "code": "DaemonExited",
                "message": f"daemon exited during startup with code {process.returncode}",
            }
            return _startup_failure(log_path, **startup_error, attach_existing=attach_existing)
        time.sleep(0.25)

    message = f"daemon did not become ready within {startup_timeout_seconds:g}s"
    if last_error is not None:
        message = f"{message}: {last_error}"
    cleanup_error = _terminate_spawned_daemon(process)
    return _startup_failure(log_path, "StartupTimeout", message, attach_existing=attach_existing,
                            cleanup_error=cleanup_error)


def restart_daemon(
    *,
    endpoint: str = DEFAULT_ENDPOINT,
    visible: bool = False,
    startup_timeout_seconds: float = 120.0,
    attach_existing: bool = False,
    tray: str = "auto",
    connect_timeout_seconds: float = 3.0,
) -> Dict[str, Any]:
    """Stop a reachable daemon, then explicitly start a fresh host session."""

    from ..windows_tray import validate_mode
    validate_mode(tray)
    failure = _startup_preflight(endpoint, startup_timeout_seconds)
    if failure is not None:
        return failure

    try:
        connect_timeout_seconds = validate_timeout(connect_timeout_seconds, name="connection timeout")
    except ValueError as exc:
        return _failure("InvalidTimeout", str(exc))

    from ..daemon_manager import _windows_starter
    try:
        start = _windows_starter()
    except Exception as exc:
        return _failure(type(exc).__name__, str(exc))

    try:
        stopped = call_daemon(
            "daemon.shutdown",
            endpoint=endpoint,
            timeout_seconds=20.0,
            connect_timeout_seconds=connect_timeout_seconds,
        )
    except Exception as exc:
        if not _listener_refused(exc):
            return _shutdown_error(exc)
    else:
        if not stopped.get("success"):
            error = stopped.get("error") or {}
            return _failure(
                str(error.get("code", "DaemonError")),
                str(error.get("message", "daemon shutdown failed")),
            )

        # A closed Windows loopback port can take over two seconds to refuse.
        # A shorter poll timeout never observes that refusal, even after an ACK.
        deadline = time.monotonic() + 10.0
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                call_daemon(
                    "daemon.health",
                    endpoint=endpoint,
                    timeout_seconds=1.0,
                    connect_timeout_seconds=min(connect_timeout_seconds, remaining),
                )
            except Exception as exc:
                if _listener_refused(exc):
                    break
                # A closing server may reset the read-only health probe.
                # Keep polling for refusal without resubmitting shutdown.
                if not isinstance(exc, (ConnectionResetError, TimeoutError)):
                    return _failure(type(exc).__name__, str(exc))
            time.sleep(0.1)
        else:
            return _failure(
                "ShutdownTimeout",
                "daemon endpoint closure was not confirmed after shutdown",
            )

    return start(
        endpoint=endpoint,
        visible=visible,
        startup_timeout_seconds=startup_timeout_seconds,
        attach_existing=attach_existing,
        **({"tray": tray} if tray != "auto" else {}),
    )


def run(args: argparse.Namespace, *, desktop=False) -> int:
    command = args.daemon_command
    if command == "serve":
        try:
            validate_timeout(args.startup_timeout, name="startup timeout", margin=15)
        except ValueError as exc:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "action": "daemon.serve",
                        "error": {"code": "InvalidTimeout", "message": str(exc)},
                    }
                ),
                flush=True,
            )
            return 1
        if not 1 <= args.port <= 65535:
            raise SystemExit("swcli daemon serve: port must be between 1 and 65535")
        requested_pid = getattr(args, "attach_pid", None)
        created = getattr(args, "attach_filetime", None)
        workspace = None
        try:
            if requested_pid is not None or created is not None:
                if args.allow_remote:
                    raise ValueError("--attach-pid cannot be combined with --allow-remote")
                check_options(requested_pid, attach_existing=args.attach_existing,
                              host=args.host, platform=args.host_platform)
            security = ServerSecurity.load(getattr(args, "tls_cert", None), getattr(args, "tls_key", None),
                                           getattr(args, "auth_token_file", None))
            require_remote_bind_opt_in(args.host, allow_remote=args.allow_remote, secured=security.context is not None)
            if getattr(args, "workspace", None):
                from ..workspace import WorkspaceStore
                workspace = WorkspaceStore(args.workspace, args.workspace_max_bytes)
            settings = {"security": security} if security.context is not None else {}
            if workspace is not None:
                settings["workspace"] = workspace
            server = SwclidServer((args.host, args.port), **settings)
        except (OSError, ValueError) as exc:
            if workspace is not None:
                workspace.close()
            print(json.dumps({"ok": False, "action": "daemon.serve", "error": {
                "code": "InvalidRuntimeConfiguration", "message": str(exc)}}), flush=True)
            return 1
        manager = None
        tray_controller = None
        exit_code = 0

        def report_startup_host(host: Dict[str, Any]) -> None:
            print(
                json.dumps(
                    {
                        "ok": True,
                        "action": "daemon.startup",
                        "phase": "host-acquired",
                        "host": {
                            "process_id": host["process_id"],
                            "owned_by_daemon": host["owned_by_daemon"],
                        },
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                flush=True,
            )

        try:
            from ..windows_tray import start_tray
            try:
                tray_controller = start_tray(getattr(args, "tray", "auto"),
                                             endpoint=f"{args.host if args.host != '0.0.0.0' else '127.0.0.1'}:{args.port}",
                                             host_platform=args.host_platform)
            except RuntimeError as exc:
                raise WorkerStartupError("TrayUnavailable", str(exc)) from exc
            def create_manager(target=None):
                return WorkerManager(
                    visible=args.visible,
                    startup_timeout_seconds=args.startup_timeout,
                    host_platform=args.host_platform,
                    attach_existing=args.attach_existing or target is not None,
                    startup_reporter=report_startup_host,
                    **({"confirmed_target": target} if target is not None else {}),
                )

            if desktop:
                from ..windows_tray import _confirm_target
                manager = _confirm_target(lambda pid, verify: create_manager((pid, verify)),
                                          launch=create_manager)
                if manager is None:
                    return 0
            elif requested_pid is not None:
                try:
                    with pin(requested_pid, created) as (target, verify):
                        manager = create_manager((target.pid, verify))
                except (WorkerStartupError, TimeoutError):
                    raise
                except Exception as exc:
                    raise WorkerStartupError("HostTargetUnavailable", str(exc)) from exc
            else:
                manager = create_manager()
            server.manager = manager
            print(
                json.dumps(
                    {
                        "ok": True,
                        "action": "daemon.serve",
                        "endpoint": f"{args.host}:{args.port}",
                        "host": manager.host,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                flush=True,
            )
            if tray_controller is not None:
                tray_controller.ready(manager, allow_reconnect=(
                    args.host == "127.0.0.1" and args.host_platform == "windows"
                    and security.context is None and requested_pid is None))
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        except WorkerStartupError as exc:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "action": "daemon.serve",
                        "error": {"code": exc.code, "message": str(exc)},
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                flush=True,
            )
            exit_code = 1
        except TimeoutError as exc:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "action": "daemon.serve",
                        "error": {
                            "code": "WorkerStartupTimeout",
                            "message": str(exc),
                        },
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                flush=True,
            )
            exit_code = 1
        finally:
            if tray_controller is not None:
                tray_controller.close()
            try:
                server.server_close()
            except OSError as exc:
                print(json.dumps({"ok": False, "action": "workspace.cleanup", "error": {
                    "code": type(exc).__name__, "message": str(exc)}}), file=sys.stderr, flush=True)
                exit_code = 1
            finally:
                if manager is not None:
                    manager.close()
        return exit_code

    endpoint = (
        getattr(args, "daemon_endpoint", None)
        or getattr(args, "endpoint", None)
        or os.environ.get("SWCLI_ENDPOINT", DEFAULT_ENDPOINT)
    )
    connect_timeout = getattr(args, "connect_timeout", 3.0)
    invalid_wait = None
    if command == "stop":
        try:
            validate_timeout(connect_timeout, name="connection timeout")
        except ValueError as exc:
            invalid_wait = _failure("InvalidTimeout", str(exc))
    if invalid_wait is not None:
        response = dict(invalid_wait, outcome_unknown=False)
    elif command == "start":
        from ..daemon_manager import DaemonManager
        response = DaemonManager(
            endpoint=endpoint, host_launcher=getattr(args, "host_launcher", None),
        ).start(
            **({"attach_pid": args.attach_pid} if getattr(args, "attach_pid", None) is not None else {}),
            visible=args.visible,
            startup_timeout_seconds=args.startup_timeout,
            attach_existing=args.attach_existing,
            **({"tray": args.tray} if getattr(args, "tray", "auto") != "auto" else {}),
        )
    elif command == "status" and getattr(args, "details", False):
        from ..daemon_manager import DaemonManager
        response = DaemonManager(endpoint=endpoint).status()
    elif command == "restart":
        response = restart_daemon(
            endpoint=endpoint,
            connect_timeout_seconds=connect_timeout,
            visible=args.visible,
            startup_timeout_seconds=args.startup_timeout,
            attach_existing=args.attach_existing,
            **({"tray": args.tray} if getattr(args, "tray", "auto") != "auto" else {}),
        )
    else:
        operation = "daemon.health" if command == "status" else "daemon.shutdown"
        try:
            response = call_daemon(
                operation,
                endpoint=endpoint,
                timeout_seconds=10.0,
                connect_timeout_seconds=connect_timeout if command == "stop" else 1.0,
            )
        except Exception as exc:
            if (
                command == "stop"
                and is_local_endpoint(endpoint)
                and _listener_refused(exc)
            ):
                response = {
                    "success": True,
                    "result": {"stopping": False, "already_stopped": True},
                }
            elif command == "stop":
                response = _shutdown_error(exc)
            else:
                details = {}
                if getattr(exc, "_swcli_transport_phase", None) == "connect":
                    details["transport_phase"] = "connect"
                response = _failure(type(exc).__name__, str(exc), **details)

    if args.as_json:
        print(json.dumps(response, ensure_ascii=False, indent=2, sort_keys=True))
    elif response.get("success"):
        print(f"swcli daemon {command}: ok")
    else:
        error = response.get("error") or {}
        print(
            f"swcli daemon {command}: {error.get('code', 'failed')}: "
            f"{error.get('message', 'unknown error')}",
            file=sys.stderr,
        )
    return 0 if response.get("success") else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    return run(build_parser().parse_args(argv))
