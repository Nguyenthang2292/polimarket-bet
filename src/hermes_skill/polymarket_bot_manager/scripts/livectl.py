from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import uuid
from typing import Any

DEFAULT_CONTROL_SOCKET = "/run/polimarket/live-trading-control.sock"
TIMEOUT_SEC = 5.0


def _control_socket_path() -> str:
    return os.getenv("LIVE_TRADING_CONTROL_SOCKET_PATH", DEFAULT_CONTROL_SOCKET).strip() or DEFAULT_CONTROL_SOCKET


def send_control_request(action: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    request_id = str(uuid.uuid4())
    request = {
        "version": 1,
        "request_id": request_id,
        "action": action,
        "args": args or {},
        "actor": {
            "source": "hermes-cli",
        }
    }

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(TIMEOUT_SEC)
            sock.connect(_control_socket_path())
            sock.sendall((json.dumps(request) + "\n").encode("utf-8"))

            response_data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response_data += chunk
                if b"\n" in chunk:
                    break

            if not response_data:
                return {"ok": False, "message": "No response from live runtime", "error_code": "no_response"}

            payload = json.loads(response_data.decode("utf-8"))
            if payload.get("version") not in {None, 1}:
                return {
                    "ok": False,
                    "message": f"Unsupported live control response version: {payload.get('version')}",
                    "error_code": "unsupported_version",
                }
            if payload.get("request_id") not in {None, request_id}:
                return {
                    "ok": False,
                    "message": "Live runtime control response request_id mismatch",
                    "error_code": "request_id_mismatch",
                }
            return payload
    except FileNotFoundError:
        return {
            "ok": False,
            "message": "Live runtime control socket not found. Is live_trading running?",
            "error_code": "socket_missing"
        }
    except ConnectionRefusedError:
        return {
            "ok": False,
            "message": "Live runtime control connection refused. Is live_trading healthy?",
            "error_code": "connection_refused"
        }
    except socket.timeout:
        return {
            "ok": False,
            "message": "Live runtime control request timed out",
            "error_code": "timeout"
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": f"Error communicating with live runtime: {str(exc)}",
            "error_code": "internal_error"
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Hermes Live Trading Control Client")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # Subcommands
    sub.add_parser("status")
    sub.add_parser("balance")
    sub.add_parser("scan_now")

    p = sub.add_parser("provider_reset")
    p.add_argument("provider", choices=["all", "grok", "gemini"], nargs="?", default="all")

    p = sub.add_parser("prefilter")
    p.add_argument("state", choices=["on", "off"], nargs="?", default="")

    p = sub.add_parser("take_profit")
    p.add_argument("state", choices=["on", "off"], nargs="?", default="")

    p = sub.add_parser("order_cap")
    p.add_argument("amount", type=float, nargs="?", default=None)

    args = parser.parse_args()

    action_map = {
        "status": "status",
        "balance": "balance",
        "scan_now": "scan_now",
        "provider_reset": "provider_reset",
        "prefilter": "prefilter",
        "take_profit": "take_profit",
        "order_cap": "order_cap",
    }

    action = action_map.get(args.cmd)
    if not action:
        print(f"Unknown command: {args.cmd}")
        sys.exit(1)

    request_args: dict[str, Any] = {}
    if args.cmd == "provider_reset":
        request_args["args_list"] = [args.provider]
    elif args.cmd == "prefilter":
        if args.state:
            request_args["args_list"] = [args.state]
    elif args.cmd == "take_profit":
        if args.state:
            request_args["args_list"] = [args.state]
    elif args.cmd == "order_cap":
        if args.amount is not None:
            request_args["args_list"] = [str(args.amount)]

    response = send_control_request(action, request_args)

    if response.get("ok"):
        print(response.get("message", "[OK]"))
    else:
        print(f"[ERROR] {response.get('message', 'Unknown error')}")
        if response.get("error_code") == "socket_missing":
            # Suggest alternatives as per design
            print("\nHint: Live runtime control is unavailable. You can still check logs with:")
            print("python scripts/botctl.py logs live_trading")
        sys.exit(1)


if __name__ == "__main__":
    main()
