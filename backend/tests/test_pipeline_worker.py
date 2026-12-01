"""worker 默认作业幂等 upsert 测试：按源独立作业 + 旧合并作业停用。"""

from datetime import datetime, timezone

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import PipelineJob
from app.pipeline.worker import DEFAULT_JOBS, ensure_default_jobs
from app.routers.admin_pipeline import update_job
from app.schemas import PipelineJobUpdate

# 与 conftest 同一个 sqlite 文件（autouse fixture 负责建/删表）
engine = create_engine("sqlite:///./test.db", connect_args={"check_same_thread": False})
TestSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

NOW = datetime(2026, 10, 17, 10, 0, tzinfo=timezone.utc)

EXPECTED = {
    "collect.xhs_daily": (["xhs"], 25, "08:30"),
    "collect.weibo_daily": (["weibo"], 150, "09:00"),
    "collect.ctrip_daily": (["ctrip"], 150, "09:30"),
    "collect.visitbeijing_daily": (["visitbeijing"], 150, "10:00"),
}


def test_default_jobs_created_per_source():
    """默认作业按源独立：单源 blocked 冷却不拖垮其他源（缺陷 6）。"""
    with TestSession() as db:
        created = ensure_default_jobs(db, now=NOW)
        assert {j.name for j in created} == set(EXPECTED)
        assert len(DEFAULT_JOBS) == 4

        for name, (sources, budget, run_at) in EXPECTED.items():
            job = db.query(PipelineJob).filter(PipelineJob.name == name).one()
            assert job.type == "collect"
            assert job.policy["sources"] == sources
            assert job.policy["session_budget"] == budget
            assert job.policy["run_at"] == run_at
            assert job.enabled is True
            assert job.state == "active"
            assert job.next_run_at is not None


def test_legacy_others_daily_disabled_not_deleted():
    """已存在的旧合并作业 collect.others_daily 被停用（保留行与历史运行记录）。"""
    with TestSession() as db:
        legacy = PipelineJob(
            type="collect",
            name="collect.others_daily",
            policy={"sources": ["weibo", "ctrip", "visitbeijing"], "session_budget": 150, "run_at": "09:30"},
            enabled=True,
        )
        db.add(legacy)
        db.commit()

        ensure_default_jobs(db, now=NOW)

        legacy = db.query(PipelineJob).filter(PipelineJob.name == "collect.others_daily").one()
        assert legacy.enabled is False  # 停用不删行
        assert legacy.policy["sources"] == ["weibo", "ctrip", "visitbeijing"]  # 原参数不动
        # 新的按源独立作业照常创建
        assert db.query(PipelineJob).filter(PipelineJob.name == "collect.weibo_daily").count() == 1


def test_ensure_default_jobs_idempotent_and_no_overwrite():
    with TestSession() as db:
        ensure_default_jobs(db, now=NOW)
        # 模拟用户在后台改过参数
        xhs = db.query(PipelineJob).filter(PipelineJob.name == "collect.xhs_daily").one()
        xhs.policy = {**xhs.policy, "session_budget": 10}
        db.commit()

        created_again = ensure_default_jobs(db, now=NOW)
        assert created_again == []  # 第二次不产生新作业
        assert db.query(PipelineJob).count() == len(DEFAULT_JOBS)
        xhs = db.query(PipelineJob).filter(PipelineJob.name == "collect.xhs_daily").one()
        assert xhs.policy["session_budget"] == 10  # 用户改过的参数不被覆盖


@pytest.mark.parametrize("state,enabled", [("paused", False), ("cooldown", True)])
def test_renamed_default_keeps_pause_or_cooldown_after_restart(state, enabled):
    with TestSession() as db:
        ensure_default_jobs(db, now=NOW)
        job = db.query(PipelineJob).filter_by(name="collect.xhs_daily").one()
        job.state, job.enabled = state, enabled
        job.cooldown_until = NOW if state == "cooldown" else None
        job.consecutive_streaks = 2
        db.commit()
        original_id = job.id
        update_job(job.id, PipelineJobUpdate(name="我的小红书任务", session_budget=10), db=db)

        assert ensure_default_jobs(db, now=NOW) == []
        assert db.query(PipelineJob).count() == 4
        db.refresh(job)
        assert job.id == original_id
        assert job.name == "我的小红书任务"
        assert (job.state, job.enabled, job.consecutive_streaks) == (state, enabled, 2)
        assert job.policy["session_budget"] == 10


def test_unrelated_job_with_default_display_name_does_not_hide_source():
    with TestSession() as db:
        db.add(PipelineJob(type="process", name="collect.xhs_daily", policy={}))
        db.commit()
        created = ensure_default_jobs(db, now=NOW)
        assert len(created) == 4
        assert any(j.policy["sources"] == ["xhs"] for j in created)


def test_legacy_display_name_does_not_disable_current_single_source_job():
    with TestSession() as db:
        ensure_default_jobs(db, now=NOW)
        xhs = db.query(PipelineJob).filter_by(name="collect.xhs_daily").one()
        update_job(xhs.id, PipelineJobUpdate(name="collect.others_daily"), db=db)
        assert ensure_default_jobs(db, now=NOW) == []
        db.refresh(xhs)
        assert xhs.enabled is True
