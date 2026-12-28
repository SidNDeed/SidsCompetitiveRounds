"""The automatic log's body is read off the event loop, and a log folder that cannot be opened is a failed sweep (auto_logs).

  RL1  another task has its turn while the body is decoded, parsed and read by the credential rule;
  RL2  a body that is no JSON, no object or has no account id is refused with the words it always had;
  FE1  the folder is there and cannot be opened: the sweep fails, is counted, and says when it works again;
  FE2  a folder that nobody made yet is an empty one."""
import asyncio
import os
import sys

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import auto_logs  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
import test_auto_logs as base  # noqa: E402
from mail_watch_kit import loop_turns_during, mutant, red  # noqa: E402
from test_auto_logs import logdir, no_markers_held_over, no_opportunistic_prune, verified  # noqa: E402,F401

HOP = "await _hop(_CPU_POOL, AUTO_LOG_CPU_WAIT_S, _read_upload, raw)"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(auto_logs, "_BLOB_RESERVE_LOCK", asyncio.Lock())
    monkeypatch.setattr(auto_logs, "_BLOB_WRITE_STARTED", [0.0])
    monkeypatch.setattr(auto_logs, "_free_bytes", lambda directory: 10 ** 12)
    monkeypatch.setattr(auto_logs, "_ORPHAN_CURSOR", [""])


def turns(mp):
    async def go():
        db = base._ok_db()
        out, seen = await loop_turns_during(mp, auto_logs, "_read_upload",
                                            lambda: auto_logs.upload_auto_log(base._request(), db))
        assert seen == [True], ("RL1", seen)
        assert out["log_persisted"] is True, out
    asyncio.run(go())


def test_the_loop_has_its_turns(logdir, verified, monkeypatch):
    turns(monkeypatch)


def test_on_the_loop_it_is_seen(logdir, verified, monkeypatch):
    mutant(monkeypatch, auto_logs, "upload_auto_log", [(HOP, "_read_upload(raw)")])
    with red("RL1"):
        turns(monkeypatch)


@pytest.mark.parametrize("body,status,detail", [
    (b"{not json", 400, "malformed body"), (b"[1]", 400, "malformed body"),
    (b'{"log_text": "x"}', 422, "invalid body: 1 field(s)")])
def test_a_body_is_refused_with_the_same_words(logdir, verified, body, status, detail):
    with pytest.raises(HTTPException) as e:
        asyncio.run(auto_logs.upload_auto_log(base._request(body=body), base._ok_db()))
    assert (e.value.status_code, e.value.detail) == (status, detail), "RL2"


def sweeps(tmp_path, mp):
    """The retention loop over a folder path that is a file at first and a folder later."""
    where, said = tmp_path / "logs", []
    where.write_bytes(b"in the folder's place")
    mp.setattr(main, "BUG_REPORT_LOG_DIR", str(where))
    mp.setattr(auto_logs, "AUTO_LOG_SWEEP_BOOT_DELAY_S", 0)
    mp.setattr(auto_logs, "AUTO_LOG_SWEEP_EVERY_S", 0.02)
    mp.setattr(auto_logs, "print", lambda *a, **kw: said.append(" ".join(map(str, a))), raising=False)

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def nothing_due(db):
        return {"due": 1, "held": 0}
    mp.setattr(database, "async_session", Session)
    mp.setattr(auto_logs, "prune_auto_logs", nothing_due)

    async def go():
        task = asyncio.ensure_future(auto_logs.auto_log_retention_loop())
        try:
            failed = await base._until(lambda: any("retention sweep FAILED (2 consecutive)" in s for s in said), 5.0)
            assert failed, ("FE1", said[:4])
            where.unlink()
            where.mkdir()
            again = await base._until(lambda: any("retention sweep recovered" in s for s in said), 5.0)
            assert again, ("FE1", said[-2:])
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(go())


def test_a_folder_that_cannot_be_opened_is_a_failed_sweep(tmp_path, monkeypatch):
    sweeps(tmp_path, monkeypatch)


def test_a_quiet_sweep_is_seen(tmp_path, monkeypatch):
    mutant(monkeypatch, auto_logs, "_marker_candidates", [("except FileNotFoundError:", "except OSError:")])
    with red("FE1"):
        sweeps(tmp_path, monkeypatch)


def test_a_folder_nobody_made_yet_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "BUG_REPORT_LOG_DIR", str(tmp_path / "not there"))
    out = asyncio.run(auto_logs.prune_orphan_blobs(object()))
    assert (out["markers"], out["examined"], out["unlinked"]) == (0, 0, 0), "FE2"
