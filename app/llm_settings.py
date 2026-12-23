"""
Which AI model (large language model, LLM) Serenity uses, in one place.

Everything is set in /etc/serenity.env, so switching provider or model never
needs a code change:

    LLM_PROVIDER=gemini         anthropic | gemini | openai
                                (optional: worked out from the model id)
    LLM_MODEL=gemini-4-argon    the model for readings and chat (optional:
                                each provider has a default below)
    LLM_API_KEY=...             the key for that provider (required)

Optional extras:

    KP_LLM_MODEL, VEDIC_LLM_MODEL, CHAT_LLM_MODEL
                                a different model for just one role
    LLM_THINKING=low            how much hidden "thinking" the model does
                                before it writes. gemini: low | medium | high
                                (default low); openai reasoning models:
                                low | medium | high (sent only when set);
                                "none" sends no thinking setting at all.
                                anthropic ignores it: thinking stays off.
    LLM_BASE_URL=https://...    openai only: any OpenAI-compatible service
                                (DeepSeek, Mistral, Groq, OpenRouter, a local
                                server ...). Default https://api.openai.com/v1

After any change, on the server:
    check_models.py    one tiny call per role: is the key/model accepted?
    check_readings.py  one full KP + Vedic reading and a chat answer, with
                       automatic quality checks
then restart. The request formats themselves live in llm_client.py.
"""

import os

PROVIDERS = ("anthropic", "gemini", "openai")

# The model used when neither LLM_MODEL nor a per-role variable is set.
DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "gemini": "gemini-4-argon"}

# The provider assumed when nothing in the settings says otherwise.
FALLBACK_PROVIDER = "anthropic"


def _env(name: str) -> str:
    # systemd keeps a trailing "  # comment" as part of the value; drop it.
    return (os.environ.get(name) or "").split(" #")[0].split("\t#")[0].strip()


def api_key() -> str:
    return _env("LLM_API_KEY")


def base_url() -> str:
    return _env("LLM_BASE_URL").rstrip("/")


def thinking_level() -> str:
    """LLM_THINKING as written (lower-case), or "" when not set."""
    return _env("LLM_THINKING").lower()


def _provider_from_key(key: str) -> str:
    if key.startswith("sk-ant-"):
        return "anthropic"
    if key.startswith("AIza"):
        return "gemini"
    return ""


def configured_provider() -> str:
    """LLM_PROVIDER if set, else recognised from the key, else the fallback."""
    p = _env("LLM_PROVIDER").lower()
    return p or _provider_from_key(api_key()) or FALLBACK_PROVIDER


def provider_for(model: str) -> str:
    """Which request format this model needs. LLM_PROVIDER always wins;
    otherwise it is recognised from the model id, then from the key."""
    p = _env("LLM_PROVIDER").lower()
    if p:
        if p not in PROVIDERS:
            raise ValueError(f"LLM_PROVIDER={p!r} is not one of: {', '.join(PROVIDERS)}")
        return p
    m = (model or "").lower().split("/")[-1]
    if m.startswith("claude"):
        return "anthropic"
    if m.startswith(("gemini", "gemma")):
        return "gemini"
    if m.startswith(("gpt", "chatgpt", "o1", "o3", "o4")):
        return "openai"
    p = _provider_from_key(api_key()) or ("openai" if base_url() else "")
    if p:
        return p
    raise ValueError(f"cannot tell which provider serves model {model!r}: "
                     "set LLM_PROVIDER in /etc/serenity.env")


def model_for(*env_names: str) -> str:
    """The first of these variables that is set, then LLM_MODEL, then the
    default model of the configured provider ("" if it has none, which
    check_models.py reports instead of the site failing to start)."""
    for name in env_names + ("LLM_MODEL",):
        val = _env(name)
        if val:
            return val
    return DEFAULT_MODELS.get(configured_provider(), "")


# ---- anthropic: how to switch thinking off ----------------------------------
# Readings and chat are plain prose, so up-front thinking is switched off for
# cost, speed and a predictable max_tokens. The models in _ACCEPTS_DISABLED take
# {"type": "disabled"}; newer ones REJECT that with a 400 error and take
# {"type": "between_tools"} instead (their lowest setting; without tools the
# reply is plain text only). Source: the provider's migration guide,
# platform.claude.com/docs/en/models/sonnet-5-5/migration-guide
_ACCEPTS_DISABLED = {"claude-sonnet-5"}


def thinking_off(model: str) -> dict:
    """The anthropic request value that turns up-front thinking off."""
    if model in _ACCEPTS_DISABLED:
        return {"type": "disabled"}
    return {"type": "between_tools"}


def load_env_file(path: str = "/etc/serenity.env") -> None:
    """The service gets /etc/serenity.env from systemd; a script run over ssh
    does not, so the check scripts read it here the same way. Lines starting
    with # are ignored. Variables already set win."""
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:]
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError as e:
        print(f"  (could not read {path}: {e})")
