"""An agent's own words, verbatim, from its Claude Code transcript instead of the screen.

The screen holds only the tail of a long answer. Claude Code records every session as
JSONL: `<config>/sessions/<pid>.json` names the session id of the process, and
`<config>/projects/<cwd slug>/<session id>.jsonl` holds the conversation. Herdr gives the
foreground pid of each terminal, which joins the two. Read-only; Kimi sessions have no
such file and fall back to the screen.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HOME = Path.home()
# The default config folder, further accounts (one folder each), and Claude Code on Kimi.
CONFIG_DIRS = [HOME / ".claude", *sorted((HOME / ".claude-profiles").glob("*")), HOME / ".claude-kimi"]
TAIL_BYTES = 4 * 1024 * 1024  # transcripts reach tens of MB; the last reply is at the end


def transcript_for(pid: int) -> Path | None:
    for conf in CONFIG_DIRS:
        rec = conf / "sessions" / f"{pid}.json"
        if not rec.is_file():
            continue
        try:
            sid = json.loads(rec.read_text()).get("sessionId")
        except (OSError, ValueError):
            continue
        if not sid:
            continue
        for path in (conf / "projects").glob(f"*/{sid}.jsonl"):
            return path
    return None


def _is_prompt(entry: dict) -> bool:
    """A message the owner typed (not a tool result, not a hidden meta entry)."""
    if entry.get("type") != "user" or entry.get("isSidechain") or entry.get("isMeta"):
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return True
    return isinstance(content, list) and any(b.get("type") == "text" for b in content)


def last_reply(path: Path) -> str | None:
    """The text of the agent's last finished reply: every text block it wrote after the
    owner's last prompt that it answered."""
    with path.open("rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - TAIL_BYTES))
        lines = f.read().decode("utf-8", "replace").splitlines()
    if size > TAIL_BYTES:
        lines = lines[1:]  # the first line was cut
    parts: list[str] = []
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if _is_prompt(entry):
            if parts:
                break
            continue  # a prompt still being worked on: give the reply before it
        if entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        content = (entry.get("message") or {}).get("content") or []
        texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        parts[:0] = [t for t in texts if t.strip()]
    return "\n\n".join(parts) or None


_FENCE = re.compile(r"```([^\n`]*)\n(.*?)```", re.S)
_CODE_LINE = re.compile(
    # (a semicolon or an angle bracket alone is punctuation: «…у меня [балл]; готов обсудить»)
    r"[{}|$\\]|;\s*$|</?\w+[^>]*>|=>|==|:=|->|^\s*(?:def|class|import|from|const|let|var|function|return|if|for|while|git|npm|uv|cd)\b"
    r"|^\s*[$#>]\s|\w\(.*\)|^\s*[\w.-]+\s*=\s*\S"
)


def is_prose(lang: str, body: str) -> bool:
    """A fenced block that holds text for a person (a message draft to copy and send), not
    code: no language given, mostly letters, hardly a line that looks like code. Such a
    block is often the very thing the owner asks to hear."""
    if lang.strip().lower() not in ("", "text", "txt", "plain", "md", "markdown"):
        return False
    lines = [ln for ln in body.splitlines() if ln.strip()]
    if not lines:
        return False
    letters = sum(c.isalpha() or c.isspace() for c in body)
    codey = sum(1 for ln in lines if _CODE_LINE.search(ln))
    return letters / len(body) > 0.8 and codey / len(lines) < 0.2


def _fence(m: re.Match) -> str:
    return f"\n{m.group(2)}\n" if is_prose(m.group(1), m.group(2)) else " (тут блок кода, пропускаю) "
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL = re.compile(r"https?://\S+")


def speakable(text: str) -> list[str]:
    """Markdown turned into lines a voice can read: code blocks and URLs named, not spelled;
    a fenced block of plain text (a draft) is read like the rest."""
    text = _FENCE.sub(_fence, text)
    text = _LINK.sub(r"\1", text)
    text = _URL.sub("ссылка", text)
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or set(line) <= set("|-: "):
            continue  # blank lines and table rules
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^([-*+]|\d+\.)\s+", "", line)
        line = line.replace("**", "").replace("__", "").replace("`", "")
        if "|" in line:
            line = ", ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
        out.append(line)
    return out
