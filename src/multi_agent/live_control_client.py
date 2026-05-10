from __future__ import annotations

import json
import socket
import uuid
from dataclasses import dataclass
from typing import Any


DEFAULT_CONTROL_SOCKET = "/run/polimarket/live-trading-control.sock"


@dataclass(frozen=True)
class LiveControlResult:
    ok: bool
    message: str
    error_code: str | None = None
    data: dict[str, Any] | None = None


class LiveControlClient:
    def __init__(
        self,
        *,
        socket_path: str = DEFAULT_CONTROL_SOCKET,
        timeout_sec: float = 5.0,
    ) -> None:
        self._socket_path = str(socket_path).strip() or DEFAULT_CONTROL_SOCKET
        self._timeout_sec = max(float(timeout_sec), 0.1)

    def call(
        self,
        *,
        action: str,
        args_list: list[str] | None = None,
        actor: dict[str, Any] | None = None,
    ) -> LiveControlResult:
        if not hasattr(socket, "AF_UNIX"):
            return LiveControlResult(
                ok=False,
                error_code="unsupported_platform",
                message="Live runtime control is unsupported on this platform.",
            )

        request = {
            "version": 1,
            "request_id": str(uuid.uuid4()),
            "action": str(action or "").strip(),
            "args": {"args_list": list(args_list or [])},
            "actor": dict(actor or {"source": "telegram-router"}),
        }
        request_id = str(request["request_id"])

        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self._timeout_sec)
                sock.connect(self._socket_path)
                sock.sendall((json.dumps(request) + "\n").encode("utf-8"))

                response_data = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    response_data += chunk
                    if b"\n" in chunk:
                        break
        except FileNotFoundError:
            return LiveControlResult(
                ok=False,
                error_code="socket_missing",
                message="Live runtime control unavailable (socket missing).",
            )
        except ConnectionRefusedError:
            return LiveControlResult(
                ok=False,
                error_code="connection_refused",
                message="Live runtime control unavailable (connection refused).",
            )
        except socket.timeout:
            return LiveControlResult(
                ok=False,
                error_code="timeout",
                message="Live runtime control timeout.",
            )
        except OSError as exc:
            return LiveControlResult(
                ok=False,
                error_code="transport_error",
                message=f"Live runtime control transport error: {exc}",
            )

        if not response_data:
            return LiveControlResult(
                ok=False,
                error_code="no_response",
                message="Live runtime control returned no response.",
            )

        try:
            payload = json.loads(response_data.decode("utf-8"))
        except Exception as exc:
            return LiveControlResult(
                ok=False,
                error_code="invalid_response",
                message=f"Live runtime control invalid response: {exc}",
            )

        if payload.get("version") not in {None, 1}:
            return LiveControlResult(
                ok=False,
                error_code="unsupported_version",
                message=f"Live runtime control unsupported response version: {payload.get('version')}",
            )
        if payload.get("request_id") not in {None, request_id}:
            return LiveControlResult(
                ok=False,
                error_code="request_id_mismatch",
                message="Live runtime control response request_id mismatch.",
            )

        ok = bool(payload.get("ok"))
        message = str(payload.get("message") or ("[OK]" if ok else "Unknown error"))
        error_code = payload.get("error_code")
        data = payload.get("data")
        normalized_data = data if isinstance(data, dict) else None
        return LiveControlResult(
            ok=ok,
            message=message,
            error_code=str(error_code) if error_code is not None else None,
            data=normalized_data,
        )
