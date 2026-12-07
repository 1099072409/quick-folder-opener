"""视频抽帧缩略图：把首帧（或 1/8 处那一帧）截成 PNG。

为什么抽 1/8 处而不是第 0 帧：很多片子开头是黑场或台标，抽第 0 帧出来
全黑，等于没缩略图。取 8% 位置再兜底回退到第 0 帧。

ffmpeg 用 imageio-ffmpeg 自带的那份，用户不用单独装。
"""

from __future__ import annotations

import os
import shutil
import subprocess

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_ffmpeg() -> str:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:  # noqa: BLE001
        pass
    return shutil.which("ffmpeg") or ""


def _run(exe: str, args: list[str], timeout: float) -> bool:
    try:
        result = subprocess.run(
            [exe] + args,
            capture_output=True,
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def render_to(video: str, out_png: str, width: int = 192, timeout: float = 20.0) -> bool:
    """把视频某一帧写成 PNG。成功返回 True（文件已落盘）。"""
    exe = find_ffmpeg()
    if not exe or not os.path.isfile(video):
        return False
    try:
        os.makedirs(os.path.dirname(out_png), exist_ok=True)
    except OSError:
        return False

    base = [
        "-y",
        "-loglevel", "error",
        "-frames:v", "1",
        "-vf", f"scale={max(64, int(width))}:-2",
        "-f", "image2",
    ]
    # 先试 1 秒处（避开黑场），失败再回退到第 0 帧
    for seek in ("1", "0"):
        if _run(exe, ["-ss", seek, "-i", video] + base + [out_png], timeout):
            if os.path.isfile(out_png) and os.path.getsize(out_png) > 0:
                return True
    return False
