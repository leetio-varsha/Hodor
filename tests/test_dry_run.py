import asyncio

from hodor import herdr


def test_dry_run_reaches_no_session(monkeypatch, capsys):
    async def boom(*argv):
        raise AssertionError(f"ran {argv}")

    monkeypatch.setenv("HODOR_DRY_RUN", "1")
    monkeypatch.setattr(herdr, "_run", boom)
    asyncio.run(herdr.send("t8", "да"))
    asyncio.run(herdr.show("t8"))
    asyncio.run(herdr.open_session(space_id=None, name=None, folder=None, argv=None, task="x"))
    out = capsys.readouterr().out
    assert out.count("[dry run]") == 3 and "would send to t8" in out


def test_a_send_is_not_signed_by_hodors_terminal(monkeypatch):
    import asyncio

    from hodor import herdr

    seen = {}

    async def run(*argv, timeout=15, env=None):
        seen.update(argv=argv, env=env)
        return "{}"

    monkeypatch.delenv("HODOR_DRY_RUN", raising=False)
    monkeypatch.setenv("HC_TERMINAL_ID", "t67")
    monkeypatch.setattr(herdr, "SELF", "t67")
    monkeypatch.setattr(herdr, "_run", run)
    asyncio.run(herdr.send("t8", "продолжай"))
    assert seen["argv"][:2] == ("hc", "send") and "HC_TERMINAL_ID" not in seen["env"] and "PATH" in seen["env"]
