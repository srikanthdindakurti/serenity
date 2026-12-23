# Security

Please report a security problem privately, not in a public issue: use
**Security > Report a vulnerability** on this repository.

Keys, passwords and personal details belong in the settings file on the server,
never in this repository. `tools/check_secrets.py` looks for them, and
`tools/pre-commit` runs it before every commit once installed (see the README).
