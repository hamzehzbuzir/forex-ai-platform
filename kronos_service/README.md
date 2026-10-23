---
title: ForexAI Kronos
emoji: 🔮
colorFrom: indigo
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
---

# Kronos forecast service

HTTP wrapper around [Kronos](https://github.com/shiyu-coder/Kronos) (MIT), the
open-source candlestick foundation model. The ForexAI backend calls it as a
shadow advisor: for a trade candidate it returns the probability that price
reaches the take-profit before the stop-loss, based on sampled future paths.

## Deploy on a free Hugging Face Space

1. Create a new Space, SDK **Docker**, hardware **CPU basic (free)**.
2. Upload `Dockerfile`, `requirements.txt`, `app.py` and this `README.md`.
3. In the Space settings add a secret `KRONOS_API_KEY` (any long random string).
4. Put the Space URL and the same key in the backend environment:
   `KRONOS_API_URL=https://<user>-<space>.hf.space` and `KRONOS_API_KEY=...`.

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `KRONOS_MODEL` | `NeoQuasar/Kronos-mini` | `NeoQuasar/Kronos-small` for the larger model |
| `KRONOS_TOKENIZER` | `NeoQuasar/Kronos-Tokenizer-2k` | use `NeoQuasar/Kronos-Tokenizer-base` with small/base |
| `KRONOS_API_KEY` | empty (no auth) | required `X-Kronos-Key` header value |
| `KRONOS_MAX_PATHS` | `32` | upper bound for sampled paths per request |
| `KRONOS_MAX_HORIZON` | `48` | upper bound for forecast bars |
| `KRONOS_THREADS` | `2` | torch threads; match the Space's vCPUs |

## API

`POST /forecast`

```json
{
  "candles": [{"time": 1792720800, "open": 3992.1, "high": 4024.5, "low": 3986.7, "close": 4017.8, "volume": 42672}],
  "horizon": 24,
  "paths": 16,
  "direction": "BUY",
  "stop_loss": 3990.0,
  "take_profit": 4045.0,
  "spread": 0.30
}
```

Candles are bid prices; `spread` (price units) is added when testing a SELL's
stop and target. Each sampled path is shifted to start at the last close, and
forecast timestamps skip the market's closed hours.

Returns `p_up`, `median_return`, `close_quantiles`, and — when levels are
given — `p_take_profit_first`, `p_stop_loss_first`, `p_unresolved`.
