"""视觉/品牌一致性检查"""
from __future__ import annotations

from core.state import PipiState, Storyboard


def check_consistency(state: PipiState) -> dict:
    issues = []
    sb = state.storyboard
    if not sb:
        return {"score": 0.0, "issues": ["no storyboard"]}

    # 1. 横竖屏一致
    if sb.aspect != state.target_aspect:
        issues.append(f"分镜横竖屏 ({sb.aspect}) 与目标 ({state.target_aspect}) 不符")

    # 2. 分辨率
    expected_w, expected_h = state.config.get("output", {}).get(
        "default_resolution", {}
    ).get(state.target_aspect, [1080, 1920])
    if list(sb.resolution) != [expected_w, expected_h]:
        issues.append(f"分辨率 {sb.resolution} 与期望 ({expected_w}, {expected_h}) 不符")

    # 3. shot 长度合理性
    too_long = [s for s in sb.shots if s.duration > 12]
    if too_long:
        issues.append(f"{len(too_long)} 个 shot 时长 > 12s")

    score = max(0.0, 1.0 - 0.2 * len(issues))
    return {"score": round(score, 3), "issues": issues}
