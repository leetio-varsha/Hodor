"""Summarise a rehearsal or debug log: the key events on one timeline, and how long each
answer took.

    HODOR_DEBUG=1 uv run hodor replay w-roman w-short@40 > run.log 2>&1
    uv run python scripts/rehearsal_summary.py run.log [-b]

Times are seconds from the first stamped line; `~` marks a line without a stamp of its
own (it carries the last one seen). `-b` leaves out what the ear heard and the VAD's
start/stop lines. LATENCY is from the end of the owner's phrase to Hodor's first sound,
split at the committed transcript.
"""
import re
import sys

STAMP = re.compile(r"(\d\d):(\d\d):(\d\d)\.(\d{3})")
KEEP = re.compile(r"^\[(?!mic\] )|^Ходор:|^Ты \(|Committed transcript|Bot started speaking$|Bot stopped speaking$"
                  r"|User started speaking|User stopped speaking|Traceback|ERROR|no longer usable")
PIPECAT = re.compile(r"^\d{4}-\d\d-\d\d [\d:.]+ \| \w+ +\| pipecat\.[\w.]+:\w+:\d+ - ")


def seconds(m: re.Match) -> float:
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4]) / 1000


def events(path: str) -> list[tuple[float, bool, str]]:
    start, last, out = None, 0.0, []
    for line in open(path, errors="replace"):
        line = line.rstrip("\n")
        if "frame_processor:link" in line or not KEEP.search(line):
            continue
        m = STAMP.search(line[:40]) or (STAMP.search(line) if line.startswith("[mic") else None)
        if m:
            last = seconds(m)
            start = last if start is None else start
        text = re.sub(r" \d\d:\d\d:\d\d\.\d{3}$", "", PIPECAT.sub("", line))
        out.append((last - (start if start is not None else last), bool(m), text))
    return out


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "-b"]
    if len(args) != 1:
        sys.exit(__doc__)
    brief, ev = "-b" in sys.argv, events(args[0])
    for t, exact, text in ev:
        if brief and (text.startswith("[heard]") or "User st" in text):
            continue
        print(f"{t:6.1f}{' ' if exact else '~'} {text[:180]}")
    phrase_ends = [t for t, _, x in ev if x.startswith("[mic phrase")]
    for i, (t, _, x) in enumerate(ev):
        if not x.startswith("Ты ("):
            continue
        end = max((p for p in phrase_ends if p <= t + 0.5), default=None)
        voice = next((s for s, _, sx in ev[i:] if sx == "Bot started speaking"), None)
        commit = max((c for c, _, cx in ev[:i] if "Committed" in cx), default=None)
        if end is not None and voice is not None:
            print(f"LATENCY {voice - end:4.1f}s  (speech end -> transcript {commit - end if commit else 0:4.1f}s, "
                  f"transcript -> voice {voice - (commit or end):4.1f}s)  {x[:60]}")


if __name__ == "__main__":
    main()
