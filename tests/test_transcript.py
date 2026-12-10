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


def test_a_fenced_draft_is_read_and_code_is_not():
    from hodor.transcript import speakable

    reply = """Черновик — копируй блок ниже:

```
Роман, привіт! Подивився на звіт.
Оцінка: день-два роботи, точніше скажу завтра.
```

А запускается так:

```sh
uv run hodor voice --open
```
"""
    lines = speakable(reply)
    assert "Роман, привіт! Подивився на звіт." in lines
    assert "Оцінка: день-два роботи, точніше скажу завтра." in lines
    assert sum("блок кода" in ln for ln in lines) == 1
    assert not any("uv run" in ln for ln in lines)


def test_untagged_code_is_still_skipped():
    from hodor.transcript import is_prose

    assert not is_prose("", "x = compute(a, b)\nprint(x)\n")
    assert not is_prose("", "$ git status\n$ git push\n")
    assert not is_prose("python", "просто текст\n")
    assert is_prose("", "Привет! Это черновик письма.\nВторая строка, с запятой.\n")
    # (the owner's rehearsal: a one-line draft with a semicolon was skipped as code)
    assert is_prose("", "Роман, привет! По отчёту [отчёт] оценка у меня [оценка]; готов обсудить детали.\n")
    assert not is_prose("", "int x = 1;\nreturn x;\n")
    assert not is_prose("", "<div class=\"a\">текст</div>\n")
