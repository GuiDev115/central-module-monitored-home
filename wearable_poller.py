"""
Poller para o detector vestível ESP32.

Lê periodicamente http://<ESP32_IP>/queda.json e encaminha eventos
confirmados para o módulo central via POST /events.

Uso:
    python wearable_poller.py --esp32-url http://10.46.162.185 --central-module-url http://localhost:8000

Variáveis de ambiente (alternativa aos args):
    ESP32_URL               URL base do ESP32 (ex: http://10.46.162.185)
    CENTRAL_MODULE_URL      URL do módulo central (padrão: http://localhost:8000)
    WEARABLE_POLL_INTERVAL  Intervalo de polling em segundos (padrão: 2.0)
    WEARABLE_MIN_PROB       Probabilidade mínima (0-100) para acionar alerta (padrão: 70)
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from datetime import datetime


def fetch_esp32_json(esp32_url: str, timeout: float = 5.0) -> dict | None:
    url = esp32_url.rstrip("/") + "/queda.json"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"[wearable-poller] erro ao ler ESP32 ({url}): {exc}")
        return None


def post_event(central_url: str, event: dict, timeout: float = 8.0) -> dict | None:
    body = json.dumps(event, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        central_url.rstrip("/") + "/events",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"[wearable-poller] erro ao contatar central-module ({central_url}): {exc}")
        return None


def build_event(data: dict, min_prob: float) -> dict:
    prob = float(data.get("probabilidade_porcentagem", 0))
    impacto = float(data.get("impacto_g", 0))
    vel_ang = float(data.get("velocidade_angular_degs", 0))
    tempo_ms = int(data.get("tempo_execucao_ms", 0))
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    subject = f"Queda detectada (vestível) em {now_str}"
    body = (
        f"Detector: ESP32 vestível\n"
        f"Impacto: {impacto:.2f} g\n"
        f"Velocidade angular: {vel_ang:.1f} °/s\n"
        f"Probabilidade: {prob:.0f}%\n"
        f"Tempo ESP32: {tempo_ms} ms"
    )

    return {
        "event_type": "fall_confirmed",
        "source": "wearable-esp32",
        "timestamp": time.time(),
        "payload": {
            "confidence": prob / 100.0,
            "min_confidence": min_prob / 100.0,
            "subject": subject,
            "body": body,
            "media_path": None,
            "disable_notifications": False,
        },
    }


def run_poller(
    esp32_url: str,
    central_url: str,
    poll_interval: float,
    min_prob: float,
) -> None:
    print(f"[wearable-poller] iniciando — ESP32: {esp32_url} | central: {central_url}")
    print(f"[wearable-poller] intervalo: {poll_interval}s | prob. mínima: {min_prob:.0f}%")

    last_seen_tempo_ms: int | None = None

    while True:
        data = fetch_esp32_json(esp32_url)

        if data is not None:
            alerta = bool(data.get("alerta_confirmado", False))
            prob = float(data.get("probabilidade_porcentagem", 0))
            tempo_ms = int(data.get("tempo_execucao_ms", 0))

            is_new_event = tempo_ms != last_seen_tempo_ms

            if alerta and prob >= min_prob and is_new_event:
                last_seen_tempo_ms = tempo_ms
                print(
                    f"[wearable-poller] queda detectada — prob={prob:.0f}% "
                    f"impacto={data.get('impacto_g')}g tempo={tempo_ms}ms"
                )
                event = build_event(data, min_prob)
                result = post_event(central_url, event)
                if result:
                    triggered = result.get("should_trigger", False)
                    reason = result.get("reason", "")
                    print(f"[wearable-poller] central-module: triggered={triggered} reason={reason!r}")
            elif is_new_event and tempo_ms != 0:
                last_seen_tempo_ms = tempo_ms
                if alerta and prob < min_prob:
                    print(f"[wearable-poller] alerta ignorado — prob={prob:.0f}% abaixo do mínimo ({min_prob:.0f}%)")

        time.sleep(poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Poller do detector vestível ESP32")
    parser.add_argument(
        "--esp32-url",
        default=os.environ.get("ESP32_URL", ""),
        help="URL base do ESP32 (ex: http://10.46.162.185)",
    )
    parser.add_argument(
        "--central-module-url",
        default=os.environ.get("CENTRAL_MODULE_URL", "http://localhost:8000"),
        help="URL do módulo central de controle",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=float(os.environ.get("WEARABLE_POLL_INTERVAL", "2.0")),
        help="Intervalo de polling em segundos (padrão: 2.0)",
    )
    parser.add_argument(
        "--min-prob",
        type=float,
        default=float(os.environ.get("WEARABLE_MIN_PROB", "70")),
        help="Probabilidade mínima (0-100) para acionar alerta (padrão: 70)",
    )
    args = parser.parse_args()

    if not args.esp32_url:
        parser.error("--esp32-url é obrigatório (ou defina ESP32_URL)")

    run_poller(
        esp32_url=args.esp32_url,
        central_url=args.central_module_url,
        poll_interval=args.poll_interval,
        min_prob=args.min_prob,
    )


if __name__ == "__main__":
    main()
