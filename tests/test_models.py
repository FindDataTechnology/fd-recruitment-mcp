import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from pydantic import ValidationError

from fd_recruitment_mcp import models as M


def _job(**kw):
    base = dict(source="boss", captured_at="2026-12-06T00:00:00Z", capture_mode="manual_paste",
                raw_hash="a" * 64, job_id="test-job")
    base.update(kw)
    return M.JobPosting(**base)


def test_missing_required_source():
    with pytest.raises(ValidationError):
        M.JobPosting(source="x", captured_at="2026-12-06T00:00:00Z", capture_mode="manual_paste")


def test_capture_time_required():
    with pytest.raises(ValidationError):
        M.JobPosting(source="boss", captured_at="", capture_mode="manual_paste", raw_hash="a" * 64)


def test_invalid_capture_mode():
    with pytest.raises(ValidationError):
        M.JobPosting(source="boss", captured_at="2026-12-06T00:00:00Z",
                     capture_mode="scrape", raw_hash="a" * 64)


def test_invalid_company_anchor():
    with pytest.raises(ValidationError):
        M.JobPosting(source="boss", captured_at="2026-12-06T00:00:00Z",
                     capture_mode="manual_paste", company_anchor="brand", raw_hash="a" * 64)


def test_salary_unknown_is_null_not_zero():
    job = _job(salary_text="薪资面议")
    assert job.salary_min is None and job.salary_max is None


def test_local_mode_requires_tool_version():
    with pytest.raises(ValidationError):
        _job(capture_mode="local_mcp")
    # 带工具版本则通过
    j = _job(capture_mode="local_cli", source_tool="boss-agent-cli", source_tool_version="1.0")
    assert j.source_tool == "boss-agent-cli"


def test_stage_closed():
    with pytest.raises(ValidationError):
        M.ApplicationEvent(job_id="j", source="boss", recorded_at="2026-12-06T00:00:01Z", stage="apply", occurred_at="x", evidence="e",
                           evidence_hash="a" * 64)
    assert M.ApplicationEvent(job_id="j", source="boss", recorded_at="2026-12-06T00:00:01Z", stage="applied", occurred_at="x",
                              evidence="e", evidence_hash="a" * 64).stage == "applied"


def test_source_spec_requires_legal_basis():
    with pytest.raises(ValidationError):
        M.SourceSpec(source="boss", mode="manual_paste", operator="system", status="available",
                     auth="none", legal_basis="")


def test_stage_set_matches_spec():
    # Spec delta § "投递事件只追加、不代投": viewed/applied/screening/interview/offer/rejected/withdrawn
    spec_stages = {"viewed", "applied", "screening", "interview", "offer", "rejected", "withdrawn"}
    assert set(M.STAGES) == spec_stages
    # All 7 accepted
    for s in spec_stages:
        ev = M.ApplicationEvent(job_id="j", source="boss", recorded_at="2026-12-06T00:00:01Z", stage=s, occurred_at="x", evidence="e", evidence_hash="a"*64)
        assert ev.stage == s
    # Old wrong values rejected
    for s in ("discovered", "accepted"):
        with pytest.raises(ValidationError):
            M.ApplicationEvent(job_id="j", source="boss", recorded_at="2026-12-06T00:00:01Z", stage=s, occurred_at="x", evidence="e", evidence_hash="a"*64)