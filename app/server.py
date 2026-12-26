#!/usr/bin/env python3
"""Knitwit — the gloriously tacky personal elf that lives on a Fly.io Sprite.

A zero-dependency (Python stdlib only) HTTP server that:
  * serves the ugly-sweater web UI,
  * hears you through the Deepgram Sprites connector (POST /v1/listen, nova-3),
  * talks back through the Deepgram connector (POST /v1/speak, Aura-2),
  * thinks with an LLM through the OpenRouter Sprites connector (free model),
  * remembers your people on its durable Sprite disk (data.json).

No API keys live in this file or on the Sprite: the Sprites gateway identifies
this Sprite (knitwit) and injects the stored credentials on the way out.
"""
import base64
import html as html_lib
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("KNITWIT_DATA_DIR", os.path.join(os.path.expanduser("~"), "knitwit"))
DATA_FILE = os.path.join(DATA_DIR, "data.json")
PORT = int(os.environ.get("KNITWIT_PORT", "8080"))

# Sprites connector gateway URLs (Sprites 2: http://sprite.internal/v1/gateway/<provider>/<connection_id>)
DG = os.environ.get("KNITWIT_DG_GATEWAY", "http://sprite.internal/v1/gateway/deepgram/dObEqufisNvPerIzQx1gJg")
OR = os.environ.get("KNITWIT_OR_GATEWAY", "http://sprite.internal/v1/gateway/openrouter/avvzrDw4pjP1s0REowWlMA")

STT_MODEL = os.environ.get("KNITWIT_STT_MODEL", "nova-3")
TTS_MODEL = os.environ.get("KNITWIT_TTS_MODEL", "aura-2-thalia-en")
LLM_MODELS = [m.strip() for m in os.environ.get(
    "KNITWIT_LLM_MODELS", "nvidia/nemotron-3.5-super-vl:free,openrouter/free").split(",") if m.strip()]

MAX_PEOPLE = 40
MAX_AUDIO_BYTES = 8 * 1024 * 1024
RATE_WINDOW_S = 600
RATE_MAX = 25

LOCK = threading.Lock()
RATE = {}
RUNTIME = {"last_llm": None, "llm_ok": 0, "llm_fail": 0, "stt_ok": 0, "stt_fail": 0, "tts_ok": 0, "tts_fail": 0}


# ----------------------------------------------------------------------------- state
def _default_state():
    return {"people": [], "yarns": 0, "created_at": datetime.now(timezone.utc).isoformat()}


def load_state():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
        if not isinstance(st, dict):
            raise ValueError("state is not an object")
        st.setdefault("people", [])
        st.setdefault("yarns", 0)
        return st
    except FileNotFoundError:
        return _default_state()
    except Exception:
        traceback.print_exc()
        return _default_state()


def save_state(st):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA_FILE)


# ----------------------------------------------------------------------------- helpers
def http_post(url, data, content_type="application/json", timeout=45):
    req = urllib.request.Request(url, data=data, headers={"Content-Type": content_type}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read()


EMOJI_MAP = [
    ("garden", "🌱"), ("plant", "🌱"), ("flower", "🌷"), ("cook", "🍳"), ("bake", "🧁"), ("coffee", "☕"),
    ("tea", "🍵"), ("wine", "🍷"), ("music", "🎵"), ("guitar", "🎸"), ("book", "📚"), ("read", "📚"),
    ("cod", "💻"), ("tech", "💻"), ("computer", "💻"), ("game", "🎮"), ("dog", "🐶"), ("cat", "🐱"),
    ("fish", "🐟"), ("sport", "⚽"), ("run", "🏃"), ("yoga", "🧘"), ("travel", "✈️"), ("hike", "🥾"),
    ("camp", "🏕️"), ("art", "🎨"), ("draw", "✏️"), ("paint", "🎨"), ("photo", "📷"), ("movie", "🎬"),
    ("film", "🎬"), ("fashion", "👗"), ("cloth", "👕"), ("sweater", "🧶"), ("knit", "🧶"), ("yarn", "🧶"),
    ("car", "🚗"), ("bike", "🚲"), ("ski", "⛷️"), ("sail", "⛵"), ("chocolate", "🍫"), ("candy", "🍬"),
    ("candle", "🕯️"), ("tool", "🔧"), ("diy", "🛠️"), ("baby", "🍼"), ("kid", "🧸"), ("toy", "🧸"),
    ("chess", "♟️"), ("lego", "🧱"), ("space", "🚀"), ("star", "⭐"), ("puzzle", "🧩"), ("golf", "⛳"),
    ("football", "🏈"), ("basketball", "🏀"), ("fishing", "🎣"), ("whisk", "🥃"), ("whiskey", "🥃"),
]
ROLE_EMOJI = [("mom", "👩"), ("mum", "👩"), ("mother", "👩"), ("dad", "👨"), ("father", "👨"),
              ("sister", "👧"), ("brother", "👦"), ("wife", "💍"), ("husband", "💍"), ("partner", "💞"),
              ("girlfriend", "💞"), ("boyfriend", "💞"), ("grandma", "👵"), ("nana", "👵"), ("grandpa", "👴"),
              ("aunt", "👩‍🦰"), ("uncle", "👨‍🦱"), ("friend", "🧑‍🤝‍🧑"), ("boss", "💼"), ("coworker", "💼"),
              ("son", "👦"), ("daughter", "👧"), ("kid", "🧒"), ("cousin", "🧑"), ("neighbor", "🏡")]


def pick_emoji(person):
    hay = " ".join([str(person.get("name", "")), str(person.get("relationship", ""))] +
                   list(person.get("interests") or [])).lower()
    for kw, em in EMOJI_MAP:
        if kw in hay:
            return em
    for kw, em in ROLE_EMOJI:
        if kw in hay:
            return em
    return "🎁"


GIFT_BANK = [
    (("garden", "plant", "flower"), ["A windowsill herb starter kit", "Flower-patterned gardening gloves", "A sturdy brass hand trowel"]),
    (("cook", "bake", "kitchen"), ["A cast-iron skillet with a silly engraving", "A cookie dough scoop + fancy sprinkles set", "Personalized wooden spoons"]),
    (("coffee",), ["A bag of single-origin beans + a bright mug", "A hand-crank coffee grinder", "A cozy mug warmer"]),
    (("tea",), ["A sampler tin of loose-leaf teas", "A honey dipper with a tiny gnome on it", "A stovetop kettle"]),
    (("book", "read"), ["A bookish tote bag + a bookmark set", "A reading light that clips on", "A gift card to a local bookshop"]),
    (("cod", "tech", "computer"), ["A mechanical keyboard switch tester", "A cable organizer with a rubber duck", "A USB-C desk hub"]),
    (("game", "gaming"), ["A retro mini arcade keychain", "An extra controller grip", "A steam gift card"]),
    (("dog",), ["A squeaky toy bundle", "A personalized dog tag", "A cozy dog bed"]),
    (("cat",), ["A catnip toy set", "A cat-shaped ceramic mug", "A window perch hammock"]),
    (("hike", "camp", "outdoor"), ["A headlamp with a red night mode", "An enamel camp mug", "A dry-bag for the backpack"]),
    (("music", "guitar"), ["A guitar pick punch + custom picks", "A vintage band patch set", "A vinyl record frame"]),
    (("photo", "camera"), ["A cute camera strap", "A lens cleaning kit", "A photo book of the year"]),
    (("art", "draw", "paint"), ["A fancy sketchbook + fineliners", "A watercolor travel palette", "A tiny wooden paint box"]),
    (("yoga", "run", "fitness"), ["A grippy yoga towel", "A massage ball set", "A reflective running band"]),
    (("wine", "whiskey"), ["A set of fun coasters", "An electric wine opener", "A whiskey stone gift set"]),
    (("car",), ["A clever car trash can", "A magnetic phone mount", "A car emergency kit"]),
    (("travel",), ["A packing cube set", "A neck pillow that looks like a donut", "A travel bottle kit"]),
    (("knit", "yarn", "sweater"), ["A gorgeous wool yarn skein", "A set of wooden knitting needles", "A hilariously ugly-sweater ornament"]),
]


def fallback_gifts(person):
    hay = " ".join((list(person.get("interests") or []) + [str(person.get("relationship", ""))])).lower()
    for kws, ideas in GIFT_BANK:
        if any(k in hay for k in kws):
            return ideas
    return ["A cozy holiday mug with hot cocoa mix", "A soft blanket that looks like a giant sweater", "A gift card to their favorite little shop"]


# ----------------------------------------------------------------------------- connectors
def dg_listen(audio, ctype):
    """Speech -> text via the Deepgram connector (key never enters the Sprite)."""
    mime = (ctype or "audio/webm").split(";")[0].strip() or "audio/webm"
    url = f"{DG}/v1/listen?model={STT_MODEL}&smart_format=true&punctuate=true&language=en"
    try:
        st, _, out = http_post(url, audio, content_type=mime, timeout=45)
        j = json.loads(out)
        tr = (j.get("results", {}).get("channels") or [{}])[0].get("alternatives", [{}])[0].get("transcript", "")
        RUNTIME["stt_ok"] += 1
        return tr.strip(), j
    except Exception as e:
        RUNTIME["stt_fail"] += 1
        sys.stderr.write(f"[knitwit] Deepgram listen failed: {e!r}\n")
        return "", {"error": str(e)[:300]}


def dg_speak(text):
    """Text -> WAV audio via the Deepgram connector (Aura-2 voice)."""
    text = (text or "").strip()
    if not text:
        return b""
    url = f"{DG}/v1/speak?model={TTS_MODEL}&encoding=linear16&container=wav"
    try:
        st, _, wav = http_post(url, json.dumps({"text": text[:1400]}).encode(), timeout=45)
        RUNTIME["tts_ok"] += 1
        return wav
    except Exception as e:
        RUNTIME["tts_fail"] += 1
        sys.stderr.write(f"[knitwit] Deepgram speak failed: {e!r}\n")
        return b""


def parse_json_block(s):
    s = (s or "").strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.S).strip()
    a, b = s.find("{"), s.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        return json.loads(s[a:b + 1])
    except Exception:
        return None


SYSTEM_PROMPT = """You are Knitwit: a gloriously tacky, warm-hearted Christmas-sweater elf who is also a genuinely useful personal shopping/reminder agent.
The user talks (or types) to you. You keep a little knitted notebook of the people in the user's life.
Reply with ONLY one JSON object, no markdown, no extra words:
{
 "intent": "learn" | "gift" | "summary" | "other",
 "person": null | {"name": "...", "relationship": "...", "interests": ["..."], "avoid": ["..."], "budget": null|number, "occasion": "...", "date": "short text or null"},
 "reply": "1-2 spoken sentences in Knitwit's cheerful, slightly corny holiday voice. Keep it under 45 words. Never mention JSON.",
 "gift_ideas": ["..."] 
}
Rules:
- intent "learn" when the user tells you about a person (name, likes, dislikes, budget, date, occasion).
- intent "gift" when the user asks what to get for someone: give exactly 3 concrete gift ideas that respect their interests, things to avoid, and budget. Reference the budget if set.
- intent "summary" when the user asks who they are shopping for / who is in the notebook.
- If it is small talk, "other" and a friendly reply.
- gift_ideas must be [] unless intent is "gift".
- date: keep it short like "Dec 30" or "2026-12-30" when a date is stated."""


def or_chat(user_text, people):
    """Ask the LLM through the OpenRouter connector. Returns parsed JSON or None."""
    roster = [{"name": p.get("name"), "relationship": p.get("relationship"), "interests": p.get("interests"),
               "avoid": p.get("avoid"), "budget": p.get("budget"), "occasion": p.get("occasion"),
               "date": p.get("date"), "notes": p.get("notes")} for p in people]
    context = "People already in Knitwit's notebook: " + json.dumps(roster, ensure_ascii=False)
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "system", "content": context},
                {"role": "user", "content": user_text}]
    for model in LLM_MODELS:
        t0 = time.time()
        try:
            body = {"model": model, "max_tokens": 1400, "temperature": 0.5, "messages": messages}
            st, _, out = http_post(f"{OR}/v1/chat/completions", json.dumps(body).encode(), timeout=60)
            j = json.loads(out)
            content = (j.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            parsed = parse_json_block(content)
            RUNTIME["last_llm"] = {"model": model, "secs": round(time.time() - t0, 2), "ok": bool(parsed)}
            if parsed:
                RUNTIME["llm_ok"] += 1
                return parsed
            RUNTIME["llm_fail"] += 1
        except Exception as e:
            RUNTIME["llm_fail"] += 1
            RUNTIME["last_llm"] = {"model": model, "secs": round(time.time() - t0, 2), "ok": False, "err": str(e)[:200]}
            sys.stderr.write(f"[knitwit] LLM {model} failed: {e!r}\n")
    return None


# ----------------------------------------------------------------------------- deterministic fallback brain
ROLE_WORDS = ["mom", "mum", "mother", "dad", "father", "sister", "brother", "wife", "husband", "partner",
              "girlfriend", "boyfriend", "grandma", "grandpa", "nana", "aunt", "uncle", "cousin", "friend",
              "best friend", "boss", "coworker", "son", "daughter", "kid", "neighbor"]


def find_person_by_text(text, people):
    t = text.lower()
    for p in people:
        n = str(p.get("name", "")).strip().lower()
        if not n:
            continue
        if re.search(r"\b" + re.escape(n) + r"\b", t):
            return p
    for p in people:
        rel = str(p.get("relationship", "")).lower()
        if rel and rel in t:
            return p
    return None


def fallback_extract(text):
    t = text.strip()
    low = t.lower()
    person = {"name": None, "relationship": None, "interests": [], "avoid": [], "budget": None, "occasion": None, "date": None}
    m = re.search(r"\b[Mm]y\s+(best friend|friend|mom|mum|mother|dad|father|sister|brother|wife|husband|partner|cousin|aunt|uncle|grandma|grandpa|nana|boss|coworker|son|daughter)\s+([A-Z][a-zA-Z]{1,20})\b", t)
    if m:
        person["relationship"] = m.group(1).lower()
        person["name"] = m.group(2)
    else:
        for role in ROLE_WORDS:
            if re.search(r"\b" + re.escape(role) + r"\b", low):
                person["relationship"] = role
                person["name"] = role.title()
                break
    m = re.search(r"\b(?:for|about)\s+(?:my\s+)?([A-Z][a-zA-Z]{1,20})\b", t)
    if m and m.group(1).lower() not in ("christmas", "the", "a", "an", "december", "january", "budget"):
        if not person["name"] or person["name"].lower() in ROLE_WORDS or person["name"] == "?":
            person["name"] = m.group(1)
    if not person["name"]:
        m = re.search(r"\bmy\s+([a-z]+(?:\s+[a-z]+)?)\b", low)
        if m:
            person["name"] = m.group(1).title()
    for mm in re.finditer(r"\b(?:loves?|likes?|into|fan of|enjoys?)\s+([^.;!,]+)", low):
        for part in re.split(r"\band\b|,", mm.group(1)):
            part = part.strip(" .")
            if 2 < len(part) < 60 and "budget" not in part and "hates" not in part:
                person["interests"].append(part)
    for mm in re.finditer(r"\b(?:hates?|dislikes?|allergic to|avoid|can'?t stand)\s+([^.;!,]+)", low):
        for part in re.split(r"\band\b|,", mm.group(1)):
            part = part.strip(" .")
            if 2 < len(part) < 60 and "loves" not in part and "budget" not in part:
                person["avoid"].append(part)
    mb = re.search(r"(?:budget|about|around|under|spend|up to)\s*\$?\s*(\d{1,4})|\$\s*(\d{1,4})", low)
    if mb:
        person["budget"] = int(mb.group(1) or mb.group(2))
    for occ in ("birthday", "christmas", "anniversary", "wedding", "graduation", "valentine"):
        if occ in low:
            person["occasion"] = occ
            break
    md = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b", low)
    if md:
        person["date"] = md.group(1).title() + " " + md.group(2)
    else:
        md = re.search(r"\b(\d{1,2})/(\d{1,2})\b", low)
        if md:
            person["date"] = md.group(0)
    person["interests"] = list(dict.fromkeys([i for i in person["interests"] if i]))
    person["avoid"] = list(dict.fromkeys([i for i in person["avoid"] if i]))
    return person


TACKY_HELLOS = [
    "Ho ho holy yarn, {name} is knitted right into my sweater!",
    "Jingle bells, {name} is officially on the nice list!",
    "Oh, snug as a bug in a Christmas sweater — {name} is saved!",
    "Tinsel me timbers, I will not forget {name}!",
]
TACKY_BYES = ["Yarn it up, dearie!", "My bells are jingling!", "Consider it knitted in wool and love!", "Sweater-ific!"]


def make_tacky_reply(learned, gifts=None):
    import random
    name = learned.get("name") or "your mystery person"
    bits = [random.choice(TACKY_HELLOS).format(name=name)]
    if learned.get("interests"):
        bits.append(f"Loves {', '.join(learned['interests'][:3])}.")
    if learned.get("avoid"):
        bits.append(f"Steer clear of {', '.join(learned['avoid'][:2])}.")
    if learned.get("budget"):
        bits.append(f"Budget: ${learned['budget']}.")
    if learned.get("date") or learned.get("occasion"):
        bits.append("Noted: " + " ".join(x for x in [str(learned.get("occasion") or ""), str(learned.get("date") or "")] if x).strip() + ".")
    if gifts:
        bits.append("Try: " + "; ".join(gifts[:3]) + ".")
    bits.append(random.choice(TACKY_BYES))
    return " ".join(bits)


def merge_person(people, learned):
    name = (learned.get("name") or learned.get("relationship") or "Mystery Person").strip()[:40]
    if name:
        name = name[0].upper() + name[1:]
    learned["name"] = name
    for p in people:
        if p.get("name", "").lower() == name.lower():
            existing = p
            break
    else:
        existing = None
    if existing is None:
        if len(people) >= MAX_PEOPLE:
            return None, False
        existing = {"id": f"p{int(time.time() * 1000)}", "name": name, "relationship": None, "interests": [],
                    "avoid": [], "budget": None, "occasion": None, "date": None, "notes": "",
                    "created_at": datetime.now(timezone.utc).isoformat(), "updated_at": None}
        people.append(existing)
        created = True
    else:
        created = False
    if learned.get("relationship") and not existing.get("relationship"):
        existing["relationship"] = learned["relationship"]
    for key in ("interests", "avoid"):
        vals = learned.get(key) or []
        cur = existing.get(key) or []
        for v in vals:
            if v and v.lower() not in [c.lower() for c in cur]:
                cur.append(v)
        existing[key] = cur
    if learned.get("budget") and not existing.get("budget"):
        existing["budget"] = learned["budget"]
    if learned.get("occasion"):
        existing["occasion"] = learned["occasion"]
    if learned.get("date"):
        existing["date"] = learned["date"]
    existing["emoji"] = pick_emoji(existing)
    existing["updated_at"] = datetime.now(timezone.utc).isoformat()
    return existing, created


MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
          "oct": 10, "nov": 11, "dec": 12}


def parse_short_date(s):
    """Parse 'Dec 30', 'December 30', '12/30' or '2026-12-30' -> (month, day) or None."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        return int(m.group(2)), int(m.group(3))
    m = re.match(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?$", s)
    if m and m.group(1)[:3].lower() in MONTHS:
        return MONTHS[m.group(1)[:3].lower()], int(m.group(2))
    m = re.match(r"^(\d{1,2})/(\d{1,2})$", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None


def knit_check(people, now=None):
    """The useful bit: who is coming up next, and how long until their day."""
    now = now or datetime.now(timezone.utc)
    best = None
    for p in people:
        md = parse_short_date(p.get("date"))
        if not md:
            continue
        mo, dy = md
        try:
            dt = datetime(now.year, mo, dy, tzinfo=timezone.utc)
        except ValueError:
            continue
        if dt.date() < now.date():
            try:
                dt = datetime(now.year + 1, mo, dy, tzinfo=timezone.utc)
            except ValueError:
                continue
        days = (dt.date() - now.date()).days
        if best is None or days < best[0]:
            best = (days, p)
    if best is None:
        return {"html": "\U0001F56F <b>Knit Check:</b> add someone's birthday and I'll keep an eye on the calendar for you!"}
    days, p = best
    when = "today \U0001F389" if days == 0 else ("tomorrow" if days == 1 else f"in {days} days")
    name = html_lib.escape(str(p.get("name", "?")))
    occ = html_lib.escape(str(p.get("occasion") or "gift day"))
    date = html_lib.escape(str(p.get("date") or ""))
    budget = f" \u00b7 budget ${int(p['budget'])}" if p.get("budget") else ""
    return {"days": days, "person": p.get("name"),
            "html": f"\U0001F56F <b>Knit Check:</b> next up is <b>{name}</b> \u2014 {occ} {date} ({when}){budget}"}


def summarize_people(people):
    if not people:
        return "My sweater is still naked, dearie! Tell me about someone you're shopping for — like 'Mom loves gardening, birthday Dec 30, budget forty dollars'."
    parts = []
    for p in sorted(people, key=lambda x: (x.get("date") or "zzz")):
        bit = p.get("name", "?")
        if p.get("occasion") or p.get("date"):
            bit += " (" + " ".join(x for x in [p.get("occasion") or "", p.get("date") or ""] if x).strip() + ")"
        if p.get("budget"):
            bit += f", ${p['budget']}"
        parts.append(bit)
    return f"You have {len(people)} lovely people knitted into my sweater: " + "; ".join(parts) + ". Who shall we shop for first?"


# ----------------------------------------------------------------------------- core
def process_text(text, source="text"):
    """One turn: understand, remember, respond. Returns payload dict."""
    text = (text or "").strip()[:1000]
    st = load_state()
    people = st["people"]
    st["yarns"] = int(st.get("yarns", 0)) + 1
    low = text.lower()

    intent = None
    # Cheap intent hints; the LLM may refine.
    if re.search(r"who .*(forget|missing|list|remember|in (my|the) (sweater|notebook))|remind me who|who'?s (in|on)", low):
        intent = "summary"
    elif re.search(r"\b(gift|gifts|present|idea|ideas)\b|what (should|do) i (get|buy)|what to (get|buy)|shop(ping)? for", low):
        intent = "gift"

    llm = or_chat(text, people) if text else None
    if llm and llm.get("intent") in ("learn", "gift", "summary", "other"):
        intent = llm["intent"]
    if intent is None:
        intent = "learn"

    person_out = None
    created = False
    gifts = []

    if intent == "summary":
        reply = summarize_people(people)
    elif intent == "gift":
        target = find_person_by_text(text, people)
        if target is None and not llm:
            fa = fallback_extract(text)
            cand = (fa.get("name") or "").lower()
            if cand:
                target = next((p for p in people if str(p.get("name", "")).lower() == cand), None)
        if target is None and llm and llm.get("person"):
            learned = {"name": llm["person"].get("name"), "interests": llm["person"].get("interests") or [],
                       "avoid": llm["person"].get("avoid") or [], "budget": llm["person"].get("budget")}
            target = {"name": learned["name"] or "Mystery Person", **learned}
            target.setdefault("emoji", pick_emoji(target))
        if target is None:
            reply = "Who's the lucky person, dearie? Tell me their name or who they are — like 'gift for Mom'."
        else:
            if llm and llm.get("gift_ideas"):
                gifts = [str(g) for g in llm["gift_ideas"]][:3]
                reply = llm.get("reply") or make_tacky_reply(target, gifts)
            else:
                gifts = fallback_gifts(target)
                reply = make_tacky_reply(target, gifts)
            person_out = target
    else:  # learn / other
        learned = (llm or {}).get("person") if llm else None
        if not learned:
            learned = fallback_extract(text)
        else:
            learned = {"name": learned.get("name"), "relationship": learned.get("relationship"),
                       "interests": learned.get("interests") or [], "avoid": learned.get("avoid") or [],
                       "budget": learned.get("budget"), "occasion": learned.get("occasion"), "date": learned.get("date")}
        if learned.get("name") or learned.get("interests") or learned.get("relationship"):
            existing, created = merge_person(people, learned)
            person_out = existing
            if existing is None:
                reply = "My sweater is full to the brim, dearie! Forty people is plenty."
            else:
                reply = (llm or {}).get("reply") or make_tacky_reply(existing)
                if llm and llm.get("gift_ideas") and intent == "learn":
                    gifts = [str(g) for g in llm["gift_ideas"]][:3]
        else:
            reply = (llm or {}).get("reply") or "Tell me a name, a like, or a budget, dearie, and I'll knit them right in!"

    save_state(st)
    wav = dg_speak(reply)
    return {
        "ok": True, "heard": text, "source": source, "intent": intent, "reply": reply,
        "person": person_out, "created": created, "gift_ideas": gifts,
        "people": people, "yarns": st["yarns"], "llm": bool(llm),
        "knit_check": knit_check(people),
        "audio": ("data:audio/wav;base64," + base64.b64encode(wav).decode()) if wav else None,
    }


# ----------------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "Knitwit/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[knitwit] " + (fmt % args) + "\n")

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _rate_ok(self):
        ip = self.client_address[0]
        now = time.time()
        q = [t for t in RATE.get(ip, []) if now - t < RATE_WINDOW_S]
        if len(q) >= RATE_MAX:
            RATE[ip] = q
            return False
        q.append(now)
        RATE[ip] = q
        return True

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            try:
                with open(os.path.join(APP_DIR, "index.html"), "rb") as f:
                    self._send(200, f.read(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(404, {"error": "index.html missing"})
        elif path == "/api/state":
            st = load_state()
            self._send(200, {"ok": True, "people": st["people"], "yarns": st.get("yarns", 0),
                             "knit_check": knit_check(st["people"])})
        elif path == "/api/health":
            st = load_state()
            self._send(200, {"ok": True, "sprite": "knitwit", "people": len(st["people"]), "yarns": st.get("yarns", 0),
                             "runtime": RUNTIME, "models": {"stt": STT_MODEL, "tts": TTS_MODEL, "llm": LLM_MODELS},
                             "time": datetime.now(timezone.utc).isoformat()})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if not self._rate_ok():
            self._send(429, {"ok": False, "error": "Whoa there, snowflake! Too many yarns in one go — try again in a few minutes."})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_AUDIO_BYTES + 65536:
                self._send(413, {"ok": False, "error": "That voice note is too big for my little stocking."})
                return
            body = self.rfile.read(length) if length else b""
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()

            if path == "/api/voice":
                if not body:
                    self._send(400, {"ok": False, "error": "empty audio"})
                    return
                heard, raw = dg_listen(body, self.headers.get("Content-Type") or "audio/webm")
                if not heard:
                    self._send(200, {"ok": False, "error": "Deepgram could not hear that one, dearie. Try again or type it!",
                                     "debug": raw if RUNTIME.get("debug") else None})
                    return
                self._send(200, process_text(heard, source="voice"))
                return

            if path == "/api/tell":
                try:
                    data = json.loads(body or b"{}")
                except Exception:
                    data = {}
                text = str(data.get("text") or "").strip()
                if not text:
                    self._send(400, {"ok": False, "error": "Say or type something, dearie!"})
                    return
                self._send(200, process_text(text, source="text"))
                return

            if path == "/api/speak":
                try:
                    data = json.loads(body or b"{}")
                except Exception:
                    data = {}
                wav = dg_speak(str(data.get("text") or ""))
                if not wav:
                    self._send(502, {"ok": False, "error": "voice unavailable"})
                    return
                self._send(200, wav, "audio/wav")
                return

            self._send(404, {"ok": False, "error": "not found"})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"ok": False, "error": f"Knitwit dropped a stitch: {str(e)[:160]}"})


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    sys.stderr.write(f"[knitwit] listening on :{PORT}, data={DATA_FILE}\n")
    srv.serve_forever()


if __name__ == "__main__":
    main()
