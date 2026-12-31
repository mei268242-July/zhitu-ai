from utils.lab_guidance_mode import (
    apply_mode_constraints,
    mode_requirements,
    normalize_guidance_mode,
)


def test_mode_normalization_is_safe():
    assert normalize_guidance_mode("direct") == "direct"
    assert normalize_guidance_mode(" DIRECT ") == "direct"
    assert normalize_guidance_mode("guided") == "guided"
    assert normalize_guidance_mode("unknown") == "guided"
    assert normalize_guidance_mode("") == "guided"


def test_guided_mode_only_exposes_current_step():
    rules = mode_requirements("guided")
    assert "每轮只给一个" in rules
    assert "steps 数组最多包含 1 项" in rules
    assert "反馈结果" in rules


def test_direct_mode_requests_complete_answer():
    rules = mode_requirements("direct")
    assert "问答模式" in rules
    assert "直接、完整" in rules
    assert "完整列出" in rules


def test_guided_output_keeps_only_current_step_and_platform():
    result = apply_mode_constraints({
        "answer": "分析完成",
        "steps": ["配置地址", "配置路由"],
        "cisco_commands": ["conf t", "ip route ..."],
        "huawei_commands": ["system-view"],
    }, "guided", "pt")
    assert result["steps"] == ["配置地址"]
    assert result["cisco_commands"] == ["conf t", "ip route ..."]
    assert result["huawei_commands"] == []
