"""Check: the configured AI model (LLM) accepts Serenity's requests.

For each AI role (KP reading, Vedic reading, chat) this works out the provider
and model exactly as the site does (the LLM_ settings in /etc/serenity.env,
see llm_settings.py), then sends ONE tiny request with the same thinking
setting the site sends. It reports OK, or the provider's own error message.
Cost: a few tokens, well under one paisa.

Run BEFORE restarting after any provider, model or key change:
  ssh root@YOUR-SERVER "/opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/check_models.py"

Then run check_readings.py for a full test reading with quality checks.
Exits non-zero on any failure -- do not restart until it passes.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ENV_FILE = "/etc/serenity.env"

import llm_settings as cfg  # noqa: E402

cfg.load_env_file(ENV_FILE)
import llm_client  # noqa: E402

KEY = cfg.api_key()
ROLES = [("KP reading", cfg.model_for("KP_LLM_MODEL")),
         ("Vedic reading", cfg.model_for("VEDIC_LLM_MODEL", "KP_LLM_MODEL")),
         ("Chat", cfg.model_for("CHAT_LLM_MODEL"))]

print("AI models (LLM_ settings in " + ENV_FILE + "; defaults in llm_settings.py)")
if not KEY:
    print("  [FAIL] LLM_API_KEY not found in the environment or " + ENV_FILE)
    sys.exit(1)

results = {}
fails = 0
for role, model in ROLES:
    try:
        provider = cfg.provider_for(model)
        thinking = llm_client.thinking_label(model)
    except ValueError as e:
        provider, thinking = "?", "?"
        results[model] = (False, str(e))
    if model not in results:
        try:
            results[model] = (True, f"replied {llm_client.ping(model, KEY)[:20]!r}")
        except Exception as e:
            results[model] = (False, f"{e}")
    ok, detail = results[model]
    fails += 0 if ok else 1
    print(f"  [{'OK' if ok else 'FAIL'}]{'  ' if ok else ''} {role:14s} {provider:9s} "
          f"{model or '(none)':22s} thinking={thinking:20s} {detail}")

print()
if fails:
    print("FAIL -- do not restart. Fix the LLM_ lines in " + ENV_FILE + " (or switch")
    print("back to the block that worked before) and run this again.")
    sys.exit(1)
print("PASS -- next run check_readings.py, then restart.")
