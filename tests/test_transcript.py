import json

from hodor import transcript


def _write(path, entries):
    path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n")


def _user(text):
    return {"type": "user", "message": {"content": text}}


def _assistant(*blocks):
    return {"type": "assistant", "message": {"content": list(blocks)}}


def test_last_reply_joins_the_texts_of_the_last_answered_turn(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, [
        _user("старый вопрос"), _assistant({"type": "text", "text": "старый ответ"}),
        _user("новый вопрос"),
        _assistant({"type": "text", "text": "Часть один."}, {"type": "tool_use", "name": "Bash"}),
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
        _assistant({"type": "thinking", "thinking": ""}),
        _assistant({"type": "text", "text": "Часть два."}),
        {"type": "system"},
    ])
    assert transcript.last_reply(p) == "Часть один.\n\nЧасть два."


def test_a_prompt_still_in_work_gives_the_previous_reply(tmp_path):
    p = tmp_path / "s.jsonl"
    _write(p, [_user("q1"), _assistant({"type": "text", "text": "ответ 1"}), _user("q2")])
    assert transcript.last_reply(p) == "ответ 1"


def test_transcript_for_joins_pid_and_session(tmp_path, monkeypatch):
    conf = tmp_path / ".claude"
    (conf / "sessions").mkdir(parents=True)
    (conf / "projects" / "-x").mkdir(parents=True)
    (conf / "sessions" / "42.json").write_text(json.dumps({"sessionId": "abc"}))
    (conf / "projects" / "-x" / "abc.jsonl").write_text("")
    monkeypatch.setattr(transcript, "CONFIG_DIRS", [conf])
    assert transcript.transcript_for(42) == conf / "projects" / "-x" / "abc.jsonl"
    assert transcript.transcript_for(7) is None


def test_speakable_drops_markdown():
    lines = transcript.speakable("## Итог\n- **API.** см. `src/a.ts`\n| a | b |\n|---|---|\n```py\nx=1\n```\n[док](http://x)")
    assert lines == ["Итог", "API. см. src/a.ts", "a, b", "(тут блок кода, пропускаю)", "док"]
