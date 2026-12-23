# Security

Please report a security problem privately, by email to
support@serenitycorpus.com, and not in a public issue.

Keys, passwords and personal details belong in the settings file on the server,
never in this repository. `tools/check_secrets.py` looks for them, and
`tools/pre-commit` runs it before every commit once installed (see the README).
