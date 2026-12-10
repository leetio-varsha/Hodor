import json
import os

from hodor.callstate import CallState, is_tiho


def write(path, **data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"v": 1, "pid": 4242, **data}))
    os.replace(tmp, path)  # as Tiho writes it
    st = path.stat()
    os.utime(path, (st.st_atime, st.st_mtime + write.n))  # a distinct mtime on fast filesystems
    write.n += 1


write.n = 1


def test_no_file_means_work_as_usual(tmp_path):
    assert CallState(tmp_path / "call-state.json", is_tiho=lambda p: True).quiet() is False


def test_quiet_on_a_call_by_a_running_tiho(tmp_path):
    p = tmp_path / "call-state.json"
    cs = CallState(p, is_tiho=lambda pid: pid == 4242)
    write(p, call=True, listening=True)
    assert cs.quiet() is True
    write(p, call=False, listening=True)  # the grace minute: `listening` alone does not mute
    assert cs.quiet() is False


def test_stale_file_after_a_crash_is_ignored(tmp_path):
    p = tmp_path / "call-state.json"
    write(p, call=True, listening=True)
    assert CallState(p, is_tiho=lambda pid: False).quiet() is False


def test_broken_json_is_ignored(tmp_path):
    p = tmp_path / "call-state.json"
    p.write_text("{not json")
    assert CallState(p, is_tiho=lambda pid: True).quiet() is False


def test_listening_field_can_be_chosen(tmp_path):
    p = tmp_path / "call-state.json"
    write(p, call=False, listening=True)
    assert CallState(p, field="listening", is_tiho=lambda pid: True).quiet() is True


def test_is_tiho_rejects_other_processes():
    assert is_tiho(os.getpid()) is False  # this is python, not Tiho
    assert is_tiho(2**22 + 12345) is False  # no such process
