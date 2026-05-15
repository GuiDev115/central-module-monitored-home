from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .core import ControlCenter, ControlEvent, SubprocessNotificationGateway, default_fall_policy
from .core import HttpNotificationGateway


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    value = value.strip().lower()
    return value not in {"0", "false", "no", "off", ""}


def _default_notifier_script() -> Path:
    # central-controle/control_center/server.py -> .../central-controle/control_center
    # parents[2] -> workspace root (pasta que contem central-controle e notificador-quedas)
    root = Path(__file__).resolve().parents[2]
    return root / "notificador-quedas" / "send_alert.py"


def create_control_center() -> ControlCenter:
    notifier_script = Path(os.environ.get("NOTIFIER_SCRIPT", "") or _default_notifier_script())
    notifier_enabled = _parse_bool(os.environ.get("ENABLE_NOTIFIER"), default=True)
    notifier_url = (os.environ.get("NOTIFIER_URL") or "").strip()

    disabled_commands_raw = os.environ.get("DISABLED_COMMANDS", "")
    disabled_commands = {c.strip() for c in disabled_commands_raw.split(",") if c.strip()}

    cooldown = float(os.environ.get("CONTROL_COOLDOWN_SECONDS", "8.0"))

    if notifier_url:
        gateway = HttpNotificationGateway(
            notifier_url=notifier_url,
            enabled=notifier_enabled,
        )
    else:
        gateway = SubprocessNotificationGateway(
            notifier_script=notifier_script,
            enabled=notifier_enabled,
        )

    center = ControlCenter(
        gateway=gateway,
        default_cooldown_seconds=cooldown,
        disabled_commands=disabled_commands,
    )
    center.register_policy("fall_confirmed", default_fall_policy)
    return center


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json_body(handler: BaseHTTPRequestHandler, max_bytes: int = 256_000) -> Any:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length <= 0:
        raise ValueError("body vazio")
    if length > max_bytes:
        raise ValueError("body grande demais")
    raw = handler.rfile.read(length)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"json invalido: {exc}") from exc


def _validate_event(data: Any) -> ControlEvent:
    if not isinstance(data, dict):
        raise ValueError("evento deve ser um objeto JSON")

    event_type = data.get("event_type")
    source = data.get("source")
    payload = data.get("payload")
    timestamp = data.get("timestamp")

    if not isinstance(event_type, str) or not event_type:
        raise ValueError("event_type obrigatorio")
    if not isinstance(source, str) or not source:
        raise ValueError("source obrigatorio")
    if not isinstance(payload, dict):
        raise ValueError("payload deve ser objeto")

    event = ControlEvent(event_type=event_type, source=source, payload=payload)

    if timestamp is not None:
        try:
            event.timestamp = float(timestamp)
        except Exception as exc:
            raise ValueError("timestamp deve ser numero") from exc

    return event


class ControlHTTPServer(ThreadingHTTPServer):
    control_center: ControlCenter


class ControlRequestHandler(BaseHTTPRequestHandler):
    server: ControlHTTPServer

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # Mantem logging simples e consistente.
        print(f"[control-center] {self.address_string()} - {format % args}")

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/health":
            _json_response(self, 200, {"status": "ok"})
            return
        _json_response(self, 404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path != "/events":
            _json_response(self, 404, {"error": "not_found"})
            return

        try:
            data = _read_json_body(self)
            event = _validate_event(data)
        except ValueError as exc:
            _json_response(self, 400, {"error": "bad_request", "detail": str(exc)})
            return

        decision = self.server.control_center.ingest(event)
        payload: dict[str, Any] = asdict(decision)
        _json_response(self, 200, payload)


def run_server(host: str, port: int) -> None:
    center = create_control_center()
    httpd = ControlHTTPServer((host, port), ControlRequestHandler)
    httpd.control_center = center
    print(f"[control-center] escutando em http://{host}:{port}")
    httpd.serve_forever()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Microsservico central-controle (HTTP)")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args(argv)

    run_server(args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
