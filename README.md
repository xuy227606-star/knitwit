# 🧶 Knitwit — the gloriously tacky personal elf on a Fly.io Sprite

Built for **Fly.io Hack-mas 2026** (Dec 26, 2026 – Jan 1, 2027).

> Your personal elf lives on a hardware-isolated Fly.io Sprite, hears you through the **Deepgram** connector (nova-3), thinks through an **OpenRouter** connector, answers out loud with **Aura-2**, and remembers your people on its durable disk — every person it meets gets knitted into its ugly Christmas sweater.

- **Live demo:** https://knitwit-cac6l.sprites.app
- **Demo video (32s):** [`demo/knitwit-demo.mp4`](demo/knitwit-demo.mp4)
- **Screenshots:** `demo/shot-1-recording.png` … `demo/shot-4-gift-ideas.png`

## What it does

1. **Hold the mic and yarn.** "My mom loves gardening and hates candles. Her birthday is Dec 30, budget 40 dollars."
   The audio goes to the Sprite, which transcribes it with **Deepgram nova-3** *through the Sprites connector gateway* — no Deepgram key exists inside the Sprite.
2. **It remembers, on its own disk.** Knitwit turns the ramble into a person card (relationship, interests, things to avoid, budget, date, occasion), merges it into `/home/sprite/knitwit/data.json`, and knits a new patch onto its sweater. Sleeps don't erase it.
3. **It talks back.** A free OpenRouter model (via the OpenRouter connector, JSON-only output) writes the reply and the gift ideas; **Deepgram Aura-2** (also through the connector) speaks the reply in the browser.
4. **Ask for gift ideas.** Tap a knitted patch (or type "What should I get for Mom?") → 3 concrete gift ideas that respect the interests, dislikes and budget.
5. **"Who am I forgetting?"** → a summary of everyone, plus a **Knit Check** bar that surfaces the nearest date first ("next up is Mom — birthday Dec 30 (in 4 days) · budget $40").
6. **No microphone? No problem.** Type it, upload a voice note, or use the example chips. If the LLM times out or rate-limits, a deterministic fallback brain (regex extraction + a gift bank + tacky templates) keeps everything working — STT and TTS never depend on the LLM.

## Architecture

```
  Browser  ── ugly-sweater UI (snow, blinking lights, SVG knit, hold-to-talk MediaRecorder)
     │  POST /api/voice (webm/opus) · /api/tell (JSON) · GET /api/state
     ▼
  Fly.io Sprite "knitwit"   (Sprites 2, 8 vCPU / 8 GB, durable disk, auto-suspend after 30 s idle)
  ┌──────────────────────────────────────────────────────────────────────────────┐
  │  app/server.py — Python 3 stdlib only (no pip installs), http :8080         │
  │    /api/voice  ─► http://sprite.internal/v1/gateway/deepgram/<id>/v1/listen │
  │    /api/tell   ─► http://sprite.internal/v1/gateway/openrouter/<id>/v1/...  │
  │    reply audio ◄─ .../gateway/deepgram/<id>/v1/speak   (wav → data URI)     │
  │    memory      ─► ~/knitwit/data.json  (survives suspend / restart)          │
  └──────────────────────────────────────────────────────────────────────────────┘
        ▲                                    ▲
        │ gateway identifies this Sprite   │ credentials live in the gateway
        └── no API keys are stored inside the Sprite ──┘
```

- **Runs on a Sprite**: registered as the Sprite's `http` service (`python3 /home/sprite/knitwit/server.py`), public per-service URL.
- **Uses 2 Sprites connectors**: `deepgram` (speech → text, text → speech) and `openrouter` (LLM). Both are BYOK API-key connectors with `access_policy.name_prefix = "knitwit"`, so only this Sprite can use them.
- **Durable disk**: the people list and yarn counter live in `data.json` on the Sprite's root disk. The Sprite suspends after 30 s idle and wakes on the next request with its files intact.

## Endpoints

| Method | Path | What |
| --- | --- | --- |
| GET | `/` | The ugly sweater web app |
| GET | `/api/state` | `{people, yarns, knit_check}` |
| GET | `/api/health` | Sprite / connector counters / model names |
| POST | `/api/tell` | `{text}` → learn / gift / summary turn |
| POST | `/api/voice` | Raw audio bytes (`audio/webm`, `audio/wav`, …) → Deepgram listen → same turn |
| POST | `/api/speak` | `{text}` → `audio/wav` (Aura-2) |

Guards: 25 requests / 10 min per IP, audio ≤ 8 MB, ≤ 40 people.

## Deploy it yourself

1. **Turn on Sprites 2** for your org (dashboard → Sandboxes → *Turn on Sprites 2*), create a Sprite named something starting with `knitwit` (the access policy below uses that prefix).
2. **Create the two connectors** (dashboard → Sandboxes → Connectors → *Add connector*, or the Sprites API):
   - **Deepgram** (API key) — access policy *Name prefix*: `knitwit`
   - **OpenRouter** (API key) — access policy *Name prefix*: `knitwit`
3. **Copy the app into the Sprite** and register the service:

   ```bash
   curl -sS -X POST https://api.sprites.dev/v1/sprites \
     -H "Authorization: Bearer $SPRITES_TOKEN" -H "Sprites-Api-Version: 2026-12-01" \
     -H "Content-Type: application/json" -d '{"name":"knitwit"}'

   curl -sS -X PUT "https://api.sprites.dev/v1/sprites/knitwit/fs/write?path=/home/sprite/knitwit/server.py" \
     -H "Authorization: Bearer $SPRITES_TOKEN" -H "Sprites-Api-Version: 2026-12-01" \
     --data-binary @app/server.py
   curl -sS -X PUT "https://api.sprites.dev/v1/sprites/knitwit/fs/write?path=/home/sprite/knitwit/index.html" \
     -H "Authorization: Bearer $SPRITES_TOKEN" -H "Sprites-Api-Version: 2026-12-01" \
     --data-binary @app/index.html

   curl -sS -X PUT "https://api.sprites.dev/v1/sprites/knitwit/services/http" \
     -H "Authorization: Bearer $SPRITES_TOKEN" -H "Sprites-Api-Version: 2026-12-01" \
     -H "Content-Type: application/json" \
     -d '{"endpoint":{"port":8080,"protocol":"http"},"process":{"argv":["python3","/home/sprite/knitwit/server.py"]}}'

   curl -sS -X PUT "https://api.sprites.dev/v1/sprites/knitwit" \
     -H "Authorization: Bearer $SPRITES_TOKEN" -H "Sprites-Api-Version: 2026-12-01" \
     -H "Content-Type: application/json" -d '{"url_settings":{"auth":"public"}}'
   ```

4. Set the gateway URLs if your connector ids differ (they appear in `server.py` as defaults):

   | env var | default |
   | --- | --- |
   | `KNITWIT_DG_GATEWAY` | `http://sprite.internal/v1/gateway/deepgram/<connection id>` |
   | `KNITWIT_OR_GATEWAY` | `http://sprite.internal/v1/gateway/openrouter/<connection id>` |
   | `KNITWIT_LLM_MODELS` | `nvidia/nemotron-3.5-super-vl:free,openrouter/free` |
   | `KNITWIT_DATA_DIR` | `~/knitwit` |
   | `KNITWIT_PORT` | `8080` |

`tools/sprite_api.py` is the tiny helper used during the build (`exec <cmd>`, `put <file> <remote>`, `get`, `json <METHOD> <path>`).

## Notes & limits

- **Cost:** a Sprite is billed per second (CPU $0.0385/CPU-hr, memory $0.021875/GB-hr, hot storage $0.000683/GiB-hr) and suspends after 30 s idle (cold storage $0.000027/GiB-hr). The whole build + demo used about **$0.01** of Fly credit. A `spend_limit` of 90 cents was set as a guard.
- **Deepgram connector scope:** prerecorded audio (`POST /v1/listen`) and HTTP speech (`POST /v1/speak` / `/v2/speak`); WebSocket realtime and Voice Agent are not supported through the connector, which is why the browser records a clip and sends it.
- **Free LLM models** are rate-limited and take ~6–15 s (they spend reasoning tokens); `max_tokens` is set to 1400. Failures fall back to the deterministic brain.
- **Privacy:** free models do see the text you send. Don't type real sensitive details into a public demo; the sample people (Mom / Jamie / Dad) are made up.

## Files

```
app/server.py      zero-dependency HTTP server + agent logic (stdlib only)
app/index.html     the ugly sweater UI (inline CSS/JS, no build step)
tools/sprite_api.py tiny Sprites 2 API helper
demo/knitwit-demo.mp4   32 s demo (voice in → sweater patch → Knit Check → gift ideas)
demo/record_demo.py     Playwright recorder (fake microphone fed by a Deepgram voice note)
demo/shot-*.png         screenshots from the recording
```

Built with 🧶, too much red and green, and zero API keys inside the Sprite.
