"""
Talks to the AI model (LLM) for readings and chat, whichever provider is set
in /etc/serenity.env (see llm_settings.py). Three request formats:

    anthropic   Messages API          api.anthropic.com
    gemini      generateContent API   generativelanguage.googleapis.com
    openai      Chat Completions API  api.openai.com, or any compatible
                                      service at LLM_BASE_URL

The rest of the app only calls complete() (readings), stream() (chat) and
ping() (check_models.py), and never needs to know which provider answers.

Kept the same for every provider, so readings and chat behave alike:
- The system prompt, the computed facts and the chat history are sent
  word for word; nothing is rephrased per provider.
- Today's date is stated in every reading and chat request. The facts list
  windows across a whole life but not "now", and models have no reliable
  sense of the date: without it one model called a window that had already
  passed "right ahead of you".
- max_tokens always means the length of the VISIBLE answer. Gemini and
  OpenAI reasoning models count their hidden thinking against the same
  limit, which would cut answers short or leave them empty, so for them
  room for the thinking is added on top, and the visible chat answer is
  capped here instead (readings are already bounded by their prompt).
- Stop reason "max_tokens" means the visible answer reached that limit
  (chat uses it to tell the person the answer was shortened).
- Markdown symbols (** bold, # headings, * bullets) are removed, and
  typographic punctuation (em dashes, curly quotes) becomes plain ASCII. The
  site and the PDF show plain text and the prompts ask for exactly that, but
  some models add them anyway (asterisks would show literally).
- Every failure raises, so readings fall back to the built-in template and
  chat shows its "please try again" message, exactly as before.
"""

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import llm_settings as cfg

_IST = timezone(timedelta(hours=5, minutes=30))


def today_line() -> str:
    """The sentence that tells the model today's date (India time)."""
    d = datetime.now(_IST)
    return (f"Today's date is {d.day} {d:%B %Y}: periods that ended before it are in "
            "the past, and 'now' and 'ahead' are measured from it.")

# Extra output room for hidden thinking (Gemini: 4096 + 28672 = 32768, the
# non-streaming output ceiling of Gemini 4; Google recommends at least that).
GEMINI_THINKING_ROOM = 28672
GEMINI_OUTPUT_CEILING = 32768
OPENAI_THINKING_ROOM = 16384      # official api.openai.com only
CHARS_PER_TOKEN = 4               # rough English average, for the chat cap

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
OPENAI_URL = "https://api.openai.com/v1"

# Typographic punctuation -> the plain ASCII the prompts ask for (and that the
# previous model always wrote). One character at a time, so safe mid-stream.
_ASCII = str.maketrans({"—": "--", "–": "-", "‒": "-", "−": "-",
                        "‘": "'", "’": "'", "‚": "'", "′": "'",
                        "“": '"', "”": '"', "„": '"', "″": '"',
                        "…": "...", " ": " ", " ": " ", " ": " ",
                        "•": "-"})

_BLOCKED = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII",
            "IMAGE_SAFETY", "LANGUAGE", "OTHER", "MALFORMED_FUNCTION_CALL"}


class LLMError(RuntimeError):
    pass


# ============================================================================
# public API
# ============================================================================

def complete(system: str, user: str, model: str, max_tokens: int,
             key: str = None, timeout: int = 240) -> str:
    """One full answer (a reading). Raises LLMError on any failure."""
    key = key or cfg.api_key()
    if not key:
        raise LLMError("LLM_API_KEY is not configured")
    if not model:
        raise LLMError("no model configured: set LLM_MODEL in /etc/serenity.env")
    provider = cfg.provider_for(model)
    user = today_line() + "\n\n" + user
    text, _stop = _ADAPTERS[provider]["complete"](
        key, model, system, [{"role": "user", "content": user}], max_tokens, timeout)
    text = clean_text(text)
    # The length is bounded in the prompt, so the reading finishes within
    # budget. If a response ever did run long, keep what was written rather
    # than discarding it -- a near-complete reading beats the basic fallback.
    if not text:
        raise LLMError("empty response from model")
    return text


def stream(system: str, context: str, history: list, model: str,
           max_tokens: int, key: str = None, timeout: int = 120):
    """Chat. Yields pieces of text as they arrive, then finally the tuple
    ("__stop__", stop_reason). `context` is the per-conversation grounding
    block, sent after the system prompt (and cached where supported)."""
    key = key or cfg.api_key()
    if not key:
        raise LLMError("LLM_API_KEY is not configured")
    if not model:
        raise LLMError("no model configured: set LLM_MODEL in /etc/serenity.env")
    provider = cfg.provider_for(model)
    adapter = _ADAPTERS[provider]
    context = context + "\n\n" + today_line()   # at the end: the cacheable prefix stays the same
    cap = (max_tokens * CHARS_PER_TOKEN
           if adapter["thinking_room"](max_tokens) else None)
    cleaner = MarkdownStripper()
    sent, stop = 0, None
    source = adapter["stream"](key, model, system, context, history, max_tokens, timeout)
    try:
        for item in source:
            if isinstance(item, tuple):
                stop = item[1]
                break
            piece = cleaner.feed(item).translate(_ASCII)
            if cap is not None and sent + len(piece) >= cap:
                piece = _cut_at_word(piece, cap - sent)
                if piece:
                    yield piece
                stop = "max_tokens"
                cleaner = None
                break
            if piece:
                sent += len(piece)
                yield piece
    finally:
        source.close()          # stops the download (and the billing) early
    if cleaner is not None:
        tail = cleaner.flush().translate(_ASCII)
        if tail:
            yield tail
    yield ("__stop__", stop)


def ping(model: str, key: str = None) -> str:
    """The smallest possible request; returns the reply. For check_models.py."""
    key = key or cfg.api_key()
    if not key:
        raise LLMError("LLM_API_KEY is not configured")
    if not model:
        raise LLMError("no model configured: set LLM_MODEL in /etc/serenity.env")
    provider = cfg.provider_for(model)
    text, _stop = _ADAPTERS[provider]["complete"](
        key, model, None, [{"role": "user", "content": "Reply with the single word OK."}],
        20, 60)
    return text.strip()


def thinking_label(model: str) -> str:
    """What thinking setting is sent for this model, for the check scripts."""
    provider = cfg.provider_for(model)
    if provider == "anthropic":
        return "off (" + cfg.thinking_off(model)["type"] + ")"
    level = cfg.thinking_level()
    if provider == "gemini":
        return "not sent" if level == "none" else (level or "low")
    return level if level and level != "none" else "not sent"


# ============================================================================
# plain-text clean-up
# ============================================================================

class MarkdownStripper:
    """Removes markdown symbols from text that may arrive in small pieces,
    without waiting for whole lines (so chat still streams smoothly):
      - "**" (bold) anywhere is dropped;
      - "#" heading marks at the start of a line are dropped;
      - "* " or "+ " bullets at the start of a line become "- ".
    Feeding a text in any number of pieces gives the same result as feeding
    it whole."""

    def __init__(self):
        self._hold = ""      # text that cannot be judged until more arrives
        self._sol = True     # at the start of a line

    def feed(self, chunk: str) -> str:
        s = self._hold + chunk
        self._hold = ""
        out = []
        i, n = 0, len(s)
        while i < n:
            if self._sol:
                j = i
                while j < n and s[j] in " \t":
                    j += 1
                if j == n:                       # only spaces so far
                    self._hold = s[i:]
                    break
                if s[j] == "#":
                    k = j
                    while k < n and s[k] == "#":
                        k += 1
                    if k == n:                   # "##" may still continue
                        self._hold = s[i:]
                        break
                    if s[k] in " \t":            # a heading mark: drop it
                        while k < n and s[k] in " \t":
                            k += 1
                        i = k
                elif s[j] in "*+":
                    if j + 1 == n:               # bullet or bold? not yet known
                        self._hold = s[i:]
                        break
                    if s[j + 1] in " \t":        # a bullet: use a plain dash
                        out.append(s[i:j] + "-")
                        i = j + 1
                self._sol = False
                continue
            ch = s[i]
            if ch == "\n":
                out.append(ch)
                self._sol = True
                i += 1
                continue
            if ch == "*":
                if i + 1 == n:                   # maybe the first half of "**"
                    self._hold = "*"
                    break
                if s[i + 1] == "*":
                    i += 2
                    continue
            out.append(ch)
            i += 1
        return "".join(out)

    def flush(self) -> str:
        rest, self._hold = self._hold, ""
        return "" if rest.strip(" \t#") == "" and "#" in rest else rest


def clean_text(text: str) -> str:
    """Plain text for a complete answer: the streaming rules above, plus
    single-asterisk emphasis (*word*), divider lines (--- or ***), and runs of
    blank lines, which need the whole text to judge safely."""
    t = (text or "").translate(_ASCII)
    t = re.sub(r"(?m)^[ \t]*([-*_])([ \t]*\1){2,}[ \t]*$", "", t)
    m = MarkdownStripper()
    t = m.feed(t) + m.flush()
    t = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"\1", t)
    t = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", t)
    return t.strip()


def _cut_at_word(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    t = text[:limit]
    sp = t.rfind(" ")
    return t[:sp] if sp > limit // 2 else t


# ============================================================================
# HTTP helpers
# ============================================================================

def _open(url: str, headers: dict, body: dict, timeout: int):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers=headers, method="POST")
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise LLMError(f"HTTP {e.code}: {_error_message(e) or e.reason}") from None


def _error_message(e) -> str:
    try:
        data = json.loads(e.read().decode("utf-8", "replace"))
    except Exception:
        return ""
    if isinstance(data, list) and data:
        data = data[0]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err.get("status") or "")
    return str(err or "")


def _post_json(url: str, headers: dict, body: dict, timeout: int) -> dict:
    with _open(url, headers, body, timeout) as r:
        return json.loads(r.read().decode())


def _sse_payloads(resp):
    """The data of each server-sent event, as text. Ends at [DONE]."""
    data = []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\n").rstrip("\r")
        if line.startswith("data:"):
            data.append(line[5:].strip())
            continue
        if line == "" and data:
            payload = "\n".join(data)
            data = []
            if payload == "[DONE]":
                return
            yield payload
    if data and "\n".join(data) != "[DONE]":
        yield "\n".join(data)


def _events(resp):
    for payload in _sse_payloads(resp):
        try:
            yield json.loads(payload)
        except Exception:
            continue


# ============================================================================
# anthropic -- Messages API
# ============================================================================

def _anthropic_headers(key: str) -> dict:
    return {"content-type": "application/json", "x-api-key": key,
            "anthropic-version": "2023-06-01"}


def _anthropic_complete(key, model, system, messages, max_tokens, timeout):
    body = {"model": model, "max_tokens": max_tokens,
            "thinking": cfg.thinking_off(model)}
    if system:
        body["system"] = system
    body["messages"] = messages
    data = _post_json(ANTHROPIC_URL, _anthropic_headers(key), body, timeout)
    parts = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"]
    return "\n".join(p for p in parts if p).strip(), data.get("stop_reason")


def _anthropic_stream(key, model, system, context, history, max_tokens, timeout):
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "stream": True,
        "thinking": cfg.thinking_off(model),
        "system": [
            {"type": "text", "text": system},
            {"type": "text", "text": context, "cache_control": {"type": "ephemeral"}},
        ],
        "messages": history,
    }
    stop_reason = None
    with _open(ANTHROPIC_URL, _anthropic_headers(key), body, timeout) as resp:
        for ev in _events(resp):
            et = ev.get("type")
            if et == "content_block_delta":
                d = ev.get("delta", {})
                if d.get("type") == "text_delta" and d.get("text"):
                    yield d["text"]
            elif et == "message_delta":
                stop_reason = (ev.get("delta") or {}).get("stop_reason") or stop_reason
            elif et == "error":
                raise LLMError((ev.get("error") or {}).get("message", "model error"))
    yield ("__stop__", stop_reason)


# ============================================================================
# gemini -- generateContent API
# ============================================================================

def _gemini_room(max_tokens: int) -> int:
    return max(0, min(max_tokens + GEMINI_THINKING_ROOM,
                      max(max_tokens, GEMINI_OUTPUT_CEILING)) - max_tokens)


def _gemini_body(system_parts, messages, max_tokens) -> dict:
    gen = {"maxOutputTokens": max_tokens + _gemini_room(max_tokens)}
    level = cfg.thinking_level() or "low"
    if level != "none":
        gen["thinkingConfig"] = {"thinkingLevel": level}
    body = {}
    if system_parts:
        body["system_instruction"] = {"parts": [{"text": t} for t in system_parts]}
    body["contents"] = [{"role": "model" if m["role"] == "assistant" else "user",
                         "parts": [{"text": m["content"]}]} for m in messages]
    body["generationConfig"] = gen
    return body


def _gemini_url(model: str, stream: bool) -> str:
    name = model.split("/")[-1]
    return f"{GEMINI_URL}/{name}:" + ("streamGenerateContent?alt=sse" if stream
                                      else "generateContent")


def _gemini_headers(key: str) -> dict:
    return {"content-type": "application/json", "x-goog-api-key": key}


def _gemini_parse(data: dict):
    """(visible text, finish reason) of one response or stream chunk."""
    if isinstance(data, list):
        data = data[0] if data else {}
    if data.get("error"):
        raise LLMError(str((data["error"] or {}).get("message", "model error")))
    cands = data.get("candidates") or []
    if not cands:
        reason = (data.get("promptFeedback") or {}).get("blockReason")
        if reason:
            raise LLMError(f"request blocked by the provider: {reason}")
        return "", None
    c = cands[0]
    parts = (c.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    return text, c.get("finishReason")


def _gemini_stop(reason):
    if reason == "MAX_TOKENS":
        return "max_tokens"
    if reason == "STOP":
        return "end_turn"
    return reason.lower() if reason else None


def _gemini_complete(key, model, system, messages, max_tokens, timeout):
    body = _gemini_body([system] if system else [], messages, max_tokens)
    data = _post_json(_gemini_url(model, False), _gemini_headers(key), body, timeout)
    text, reason = _gemini_parse(data)
    if not text.strip() and reason in _BLOCKED:
        raise LLMError(f"no answer: the provider stopped it ({reason})")
    return text.strip(), _gemini_stop(reason)


def _gemini_stream(key, model, system, context, history, max_tokens, timeout):
    body = _gemini_body([system, context], history, max_tokens)
    reason, got_text = None, False
    with _open(_gemini_url(model, True), _gemini_headers(key), body, timeout) as resp:
        for ev in _events(resp):
            text, r = _gemini_parse(ev)
            if text:
                got_text = True
                yield text
            reason = r or reason
    if not got_text and reason in _BLOCKED:
        raise LLMError(f"no answer: the provider stopped it ({reason})")
    yield ("__stop__", _gemini_stop(reason))


# ============================================================================
# openai -- Chat Completions API (also any compatible service)
# ============================================================================

def _openai_official() -> bool:
    return not cfg.base_url() or "api.openai.com" in cfg.base_url()


def _openai_room(max_tokens: int) -> int:
    return OPENAI_THINKING_ROOM if _openai_official() else 0


def _openai_body(model, system_parts, messages, max_tokens, stream) -> dict:
    msgs = []
    if system_parts:
        msgs.append({"role": "system", "content": "\n\n".join(system_parts)})
    msgs += [{"role": m["role"], "content": m["content"]} for m in messages]
    body = {"model": model, "messages": msgs}
    if _openai_official():
        body["max_completion_tokens"] = max_tokens + _openai_room(max_tokens)
    else:
        body["max_tokens"] = max_tokens
    level = cfg.thinking_level()
    if level and level != "none":
        body["reasoning_effort"] = level
    if stream:
        body["stream"] = True
    return body


def _openai_url() -> str:
    return (cfg.base_url() or OPENAI_URL) + "/chat/completions"


def _openai_headers(key: str) -> dict:
    return {"content-type": "application/json", "authorization": f"Bearer {key}"}


def _openai_stop(reason):
    if reason == "length":
        return "max_tokens"
    if reason == "stop":
        return "end_turn"
    return reason


def _openai_complete(key, model, system, messages, max_tokens, timeout):
    body = _openai_body(model, [system] if system else [], messages, max_tokens, False)
    data = _post_json(_openai_url(), _openai_headers(key), body, timeout)
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    text = msg.get("content") or ""
    if not text.strip() and msg.get("refusal"):
        raise LLMError(f"the model refused: {msg['refusal']}")
    return text.strip(), _openai_stop(choice.get("finish_reason"))


def _openai_stream(key, model, system, context, history, max_tokens, timeout):
    body = _openai_body(model, [system, context], history, max_tokens, True)
    reason = None
    with _open(_openai_url(), _openai_headers(key), body, timeout) as resp:
        for ev in _events(resp):
            if ev.get("error"):
                raise LLMError(str((ev["error"] or {}).get("message", "model error")))
            for choice in ev.get("choices") or []:
                d = choice.get("delta") or {}
                if d.get("content"):
                    yield d["content"]
                reason = choice.get("finish_reason") or reason
    yield ("__stop__", _openai_stop(reason))


_ADAPTERS = {
    "anthropic": {"complete": _anthropic_complete, "stream": _anthropic_stream,
                  "thinking_room": lambda max_tokens: 0},
    "gemini": {"complete": _gemini_complete, "stream": _gemini_stream,
               "thinking_room": _gemini_room},
    "openai": {"complete": _openai_complete, "stream": _openai_stream,
               "thinking_room": _openai_room},
}
