"""Newline-delimited JSON client for the local swclid service."""

from __future__ import annotations

import json
import os
import socket
import uuid
from typing import Any, Dict, Optional, Tuple

from .. import PROTOCOL_VERSION
from ..secure_transport import ClientSecurity
from .timeouts import validate_timeout


DEFAULT_ENDPOINT = "127.0.0.1:18495"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


def parse_endpoint(endpoint: str) -> Tuple[str, int]:
    host, separator, raw_port = endpoint.rpartition(":")
    if not separator or not host or not raw_port:
        raise ValueError("endpoint must use HOST:PORT")
    port = int(raw_port)
    if not 1 <= port <= 65535:
        raise ValueError("endpoint port must be between 1 and 65535")
    return host, port


def validate_selectors(session_id: Optional[str], document_id: Optional[str]) -> None:
    """Only omission may select the default session or its current document."""
    for name, value in (("session_id", session_id), ("document_id", document_id)):
        if value is not None and (not isinstance(value, str) or not value):
            raise ValueError(f"{name} must be a nonempty string when specified")


def call_daemon(
    operation: str,
    parameters: Optional[Dict[str, Any]] = None,
    *,
    endpoint: Optional[str] = None,
    timeout_seconds: float = 600.0,
    connect_timeout_seconds: Optional[float] = None,
    request_id: Optional[str] = None,
    session_id: Optional[str] = None,
    document_id: Optional[str] = None,
    expected_update_stamp: Optional[int] = None,
    lease_id: Optional[str] = None,
    security: Optional[ClientSecurity] = None,
) -> Dict[str, Any]:
    """Submit one typed operation to swclid and return its protocol response."""

    validate_selectors(session_id, document_id)
    timeout_seconds = validate_timeout(
        timeout_seconds, name="request timeout", margin=10
    )
    if connect_timeout_seconds is not None:
        connect_timeout_seconds = validate_timeout(
            connect_timeout_seconds, name="connection timeout"
        )

    try:
        if security is None:
            security = ClientSecurity.from_environment()
    except Exception as exc:
        exc._swcli_transport_phase = "configuration"
        raise

    selected_endpoint = endpoint or os.environ.get(
        "SWCLI_ENDPOINT", DEFAULT_ENDPOINT
    )
    host, port = parse_endpoint(selected_endpoint)
    request = {
        "api_version": PROTOCOL_VERSION,
        "request_id": request_id or str(uuid.uuid4()),
        "operation": operation,
        "parameters": parameters or {},
        "timeout_ms": max(1, int(timeout_seconds * 1000)),
    }
    if session_id is not None:
        request["session_id"] = session_id
    if document_id is not None:
        request["document_id"] = document_id
    if expected_update_stamp is not None:
        request["expected_update_stamp"] = expected_update_stamp
    if lease_id is not None:
        request["lease_id"] = lease_id
    encoded = (
        json.dumps(
            request, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
        + b"\n"
    )

    connect_timeout = (
        timeout_seconds if connect_timeout_seconds is None else connect_timeout_seconds
    )
    try:
        transport = socket.create_connection((host, port), timeout=connect_timeout)
    except OSError as exc:
        # Preserve the exception type/message; lifecycle diagnostics need to
        # distinguish a failed connect from a timeout reading an RPC response.
        exc._swcli_transport_phase = "connect"
        raise
    transport = security.wrap(transport, host)
    with transport as connection:
        reader = connection.makefile("rb")
        try:
            if security.context is not None:
                connection.settimeout(min(connect_timeout, 5.0))
                security.authenticate(connection, reader)
            connection.settimeout(timeout_seconds + 10.0)
            connection.sendall(encoded)
            line = reader.readline(MAX_RESPONSE_BYTES + 1)
        finally:
            reader.close()
    if not line:
        raise ConnectionError("swclid closed the connection without a response")
    if len(line) > MAX_RESPONSE_BYTES:
        raise ValueError("swclid response exceeds the maximum supported size")
    response = json.loads(line.decode("utf-8"))
    if response.get("request_id") != request["request_id"]:
        raise ValueError(
            "swclid returned a mismatched request_id "
            f"(expected {request['request_id']!r}, "
            f"received {response.get('request_id')!r})"
        )
    return response


class InvalidActionReply(ValueError):
    """Do not promote an unverified result to a successful write receipt."""

    def __init__(self, operation, response, message):
        super().__init__(f"{operation}: {message}")
        self.details = {}
        if isinstance(response, dict):
            if "error" in response:
                self.details["daemon_error"] = response["error"]
            result = response.get("result")
            # A contradictory acknowledgment can still describe an actual write.
            # Never project another operation's fields as the requested result.
            if (response.get("success") is False and isinstance(result, dict)
                    and result.get("action") == operation and result.get("ok") is True):
                self.details["unverified_result"] = result


def check_action_status(operation, response):
    """Check the action before flattening a CLI reply or forwarding it to MCP."""
    result = response.get("result")
    if not isinstance(result, dict):
        return
    if "action" in result and result["action"] != operation:
        raise InvalidActionReply(operation, response, "result action differs from request")
    if result.get("ok") is True and response.get("success") is not True:
        raise InvalidActionReply(operation, response, "failed response contains a successful result")


def call_checked_daemon(operation: str, *args, **kwargs) -> Dict[str, Any]:
    """Validate ordinary action receipts for CLI and MCP at the wire boundary.

    The SDK performs its own checks and retains the raw envelope on ProtocolError.
    Control calls and request-bound contracts use their dedicated validators.
    """
    response = call_daemon(operation, *args, **kwargs)
    # Failure receipts can include partial native observations, which need
    # not satisfy a success schema. The presenters still check their status.
    if response.get("success") is False or operation.startswith(("daemon.", "workspace.")):
        return response
    from ..operation_schemas import OPERATION_CATALOG
    from ..reply_contracts import CONTRACTS
    if operation not in OPERATION_CATALOG or operation in CONTRACTS:
        return response
    from jsonschema import Draft202012Validator, ValidationError
    from ..protocol import load_schema
    from ..result_schemas import validate_operation_result
    try:
        Draft202012Validator(load_schema("response")).validate(response)
        validate_operation_result(operation, response["result"])
    except (ValidationError, ValueError, TypeError, KeyError, OverflowError, RuntimeError) as exc:
        raise InvalidActionReply(operation, response, "invalid daemon receipt") from exc
    return response
