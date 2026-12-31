"""Public, evidence-based answer outline for the Q&A interface.

This is deliberately not model-private reasoning_content.
"""


def build_public_analysis_steps(question: str, references: list | None,
                                retrieval_method: str, direct: bool,
                                recalled_history: bool = False) -> list[str]:
    query = " ".join((question or "").split())[:100] or "本轮问题"
    steps = [f"问题定位：围绕「{query}」确定讲解范围，优先回应本轮提出的目标。"]

    names = []
    for ref in references or []:
        name = str(ref.get("name") or "").strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= 2:
            break
    if names:
        joined = "、".join(f"《{name}》" for name in names)
        steps.append(f"核对课程依据：本轮检索命中{joined}，回答将优先参考这些实际知识点。")
        detail = " ".join(str((references or [])[0].get("description") or "").split())[:140]
        if detail:
            steps.append(f"提炼关键内容：课程节点指出「{detail}」，据此确定讲解重点。")
    elif retrieval_method == "none":
        steps.append("核对课程依据：本轮课程检索未提供可引用节点；回答会说明一般知识与课程资料的边界。")
    else:
        steps.append("核对课程依据：本轮未找到直接匹配的课程节点；不猜测或编造知识图谱 ID。")

    if recalled_history:
        steps.append("对照相关旧问答：只取与本轮主题匹配的记录作补充，不延续旧引导进度。")
    if direct:
        steps.append("组织专业回答：先给结论，再解释关键概念、机制或表示方法，并补充示例与下一步方向。")
    else:
        steps.append("组织引导提示：聚焦一个可继续思考的切入点，允许你随时切换话题或选择直接讲解。")
    return steps