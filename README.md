# Central de Controle

Modulo compartilhado para tomar decisao de acionamento de comandos a partir de eventos.

## Objetivo
Separar a logica de orquestracao dos produtores de evento (ex.: reconhecimento de queda)
e dos consumidores (ex.: notificador), permitindo reuso por outros projetos e equipes.

## Estrutura
```
control_center/
  __init__.py
  core.py
```

## Uso basico
```python
from control_center import ControlCenter, ControlEvent, default_fall_policy

center = ControlCenter(gateway=meu_gateway, default_cooldown_seconds=8.0)
center.register_policy("fall_confirmed", default_fall_policy)

event = ControlEvent(event_type="fall_confirmed", source="detector-x", payload={"confidence": 0.9})
decision = center.ingest(event)
```

## Rodar como microsservico (HTTP)

Suba um servidor HTTP com endpoints:
- `GET /health`
- `POST /events`

```bash
python -m control_center --host 0.0.0.0 --port 8000
```

### Docker Compose

Na pasta `central-controle/`:

```bash
docker compose up --build
```

Por padrao, o servico aponta o notificator para `http://host.docker.internal:9000`.
Se o notificador estiver em outra porta, ajuste `NOTIFIER_URL` no compose ou no `.env`.

Teste rapido:

```bash
curl -sS http://localhost:8000/health

curl -sS -X POST http://localhost:8000/events \
  -H 'Content-Type: application/json' \
  -d '{
    "event_type": "fall_confirmed",
    "source": "fall_detection:skeleton",
    "timestamp": 0,
    "payload": {
      "confidence": 1.0,
      "min_confidence": 0.5,
      "subject": "Queda detectada",
      "body": "Foi detectada uma queda. Verifique o idoso.",
      "media_path": "capturas_quedas/exemplo/snapshot.jpg"
    }
  }'
```

## Extensao
- Registre novas policies por tipo de evento com `register_policy`.
- Implemente novos gateways herdando de `NotificationGateway`.
