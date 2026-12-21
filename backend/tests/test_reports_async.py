"""月报:generate 立即返回 job_id → ai_jobs 后台生成 → 轮询作业 → 取报告。"""
import time

import pytest


def _seed_minimum_record(app, uid, period="2025-04"):
    from db import get_db
    with app.app_context():
        db = get_db()
        db.execute(
            "INSERT INTO records (user_id, category, amount, date) VALUES (?, ?, ?, ?)",
            (uid, "餐饮", 12.5, f"{period}-15"),
        )
        db.execute(
            "INSERT INTO categories (user_id, name, type) VALUES (?, ?, ?)",
            (uid, "餐饮", "支出"),
        )
        db.commit()


@pytest.fixture
def patched_llm(monkeypatch):
    """把 call_llm_monthly_report 替换为快速返回，避免真打外部 LLM。"""
    import services.reports as reports_mod

    def _fake(insights, llm=None):
        time.sleep(0.05)
        return f"# {insights['period']} 月度报告\n\n## 概览\n本月净结余 ¥0。"

    # 覆盖 services.llm 中的引用（通过 service.reports 的 import 链替换为快速路径）
    import services.llm as llm_mod
    monkeypatch.setattr(llm_mod, "call_llm_monthly_report", _fake)
    return _fake


def test_generate_no_data_returns_done_immediately(auth_client, app):
    """该月无任何数据时直接落库为 done，不走 LLM 也不需要轮询。"""
    with auth_client.session_transaction() as s:
        uid = s["user_id"]

    r = auth_client.post("/api/reports/generate?month=2099-12", json={})
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "done"
    assert "无任何记录" in body["content"]


def _wait_job(client, job_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/ai-jobs/{job_id}").get_json()
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("作业没在时限内结束")


def test_generate_async_then_poll_to_done(auth_client, app, patched_llm):
    with auth_client.session_transaction() as s:
        uid = s["user_id"]
    _seed_minimum_record(app, uid, "2025-04")

    body = auth_client.post("/api/reports/generate?month=2025-04", json={}).get_json()
    assert body["period"] == "2025-04" and body["status"] == "pending"
    job = _wait_job(auth_client, body["job_id"])
    assert job["status"] == "done" and job["kind"] == "monthly_report"

    detail = auth_client.get("/api/reports/2025-04")
    assert detail.status_code == 200
    assert "月度报告" in detail.get_json()["content"]


def test_same_month_reuses_running_job(auth_client, app, monkeypatch):
    """同一个月在生成时再点一次,复用那个作业,不重复打 LLM。"""
    import services.llm as llm_mod
    calls = []

    def slow(insights, llm=None):
        calls.append(1)
        time.sleep(0.3)
        return "# 报告"

    monkeypatch.setattr(llm_mod, "call_llm_monthly_report", slow)
    with auth_client.session_transaction() as s:
        uid = s["user_id"]
    _seed_minimum_record(app, uid, "2025-05")
    a = auth_client.post("/api/reports/generate?month=2025-05", json={}).get_json()["job_id"]
    b = auth_client.post("/api/reports/generate?month=2025-05", json={}).get_json()["job_id"]
    assert a == b
    _wait_job(auth_client, a)
    assert calls == [1]


def test_llm_failure_fails_the_job_and_stores_nothing(auth_client, app, monkeypatch):
    """以前失败文案以 "# 月度报告" 开头,躲过了检查,被当成报告存了下来。"""
    monkeypatch.setattr("services.llm._call_llm",
                        lambda *a, **kw: {"error": {"message": "请求超时（300s）"}})
    with auth_client.session_transaction() as s:
        uid = s["user_id"]
    _seed_minimum_record(app, uid, "2025-06")
    job_id = auth_client.post("/api/reports/generate?month=2025-06", json={}).get_json()["job_id"]
    job = _wait_job(auth_client, job_id)
    assert job["status"] == "failed" and "请求超时" in job["error"]
    assert auth_client.get("/api/reports/2025-06").status_code == 404
