"""tools/eval_chat.py 本身别坏掉:用假模型跑两个用例,确认种数据、调工具、判分这条链是通的。
(真实效果要拿真模型手动跑,这里只管脚本能用。)"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from tests.test_llm_stream import Scripted  # noqa: E402


def _script(messages, has_tools):
    user = [m for m in messages if m["role"] == "user"][-1]["content"]
    tool_results = [m for m in messages if m["role"] == "tool"]
    if "哈喽" in user:
        return {"text": "哈喽～今天想记点什么？"}
    if not tool_results:
        return {"calls": [("analyze_spend", {})]}
    data = json.loads(tool_results[-1]["content"])
    return {"text": f"本月一共花了 {data['spend_total']:.0f} 元。"}


def test_eval_script_runs_cases_with_fake_model(monkeypatch, tmp_path, capsys):
    import eval_chat
    # main() 会改这几个环境变量;先用 monkeypatch 占住,测试完还原
    monkeypatch.setenv("DB_FILE", str(tmp_path / "x.db"))
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake")
    fake = Scripted(_script)
    monkeypatch.setattr("services.llm_providers.resolve", lambda name: fake)

    import services.assistant as assistant
    real = assistant.run_agent
    code = eval_chat.main(["-k", "闲聊", "-k", "本月总额", "-v"])
    out = capsys.readouterr().out

    assert assistant.run_agent is real                 # 跑完把包装撤掉
    assert "✅ 闲聊" in out and "✅ 本月总额" in out, out
    assert "🔧 analyze_spend" in out
    assert code == 0
