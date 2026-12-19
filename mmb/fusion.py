"""剪点光流融合：用 opencv 在两段之间补几帧过渡，抹平硬切时的背景跳动。

做法：取前一段的末帧与后一段的首帧，算稠密光流（Farneback），按时间比例把两帧各自向对方 warped，
再加权混合，生成中间帧。两段各让出几帧给过渡，过渡帧数等于让出的总数，所以成片时长不变、声音不变。

只用 opencv（`opencv-python-headless`）与它带的 numpy；没装就返回不可用，剪辑那边自动退回硬切。
本模块只读两帧 PNG、写过渡帧。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any


class FusionError(Exception):
    """光流融合做不下去。消息是给会员和 agent 看的中文。"""


def available() -> bool:
    """这台机器装没装 opencv。没装就退回硬切，不挡住出片。"""
    try:
        return importlib.util.find_spec("cv2") is not None
    except (ImportError, ValueError):
        return False


def _read_frame(path: Path) -> Any:
    """读一张 PNG。不用 cv2.imread：Windows 上它认不了中文路径，会悄悄返回 None（会员看到的就是「没做成」）。"""
    import cv2
    import numpy as np

    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except (OSError, cv2.error):
        return None


def _write_frame(path: Path, frame: Any) -> bool:
    """写一张 PNG（同理绕开 cv2.imwrite）。写不成返回 False。"""
    import cv2

    try:
        ok, encoded = cv2.imencode(path.suffix or ".png", frame)
        if not ok:
            return False
        encoded.tofile(str(path))
    except (OSError, cv2.error):
        return False
    return True


def bridge(first: Path, last: Path, out_dir: Path, count: int = 8) -> list[Path]:
    """从前一帧到后一帧生成 count 张过渡帧（PNG），返回路径列表。"""
    import cv2
    import numpy as np

    a = _read_frame(first)
    b = _read_frame(last)
    if a is None or b is None:
        raise FusionError(f"过渡帧取不到：{first.name} 或 {last.name} 读不出来。")
    if a.shape != b.shape:
        raise FusionError(f"前后两帧尺寸不一样（{a.shape[:2]} 与 {b.shape[:2]}），这次不做光流融合。")
    gray_a = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    gray_b = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    # opencv 各版本自带的类型桩对 calcOpticalFlowFarneback 的重载判定不一致（4.x 判得过、
    # 5.x 报 call-overload），写死 # type: ignore 会在其中一种环境里变成 unused-ignore；
    # 取成 Any 再调，两种环境都稳。
    calc_flow: Any = cv2.calcOpticalFlowFarneback
    flow = calc_flow(gray_a, gray_b, None, 0.5, 3, 21, 3, 5, 1.2, 0)
    height, width = flow.shape[:2]
    grid_x, grid_y = np.meshgrid(
        np.arange(width, dtype=np.float32),
        np.arange(height, dtype=np.float32),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    frames: list[Path] = []
    for index in range(count):
        ratio = (index + 1) / (count + 1)
        warped_a = cv2.remap(
            a,
            grid_x + flow[..., 0] * ratio,
            grid_y + flow[..., 1] * ratio,
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        warped_b = cv2.remap(
            b,
            grid_x - flow[..., 0] * (1 - ratio),
            grid_y - flow[..., 1] * (1 - ratio),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        frame = cv2.addWeighted(warped_a, 1 - ratio, warped_b, ratio, 0)
        path = out_dir / f"frame{index:03d}.png"
        if not _write_frame(path, frame):
            raise FusionError(f"过渡帧写不进去：{path}。看看工程目录是不是有写入权限。")
        frames.append(path)
    return frames
