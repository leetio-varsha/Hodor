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
