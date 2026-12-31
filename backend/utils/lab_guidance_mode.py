"""实验指导双模式的纯函数规则，供接口与单元测试共用。"""


def normalize_guidance_mode(guidance_mode: str) -> str:
    """将前端模式值收敛为 guided/direct，未知值安全回退到引导模式。"""
    return "direct" if (guidance_mode or "").strip().lower() == "direct" else "guided"


def mode_requirements(guidance_mode: str) -> str:
    """生成明确且可测试的模型交互约束。"""
    if normalize_guidance_mode(guidance_mode) == "direct":
        return (
            "当前是【问答模式】。直接、完整地回答本轮问题。若学生问如何完成实验，"
            "可以一次给出完整的有序步骤；若学生问错误，完整列出所有能从文件确认的错误和修复方法。"
        )
    return (
        "当前是【引导模式】。像实验助教在旁边带做：先判断学生当前进度，然后每轮只给一个可执行的当前步骤，"
        "附该步骤所需命令和验证方法，最后请学生完成后反馈结果；不要提前给出后续全部步骤。"
        "steps 数组最多包含 1 项，命令数组也只包含当前步骤需要的命令。"
    )


def apply_mode_constraints(guidance: dict, guidance_mode: str, platform: str) -> dict:
    """对模型结构化输出做确定性收口，避免模式提示偶发失效。"""
    result = dict(guidance or {})
    result.setdefault("answer", "")
    result.setdefault("steps", [])
    result.setdefault("cisco_commands", [])
    result.setdefault("huawei_commands", [])
    result.setdefault("verification", "")
    result.setdefault("corrections", [])
    if normalize_guidance_mode(guidance_mode) == "guided":
        result["steps"] = result["steps"][:1]
    if platform == "pt":
        result["huawei_commands"] = []
    else:
        result["cisco_commands"] = []
    return result
