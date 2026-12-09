"""Where Hodor gets its keys: the environment first, then Bitwarden.

Keys never live in the repo or in a plain file. In Bitwarden they are login items whose
password is the key; the vault must be unlocked (`bw unlock --raw > ~/.bw_session`).
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

SESSION_FILE = Path.home() / ".bw_session"

# env var -> Bitwarden item name
ITEMS = {
    "ELEVENLABS_API_KEY": "ElevenLabs API — hodor",
}


class SecretUnavailable(RuntimeError):
    pass


def get(name: str) -> str:
    """The secret `name` (an env var name from ITEMS). Never logs or prints the value."""
    value = os.environ.get(name)
    if value:
        return value
    item = ITEMS.get(name)
    if item is None:
        raise SecretUnavailable(f"{name}: not set and no Bitwarden item is mapped to it")
    if not SESSION_FILE.exists():
        raise SecretUnavailable(
            f"{name}: Bitwarden is locked. Run: bw unlock --raw > ~/.bw_session && chmod 600 ~/.bw_session"
        )
    session = SESSION_FILE.read_text().strip()
    done = subprocess.run(
        ["bw", "get", "password", item, "--session", session],
        capture_output=True, text=True, timeout=30,
    )
    if done.returncode != 0 or not done.stdout.strip():
        # bw's error text never contains the secret; it may say "Vault is locked" or "Not found"
        raise SecretUnavailable(f"{name}: bw could not read '{item}': {done.stderr.strip()[:200]}")
    return done.stdout.strip()
