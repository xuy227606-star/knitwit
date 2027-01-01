# 🧶 Knitwit — the $0.01 talking ugly Christmas sweater that remembers who you forgot to buy gifts for

**Fly.io Hack-mas 2026 entry** · a personal elf on a **Fly.io Sprite** (Sprites 2) · uses **2 Sprites connectors** (Deepgram + OpenRouter) · ~1,100 lines of app code, Python 3 stdlib only, zero pip installs, zero build step.

Hold the mic and say *"My mom loves gardening, hates candles. Her birthday is Dec 30, budget 40 dollars."* Knitwit hears you through the **Deepgram connector (nova-3)**, knits a patch for Mom onto its ugly sweater, writes her into `data.json` on the **Sprite's own durable disk**, and **answers out loud (Aura-2)** with 3 gift ideas that respect her dislikes and your budget. Ask **"Who am I forgetting?"** and its **Knit Check** bar tells you who is next — and how many days you have left.

**▶ Live demo:** https://knitwit-cac6l.sprites.app *(paused since 2026-12-28 — Fly.io returns HTTP 402 `payment_method_required`: the Free-plan $1 credit ran out and no card was added; the Sprite is suspended, not deleted)*
**🧶 Static demo mirror (always online):** https://slowdays.cv/knitwit/ — the 32-second video, 4 screenshots and the full write-up, hosted zero-cost
**🎬 32-second video:** [X post](https://x.com/Ethenoai/status/2136640632055865767) · [`demo/knitwit-demo.mp4`](demo/knitwit-demo.mp4)
**🧾 Code:** this repo — [`app/server.py`](app/server.py) (agent + HTTP server) · [`app/index.html`](app/index.html) (ugly-sweater UI)

> ⏳ **Honest demo window:** the live Sprite ran on Fly's Free-plan **$1 credit, which ran out 2026-12-28 00:00 UTC (08:00 Dec 28, CST)** — the URL now answers HTTP 402 `payment_method_required` (billing status `TRIAL_ENDED`) and the Sprite is suspended, not deleted; adding a card was deliberately out of scope. The 32-second video, the four screenshots in [`demo/`](demo/) and all the source here stay live — a **static demo mirror** is at https://slowdays.cv/knitwit/, and [Deploy it yourself](#deploy-it-yourself) rebuilds it on your own Fly account in about five minutes. Build + recording spent about **$0.01** of that credit.
>
> 🔑 **No API keys on the Sprite.** Deepgram and OpenRouter are both Sprites connectors: the gateway identifies this Sprite and attaches the stored credential on the way out.

**The one-sentence design tradeoff:** we keep state in a JSON file on the Sprite's durable disk instead of an external database — zero setup, no network hop, survives suspend — at the cost of single-Sprite, single-shared-sweater state (see [Design tradeoffs](#design-tradeoffs)).

## ⏱ 30-second judge tour

| Time | Do this | What you should see |
| --- | --- | --- |
| 0–5 s | Open https://knitwit-cac6l.sprites.app and hold the 🎤 button (or click the chip **👩 Mom · gardening · Dec 30**). Sprite paused? The [static mirror](https://slowdays.cv/knitwit/) has the whole flow on video + screenshots. | Snow, blinking lights, a knitted patch per person, a **Knit Check** bar on top. No mic? Type below, upload a voice note, or click a chip. |
| 5–15 s | Say *"My mom loves gardening and hates candles. Her birthday is Dec 30, budget 40 dollars."* → let go | "👂 Deepgram heard: …" → a new **Mom** patch pops onto the sweater, an Aura-2 voice reply plays, Knit Check flips to *"next up is Mom — birthday Dec 30 (in 4 days) · budget $40"* |
| 15–20 s | Click the Mom patch (or the chip **🎁 Gift ideas for Mom**) | 3 concrete gift ideas that dodge candles and stay under $40. |
| 20–30 s | Refresh the page, then skim the [architecture](#architecture) | People, patches and the yarn count come back from disk: the sweater survives suspend and restart. |
| Bonus | Watch the 32 s capture: [X post](https://x.com/Ethenoai/status/2136640632055865767) · `demo/shot-1-recording.png` … `shot-4-gift-ideas.png` | The same loop recorded end-to-end on the live Sprite. |

## What it does

1. **Hold the mic and yarn.** A short clip goes to the Sprite, which transcribes it with **Deepgram nova-3** *through the Sprites connector gateway* — no Deepgram key exists inside the Sprite.
2. **It remembers, on its own disk.** Knitwit turns the ramble into a person card (relationship, interests, things to avoid, budget, date, occasion), merges it into `/home/sprite/knitwit/data.json`, and knits a new patch onto its sweater. Sleep doesn't erase it.
3. **It talks back.** A free OpenRouter model (via the OpenRouter connector, JSON-only output) writes the reply and the gift ideas; **Deepgram Aura-2** (also through the connector) speaks the reply in the browser.
4. **Ask for gift ideas.** Tap a knitted patch (or type "What should I get for Mom?") → 3 concrete gift ideas that respect the interests, dislikes and budget.
5. **"Who am I forgetting?"** → a summary of everyone, plus a **Knit Check** bar that surfaces the nearest date first ("next up is Mom — birthday Dec 30 (in 4 days) · budget $40").
6. **No microphone? No problem.** Type it, upload a voice note, or use the example chips. If the LLM times out or rate-limits, a deterministic fallback brain (regex extraction + a built-in gift bank + tacky templates) keeps everything working — STT and TTS never depend on the LLM.

## Design tradeoffs

- **Disk-backed Sprite persistence over an external database** *(the one-sentence version is at the top)*. `~/knitwit/data.json` is written atomically (temp file + `os.replace`) and read on every turn; it survives the Sprite's 30 s idle suspend, costs nothing, and adds no network hop. The price: state belongs to one Sprite — no multi-instance sharing, no per-user isolation (the public demo is one shared, 40-person sweater). For a personal elf that remembers a handful of people, a managed DB round trip would buy nothing.
- **Push-to-talk clips over live streaming.** The Sprites Deepgram connector covers prerecorded `POST /v1/listen` and HTTP `POST /v1/speak` — no WebSocket — so the browser records a clip with `MediaRecorder` and sends it. You wait ~1–2 s after you stop talking; in exchange, no credential ever touches the Sprite.
- **A free OpenRouter model + a deterministic fallback over paid-LLM reliability.** Free models can take 6–15 s and rate-limit; when they fail, regex extraction, a built-in gift bank and tacky templates keep STT, TTS, memory and gift ideas working. The price: fallback suggestions are generic.
- **A hand-made single-file UI over a framework.** `app/index.html` is one 28 KB file with inline CSS/JS (inline SVG sweater, snow, blinking lights, Web Audio jingle) — no build step, nothing to install; the price is a smaller toolbox than React.

## Architecture

```
  Browser  ── ugly-sweater UI (snow, blinking lights, SVG knit, hold-to-talk MediaRecorder)
     │  POST /api/voice (webm/opus) · /api/tell (JSON) · GET /api/state
     ▼
  Fly.io Sprite "knitwit"   (Sprites 2, 8 CPU / 8 GB, durable disk, auto-suspend after 30 s idle)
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

Guards: 25 POSTs / 10 min per IP (GETs are not rate-limited), audio uploads capped at ~8 MB, ≤ 40 people in the sweater.

## Deploy it yourself

Every command below matches the Sprites 2 OpenAPI (`Sprites-Api-Version: 2026-12-01`, `https://api.sprites.dev`); it is the same sequence used to build the live demo. You need a Fly.io account, a Sprites token (`$SPRITES_TOKEN`), and your own Deepgram + OpenRouter API keys to store in the two connectors.

1. **Turn on Sprites 2** for your org (dashboard → Sandboxes → *Turn on Sprites 2*), and make sure the Sprite name starts with `knitwit` (the connector access policy below uses that name prefix).
2. **Create the two connectors** (dashboard → Sandboxes → Connectors → *Add connector*, or the Sprites API):
   - **Deepgram** (API key) — access policy *Name prefix*: `knitwit`
   - **OpenRouter** (API key) — access policy *Name prefix*: `knitwit`
3. **Create the Sprite, copy the app in, and register the service:**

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

4. **Point the gateway URLs at your own connectors.** The defaults in `server.py` are the demo Sprite's connector ids; the gateway only lets Sprites matching your connector's access policy through, so pass your own ids via the service's `process.env` (or edit `app/server.py` before uploading):

   | env var | default |
   | --- | --- |
   | `KNITWIT_DG_GATEWAY` | `http://sprite.internal/v1/gateway/deepgram/<connection id>` |
   | `KNITWIT_OR_GATEWAY` | `http://sprite.internal/v1/gateway/openrouter/<connection id>` |
   | `KNITWIT_LLM_MODELS` | `nvidia/nemotron-3.5-super-vl:free,openrouter/free` |
   | `KNITWIT_DATA_DIR` | `~/knitwit` |
   | `KNITWIT_PORT` | `8080` |
   | `KNITWIT_STT_MODEL` | `nova-3` |
   | `KNITWIT_TTS_MODEL` | `aura-2-thalia-en` |

`tools/sprite_api.py` is the tiny helper used during the build (`exec <cmd>`, `put <file> <remote>`, `get`, `json <METHOD> <path>`).

## Honest limitations

- **The live demo has a deadline.** It ran on a Free-plan **$1 Fly.io credit that ran out 2026-12-28 00:00 UTC (08:00 Dec 28 CST)**; the URL now returns HTTP 402 `payment_method_required` and the Sprite is suspended (not deleted). The [32 s video](https://x.com/Ethenoai/status/2136640632055865767), a [static demo mirror](https://slowdays.cv/knitwit/), the screenshots in `demo/` and all source stay online; redeploying with the commands above takes about five minutes. Build + demo spent about $0.01, with a 90-cent `spend_limit` as a guard.
- **One shared sweater.** The public demo is one Sprite with one `data.json`: every visitor writes to the same list (merged by name, capped at 40 people). Don't type real sensitive details — the sample people (Mom, Jamie, Dad) are made up, and text you send goes to a free OpenRouter model that may be used for training.
- **Push-to-talk, not a live call.** The Deepgram connector is HTTP-only (prerecorded `listen` + HTTP `speak`; no WebSocket realtime / Voice Agent), so you record a clip, wait ~1–2 s, and get one reply.
- **Free LLM, best-effort.** Free OpenRouter models are rate-limited and can take 6–15 s (they spend reasoning tokens; `max_tokens` is set to 1400). The deterministic fallback keeps things working when they fail, so some replies are more templated than others.
- **Demo-grade guards, not production auth.** No login, in-memory rate table (resets when the Sprite restarts), 25 POSTs / 10 min per IP, ~8 MB audio cap, JSON-file state. It's a hackathon elf, not a SaaS.
- **English-first.** The UI, prompts, fallback regexes and the `aura-2-thalia-en` voice are English; nova-3 can transcribe other languages, but the regex fallback only parses English, so non-English turns depend on the LLM being up.

## Files

```
app/server.py              zero-dependency HTTP server + agent logic (stdlib only, 649 lines)
app/index.html             the ugly sweater UI (inline CSS/JS, no build step, 468 lines)
tools/sprite_api.py        tiny Sprites 2 API helper (exec / put / get / json)
demo/knitwit-demo.mp4      32 s demo, 1280×800 (voice in → sweater patch → Knit Check → gift ideas)
demo/record_demo.py        Playwright recorder (fake microphone fed by demo/voice-dad-48k.wav)
demo/shot-*.png            four 1440×900 screenshots from the recording
demo/voice-dad-48k.wav     the 48 kHz voice note the recorder plays into the fake mic
demo/voice-dad-sample.wav  same voice note as a 24 kHz sample
```

Built with 🧶, too much red and green, and zero API keys inside the Sprite.
