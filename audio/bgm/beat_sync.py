"""按 BGM 节拍调整剪辑切点"""
from __future__ import annotations


def snap_to_beat(time: float, beats: list[float], tolerance: float = 0.3) -> float:
    """把时间点贴到最近的拍点（tolerance 内）"""
    if not beats:
        return time
    closest = min(beats, key=lambda b: abs(b - time))
    if abs(closest - time) <= tolerance:
        return closest
    return time
