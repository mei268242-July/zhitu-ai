import qwen_client


def test_direct_answer_strategy_selects_structure_by_question_type():
    assert "概念或事实" in qwen_client._direct_answer_strategy("什么是 ARP？")
    assert "机制或关系" in qwen_client._direct_answer_strategy("PCM 体制和 E1 标准有什么联系？")
    comparison = qwen_client._direct_answer_strategy("TCP 和 UDP 有什么区别？")
    assert "明确对比题" in comparison
    assert "必须紧接一个" in comparison
    assert "Markdown 表格" in comparison
    assert "操作或排错" in qwen_client._direct_answer_strategy("DNS 解析失败怎么排查？")
    assert "系统概览" in qwen_client._direct_answer_strategy("多级 DNS 体系由哪些部分组成？")


def test_direct_prompt_requires_adaptive_not_template_driven_structure():
    prompt = qwen_client.DIRECT_SYSTEM_PROMPT
    assert "不要套固定模板" in prompt
    assert "简单问题不强行分节" in prompt
    assert "吸收实验讲解的优点，但不照搬" in prompt
    assert "必须使用紧凑的 Markdown 对比表" in prompt