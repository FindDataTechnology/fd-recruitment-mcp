"""§2.6 并发 claim：同一设备只允许一个 claimed/running。

验证：10 并发 claim 只成功 1 个。
"""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fd_recruitment_mcp import intents, store


def _ctx():
    return {"user_id": "u1", "device_id": "d1", "device_online": True,
            "write_enabled": True, "sources_enabled": ["boss", "linkedin"]}


def _seed_many(tmp_path, n, device_id="d1"):
    """创建 n 条 queued 意图，同一 device_id。"""
    import uuid as _uuid
    db = str(tmp_path / "t.db")
    c = store.connect(db)
    ids = []
    for i in range(n):
        jid = f"j{i}"
        store.upsert_job(c, {"job_id": jid, "source": "boss", "source_job_id": None,
                             "raw_hash": f"abc-{i}", "title": f"Job {i}",
                             "company_display_name": "ACME",
                             "created_at": "2026-12-06T00:00:00Z"})
        iid = str(_uuid.uuid4())
        c.execute(
            "INSERT INTO application_intent (id, user_id, device_id, source, job_id, "
            "resume_ref_hash, answers_hash, payload_hash, state, preview, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (iid, "u1", device_id, "boss", jid, f"rh-{i}", f"ah-{i}", f"ph-{i}", "queued",
             "{}", "2026-12-06T00:00:00Z"))
        ids.append(iid)
    c.commit()
    c.close()
    return ids, db


def test_concurrent_claim_same_device_only_one_wins(tmp_path):
    """10 并发 claim 同一 device 的不同 queued 意图，只有 1 个成功。"""
    ids, db = _seed_many(tmp_path, 10)
    barrier = threading.Barrier(10)
    results: list[dict] = [None] * 10
    errors: list[Exception] = [None] * 10

    def _claim(idx):
        try:
            barrier.wait()
            c = store.connect(db)
            results[idx] = intents.claim(c, ids[idx], ctx=_ctx())
            c.close()
        except Exception as e:
            errors[idx] = e

    threads = [threading.Thread(target=_claim, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    wins = [r for r in results if r and r.get("status") == "ok"]
    device_busy = [r for r in results if r and r.get("code") == "device_busy"]
    assert len(wins) == 1, f"expected 1 win, got {len(wins)}: {results}"
    assert len(device_busy) == 9, f"expected 9 device_busy, got {len(device_busy)}: {results}"
    assert all(e is None for e in errors), f"unexpected errors: {errors[:3]}"


def test_concurrent_claim_same_intent(tmp_path):
    """同一 queued 意图被 10 并发 claim，只有 1 个成功。"""
    ids, db = _seed_many(tmp_path, 1)
    iid = ids[0]
    barrier = threading.Barrier(10)
    results: list[dict] = [None] * 10
    errors: list[Exception] = [None] * 10

    def _claim(idx):
        try:
            barrier.wait()
            c = store.connect(db)
            results[idx] = intents.claim(c, iid, ctx=_ctx())
            c.close()
        except Exception as e:
            errors[idx] = e

    threads = [threading.Thread(target=_claim, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    wins = [r for r in results if r and r.get("status") == "ok"]
    rejected = [r for r in results if r and r.get("status") == "rejected"]
    assert len(wins) == 1, f"expected 1 win, got {len(wins)}: {results}"
    assert len(rejected) == 9, f"expected 9 rejected, got {len(rejected)}: {results}"
    assert all(e is None for e in errors), f"unexpected errors: {errors[:3]}"