"""
LLM client test suite -- provider settings, request formats, response parsing,
the chat length cap and the plain-text clean-up. No network: every request is
captured by a fake transport.
Run: python3 test_llm_client.py
"""
import io, json, os, random, sys, urllib.error, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

import llm_settings as cfg
import llm_client as lc

PASS, FAIL = 0, 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1; print(f"  [PASS] {name}")
    else:
        FAIL += 1; print(f"  [FAIL] {name}  {detail}")


def env(**kv):
    for k in list(os.environ):
        if k.startswith("LLM_") or k.endswith("_LLM_MODEL"):
            del os.environ[k]
    os.environ.update({k: str(v) for k, v in kv.items()})


# ---------------- fake transport ----------------
class FakeResp(io.BytesIO):
    closed_early = False
    def __enter__(self): return self
    def __exit__(self, *a): self.close(); return False

captured = []
def transport(payload=None, sse=None, http_error=None):
    """Next requests get `payload` (JSON), or `sse` (list of event dicts /
    raw strings), or raise an HTTP error (code, json body)."""
    def fake_urlopen(req, timeout=None):
        captured.append({"url": req.full_url, "timeout": timeout,
                         "headers": {k.lower(): v for k, v in req.header_items()},
                         "body": json.loads(req.data.decode())})
        if http_error:
            code, body = http_error
            raise urllib.error.HTTPError(req.full_url, code, "err", {},
                                         io.BytesIO(json.dumps(body).encode()))
        if sse is not None:
            out = ""
            for ev in sse:
                out += (ev if isinstance(ev, str) else "data: " + json.dumps(ev)) + "\r\n\r\n"
            return FakeResp(out.encode())
        return FakeResp(json.dumps(payload).encode())
    captured.clear()
    urllib.request.urlopen = fake_urlopen

def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except Exception as e:
        return e
    return None

def gem_chunk(text=None, finish=None, thought=False):
    parts = [{"text": text, **({"thought": True} if thought else {})}] if text is not None else []
    c = {"content": {"parts": parts, "role": "model"}, "index": 0}
    if finish:
        c["finishReason"] = finish
    return {"candidates": [c]}


print("Settings: provider and model resolution")
env()
check("claude model -> anthropic", cfg.provider_for("claude-sonnet-5-5") == "anthropic")
check("gemini model -> gemini", cfg.provider_for("gemini-4-argon") == "gemini")
check("models/ prefix ok", cfg.provider_for("models/gemini-4-argon") == "gemini")
check("gpt model -> openai", cfg.provider_for("gpt-5.1") == "openai")
check("unknown model, no hints -> error", isinstance(raises(cfg.provider_for, "deepseek-chat"), ValueError))
env(LLM_BASE_URL="https://api.deepseek.com/v1")
check("unknown model + LLM_BASE_URL -> openai", cfg.provider_for("deepseek-chat") == "openai")
env(LLM_PROVIDER="gemini")
check("LLM_PROVIDER wins over model id", cfg.provider_for("claude-x") == "gemini")
env(LLM_PROVIDER="foo")
check("bad LLM_PROVIDER -> error", isinstance(raises(cfg.provider_for, "x"), ValueError))
env(LLM_PROVIDER="gemini   # switched for testing", LLM_MODEL="gemini-4-argon\t# note")
check("trailing # comment in the env file ignored",
      cfg.provider_for("x") == "gemini" and cfg.model_for("KP_LLM_MODEL") == "gemini-4-argon")
env()
check("no settings -> previous default model", cfg.model_for("KP_LLM_MODEL") == "claude-sonnet-5-5")
env(LLM_PROVIDER="gemini")
check("gemini provider -> gemini default model", cfg.model_for("KP_LLM_MODEL") == "gemini-4-argon")
env(LLM_API_KEY="AIzaTEST")
check("gemini key alone -> gemini default model", cfg.model_for("CHAT_LLM_MODEL") == "gemini-4-argon")
env(LLM_MODEL="m-all", KP_LLM_MODEL="m-kp")
check("role variable wins over LLM_MODEL", cfg.model_for("KP_LLM_MODEL") == "m-kp")
check("LLM_MODEL used for other roles", cfg.model_for("CHAT_LLM_MODEL") == "m-all")
check("vedic falls back to KP model", cfg.model_for("VEDIC_LLM_MODEL", "KP_LLM_MODEL") == "m-kp")
env(LLM_PROVIDER="openai")
check("openai without model -> '' (reported, no crash)", cfg.model_for("KP_LLM_MODEL") == "")


print("Plain-text clean-up")
cases = [
    ("## Who You Are\n\nYou are **kind**.", "Who You Are\n\nYou are kind."),
    ("* one\n* two", "- one\n- two"),
    ("+ one", "- one"),
    ("**Career**: good", "Career: good"),
    ("  ### Indented", "Indented"),
    ("#1 priority", "#1 priority"),
    ("- plain dash", "- plain dash"),
    ("a * b", "a * b"),
    ("Rs. 500 -- fine.", "Rs. 500 -- fine."),
    ("* **Money**: steady\n  * nested", "- Money: steady\n  - nested"),
]
for raw, want in cases:
    m = lc.MarkdownStripper(); got = m.feed(raw) + m.flush()
    check(f"stream rules: {raw[:28]!r}", got == want, f"got {got!r}")
check("clean_text: *italic* removed", lc.clean_text("an *italic* word") == "an italic word")
check("clean_text: divider lines removed", lc.clean_text("A\n\n---\n\nB") == "A\n\nB")
check("clean_text: *** divider removed", lc.clean_text("A\n***\nB") == "A\n\nB", repr(lc.clean_text("A\n***\nB")))
check("clean_text: blank runs collapsed", lc.clean_text("A\n\n\n\nB") == "A\n\nB")
got = lc.clean_text("Venus—a key planet “shines”, it’s fine… 2026–2027")
check("clean_text: typographic punctuation -> plain ASCII",
      got == "Venus--a key planet \"shines\", it's fine... 2026-2027", repr(got))
check("clean_text: other characters untouched", lc.clean_text("Rohini रोहिणी") == "Rohini रोहिणी")
plain = ("Who You Are\n\nYou carry a steady, practical nature -- calm under pressure.\n\n"
         "What Your Chart Supports, and When\n\n- Career: well supported from mid-2027.\n\n"
         "In Short\n\nYour effort is best placed in work and home. Rs. 500 aside.")
check("text already plain is unchanged", lc.clean_text(plain) == plain)

tricky = ["## Head\n**Bold** and *it* text\n* bullet\n+ plus\n#tag\n  ### deep\nend*",
          "**a****b** ***c*** \n\n# \n#\n* \n*", plain, "x" * 50 + "\n## " + "y" * 30]
rng = random.Random(7)
same = True
for text in tricky:
    m = lc.MarkdownStripper(); whole = m.feed(text) + m.flush()
    for _ in range(300):
        cuts = sorted(rng.sample(range(1, len(text)), k=min(len(text) - 1, rng.randint(1, 12))))
        m = lc.MarkdownStripper(); out = ""; prev = 0
        for c in cuts + [len(text)]:
            out += m.feed(text[prev:c]); prev = c
        out += m.flush()
        if out != whole:
            same = False
    m = lc.MarkdownStripper(); out = "".join(m.feed(ch) for ch in text) + m.flush()
    same = same and out == whole
check("same result however the stream is split (1200 random splits)", same)


print("anthropic: stream parsing")
env(LLM_API_KEY="sk-ant-test")
transport(sse=[{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}},
               {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "lo"}},
               {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}}])
items = list(lc.stream("SYS", "CTX", [{"role": "user", "content": "q"}], "claude-sonnet-5-5", 100))
check("text and stop reason", items == ["Hel", "lo", ("__stop__", "max_tokens")], str(items))
check("no cap on anthropic (API enforces max_tokens)", captured[0]["body"]["max_tokens"] == 100)
transport(sse=[{"type": "error", "error": {"message": "overloaded"}}])
e = raises(lambda: list(lc.stream("S", "C", [], "claude-sonnet-5-5", 100)))
check("error event raises", isinstance(e, lc.LLMError) and "overloaded" in str(e), repr(e))


print("gemini: reading (generateContent)")
env(LLM_PROVIDER="gemini", LLM_API_KEY="AIzaTEST")
transport(payload={"candidates": [{"content": {"parts": [
    {"text": "planning the reading...", "thought": True},
    {"text": "## Who You Are\n\nYou are **warm**."}]}, "finishReason": "STOP"}]})
out = lc.complete("SYS", "USER", "gemini-4-argon", 4096)
r = captured[0]
check("endpoint", r["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-argon:generateContent", r["url"])
check("auth header", r["headers"].get("x-goog-api-key") == "AIzaTEST")
check("system prompt sent unchanged", r["body"]["system_instruction"] == {"parts": [{"text": "SYS"}]})
check("user message sent unchanged, after today's date",
      r["body"]["contents"] == [{"role": "user", "parts": [{"text": lc.today_line() + "\n\nUSER"}]}])
import datetime as _dt
check("date line names today's year", lc.today_line().startswith("Today's date is ")
      and str(_dt.date.today().year) in lc.today_line(), lc.today_line())
check("room for thinking: 4096 visible + 28672 = 32768",
      r["body"]["generationConfig"]["maxOutputTokens"] == 32768, str(r["body"]["generationConfig"]))
check("thinking low by default", r["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"})
check("no temperature sent", "temperature" not in r["body"]["generationConfig"])
check("reading timeout generous", r["timeout"] >= 240)
check("thought text dropped, markdown cleaned", out == "Who You Are\n\nYou are warm.", repr(out))
os.environ["LLM_THINKING"] = "medium"
transport(payload=gem_chunk("ok", "STOP")); lc.complete("S", "U", "gemini-4-argon", 4096)
check("LLM_THINKING=medium sent", captured[0]["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "medium"})
os.environ["LLM_THINKING"] = "none"
transport(payload=gem_chunk("ok", "STOP")); lc.complete("S", "U", "gemini-4-argon", 4096)
check("LLM_THINKING=none sends no thinking setting", "thinkingConfig" not in captured[0]["body"]["generationConfig"])
del os.environ["LLM_THINKING"]
transport(payload={"promptFeedback": {"blockReason": "SAFETY"}})
e = raises(lc.complete, "S", "U", "gemini-4-argon", 4096)
check("blocked prompt raises", isinstance(e, lc.LLMError) and "SAFETY" in str(e), repr(e))
transport(payload=gem_chunk(None, "SAFETY"))
check("stopped for safety with no text raises", isinstance(raises(lc.complete, "S", "U", "gemini-4-argon", 4096), lc.LLMError))
transport(payload=gem_chunk("", "MAX_TOKENS"))
e = raises(lc.complete, "S", "U", "gemini-4-argon", 4096)
check("thinking used everything -> raises 'empty'", isinstance(e, lc.LLMError) and "empty" in str(e), repr(e))
transport(http_error=(400, {"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT"}}))
e = raises(lc.complete, "S", "U", "gemini-4-argon", 4096)
check("HTTP error carries provider message", isinstance(e, lc.LLMError) and "400" in str(e) and "API key not valid" in str(e), repr(e))
transport(http_error=(404, [{"error": {"message": "model not found"}}]))
e = raises(lc.complete, "S", "U", "gemini-4-argon", 4096)
check("HTTP error as list parsed", "model not found" in str(e), repr(e))
transport(payload=gem_chunk("OK", "STOP")); lc.ping("gemini-4-argon")
check("ping sends no system prompt", "system_instruction" not in captured[0]["body"])

import kp_interpret
transport(http_error=(503, {"error": {"message": "overloaded"}}))
res = kp_interpret.interpret({"ascendant": {"sign": "Aries"}}, api_key="AIzaTEST")
check("KP reading falls back to template on failure", res["source"] == "template" and "overloaded" in res.get("note", ""), str(res)[:120])
transport(payload=gem_chunk("A reading.", "STOP"))
res = kp_interpret.interpret({"x": 1}, api_key="AIzaTEST")
check("KP reading via gemini -> source llm", res == {"narrative": "A reading.", "source": "llm"}, str(res))


print("gemini: chat (streamGenerateContent)")
transport(sse=[gem_chunk("## Hel"), gem_chunk("lo **wor"), gem_chunk("ld**", "STOP"),
               {"usageMetadata": {"promptTokenCount": 5}}])
hist = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}, {"role": "user", "content": "q2"}]
items = list(lc.stream("SYS", "CTX", hist, "gemini-4-argon", 1400))
r = captured[0]
check("stream endpoint", r["url"].endswith("/gemini-4-argon:streamGenerateContent?alt=sse"), r["url"])
check("system prompt + chart context + today's date",
      r["body"]["system_instruction"] == {"parts": [{"text": "SYS"}, {"text": "CTX\n\n" + lc.today_line()}]})
check("history roles mapped (assistant -> model)", [c["role"] for c in r["body"]["contents"]] == ["user", "model", "user"])
check("text streamed and cleaned", "".join(i for i in items if isinstance(i, str)) == "Hello world", str(items))
transport(sse=[gem_chunk("one—two “three”"), gem_chunk("", "STOP")])
items = list(lc.stream("S", "C", hist, "gemini-4-argon", 1400))
check("chat punctuation made plain ASCII", items[0] == 'one--two "three"', str(items))
check("stop STOP -> end_turn", items[-1] == ("__stop__", "end_turn"))
long_chunks = [gem_chunk("word " * 2) for _ in range(40)] + [gem_chunk("end", "STOP")]
transport(sse=long_chunks)
items = list(lc.stream("S", "C", hist, "gemini-4-argon", 10))
text = "".join(i for i in items if isinstance(i, str))
check("visible answer capped near max_tokens (10 tokens ~ 40 chars)", 0 < len(text) <= 40, repr(text))
check("capped answer reports max_tokens (chat shows 'shortened')", items[-1] == ("__stop__", "max_tokens"))
check("capped answer cut at a word boundary", not text.endswith("wor"), repr(text))
transport(sse=[gem_chunk(None, "SAFETY")])
check("blocked chat raises (logged, 'try again' shown)", isinstance(raises(lambda: list(lc.stream("S", "C", hist, "gemini-4-argon", 100))), lc.LLMError))


print("openai: official and compatible services")
env(LLM_PROVIDER="openai", LLM_API_KEY="sk-test", LLM_MODEL="gpt-5.1")
transport(payload={"choices": [{"message": {"content": "**Hi** there"}, "finish_reason": "stop"}]})
out = lc.complete("SYS", "USER", "gpt-5.1", 4096)
r = captured[0]
check("endpoint", r["url"] == "https://api.openai.com/v1/chat/completions", r["url"])
check("bearer auth", r["headers"].get("authorization") == "Bearer sk-test")
check("system + user messages", r["body"]["messages"] == [{"role": "system", "content": "SYS"},
                                                          {"role": "user", "content": lc.today_line() + "\n\nUSER"}])
check("official: max_completion_tokens with thinking room", r["body"].get("max_completion_tokens") == 4096 + 16384)
check("no reasoning_effort unless LLM_THINKING set", "reasoning_effort" not in r["body"])
check("answer cleaned", out == "Hi there", repr(out))
os.environ["LLM_THINKING"] = "low"
transport(payload={"choices": [{"message": {"content": "x"}, "finish_reason": "stop"}]}); lc.complete("S", "U", "gpt-5.1", 100)
check("LLM_THINKING=low -> reasoning_effort low", captured[0]["body"].get("reasoning_effort") == "low")
env(LLM_PROVIDER="openai", LLM_API_KEY="k", LLM_BASE_URL="https://api.deepseek.com/v1/")
transport(sse=['data: {"choices":[{"delta":{"content":"Hel"}}]}', 'data: {"choices":[{"delta":{"content":"lo"},"finish_reason":"length"}]}',
               'data: {"choices":[],"usage":{"total_tokens":9}}', "data: [DONE]"])
items = list(lc.stream("SYS", "CTX", hist, "deepseek-chat", 10))
r = captured[0]
check("compatible service endpoint", r["url"] == "https://api.deepseek.com/v1/chat/completions", r["url"])
check("compatible service: plain max_tokens, no room added", r["body"].get("max_tokens") == 10 and "max_completion_tokens" not in r["body"])
check("system prompt, context and date joined",
      r["body"]["messages"][0] == {"role": "system", "content": "SYS\n\nCTX\n\n" + lc.today_line()})
check("stream text + 'length' -> max_tokens", items == ["Hel", "lo", ("__stop__", "max_tokens")], str(items))


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
