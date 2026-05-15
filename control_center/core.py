from __future__ import annotations

import os
import subprocess
import sys
import time
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
import urllib.request


@dataclass
class ControlEvent:
    event_type: str
    source: str
    payload: dict
    timestamp: float = field(default_factory=time.time)


@dataclass
class ControlDecision:
    should_trigger: bool
    reason: str
    command: str | None = None
    metadata: dict = field(default_factory=dict)


class NotificationGateway:
    def trigger(self, decision: ControlDecision, event: ControlEvent) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class SubprocessNotificationGateway(NotificationGateway):
    def __init__(self, notifier_script: str | Path, enabled: bool = True, python_executable: str | None = None):
        self.enabled = enabled
        self.notifier_script = Path(notifier_script)
        self.python_executable = python_executable or sys.executable

    def trigger(self, decision: ControlDecision, event: ControlEvent) -> None:
        if not self.enabled:
            return
        if not self.notifier_script.exists():
            print(f"[control-center] script de notificador nao encontrado: {self.notifier_script}")
            return

        subject = str(event.payload.get("subject", "Queda detectada"))
        body = str(event.payload.get("body", "Foi detectada uma queda. Verifique o idoso."))
        media_path = event.payload.get("media_path")

        command = [self.python_executable, str(self.notifier_script), "--subject", subject, "--body", body]
        if media_path:
            command.extend(["--media", str(media_path)])

        env = os.environ.copy()
        disable_notifications = event.payload.get("disable_notifications", False)
        if disable_notifications:
            env["ENABLE_EMAIL"] = "0"
            env["ENABLE_TELEGRAM"] = "0"

        try:
            subprocess.run(command, check=True, env=env, cwd=str(self.notifier_script.parent))
            print(f"[control-center] notificacao executada ({decision.command})")
        except Exception as exc:
            print(f"[control-center] falha ao executar notificador: {exc}")


class HttpNotificationGateway(NotificationGateway):
    def __init__(self, notifier_url: str, enabled: bool = True, timeout_seconds: float = 8.0):
        self.enabled = enabled
        self.notifier_url = notifier_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def trigger(self, decision: ControlDecision, event: ControlEvent) -> None:
        if not self.enabled:
            return

        payload = {
            "subject": str(event.payload.get("subject", "Queda detectada")),
            "body": str(event.payload.get("body", "Foi detectada uma queda. Verifique o idoso.")),
            "media_path": event.payload.get("media_path"),
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.notifier_url + "/notify",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                resp.read()
            print(f"[control-center] notificacao HTTP executada ({decision.command})")
        except Exception as exc:
            print(f"[control-center] falha ao acionar notificador HTTP: {exc}")


Policy = Callable[[ControlEvent], ControlDecision]


class ControlCenter:
    def __init__(
        self,
        gateway: NotificationGateway,
        default_cooldown_seconds: float = 8.0,
        disabled_commands: set[str] | None = None,
    ):
        self.gateway = gateway
        self.default_cooldown_seconds = default_cooldown_seconds
        self.disabled_commands = disabled_commands or set()
        self._policies: dict[str, Policy] = {}
        self._last_trigger_by_command: dict[str, float] = {}

    def register_policy(self, event_type: str, policy: Policy) -> None:
        self._policies[event_type] = policy

    def ingest(self, event: ControlEvent) -> ControlDecision:
        policy = self._policies.get(event.event_type, self._default_ignore_policy)
        decision = policy(event)

        if not decision.should_trigger:
            return decision

        command = decision.command or "notify"
        if command in self.disabled_commands:
            return ControlDecision(False, f"comando desabilitado: {command}", command=command)

        now = event.timestamp
        last_ts = self._last_trigger_by_command.get(command, 0.0)
        if (now - last_ts) < self.default_cooldown_seconds:
            return ControlDecision(False, f"cooldown ativo para comando {command}", command=command)

        self._last_trigger_by_command[command] = now
        self.gateway.trigger(decision, event)
        return decision

    @staticmethod
    def _default_ignore_policy(event: ControlEvent) -> ControlDecision:
        return ControlDecision(False, f"evento ignorado: {event.event_type}")


def default_fall_policy(event: ControlEvent) -> ControlDecision:
    if bool(event.payload.get("disable_notifications", False)):
        return ControlDecision(False, "notificacoes desabilitadas no payload", command="notify_fall")

    confidence = float(event.payload.get("confidence", 1.0))
    min_confidence = float(event.payload.get("min_confidence", 0.5))
    if confidence < min_confidence:
        return ControlDecision(False, f"confianca baixa ({confidence:.2f} < {min_confidence:.2f})", command="notify_fall")

    return ControlDecision(
        should_trigger=True,
        reason="queda confirmada",
        command="notify_fall",
        metadata={
            "event_type": event.event_type,
            "source": event.source,
            "confidence": confidence,
        },
    )
