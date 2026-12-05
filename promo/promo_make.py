"""把截图合成一支 1080p30 的宣传片，并用 ffmpeg 编码成 H.264 MP4。"""

from __future__ import annotations

import array
import glob
import math
import os
import subprocess
import sys
import wave

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

W, H, FPS = 1920, 1080, 30
BG = QColor("#12100e")
INK = QColor("#f2e9d8")
DIM = QColor("#a99c86")
ACCENT = QColor("#fe8019")

# QPixmap 需要先有 GUI 应用实例
from PySide6.QtGui import QGuiApplication

APP = QGuiApplication.instance() or QGuiApplication(sys.argv)

SHOT_DIR = ".cache/promo"
OUT_MP4 = "宣传片-快捷文件夹打开.mp4"

IMG_W, IMG_H = 1480, 843
IMG_X, IMG_Y = (W - IMG_W) // 2, 78


def load(name: str) -> QPixmap:
    pix = QPixmap(os.path.join(SHOT_DIR, name))
    return pix.scaled(
        IMG_W, IMG_H,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


HERO = load("hero.png")
SELECT = load("select.png")
DRAG = load("drag.png")
NORD = load("theme_nord.png")
PAPER = load("theme_paper.png")
Y2K = load("theme_y2k.png")


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - pow(1 - x, 3)


def draw_background(p: QPainter) -> None:
    p.fillRect(0, 0, W, H, BG)
    grad = QLinearGradient(0, 0, W, H)
    grad.setColorAt(0.0, QColor(30, 26, 22))
    grad.setColorAt(0.55, QColor(18, 16, 14))
    grad.setColorAt(1.0, QColor(14, 12, 10))
    p.fillRect(0, 0, W, H, grad)


def draw_shot(p: QPainter, pix: QPixmap, zoom: float = 1.0, offset: QPointF | None = None) -> tuple[float, float, float]:
    """画截图：圆角 + 阴影 + 轻微缩放。返回 (x, y, scale) 供叠加动效。"""
    width = IMG_W * zoom
    height = IMG_H * zoom
    x = IMG_X + (IMG_W - width) / 2
    y = IMG_Y + (IMG_H - height) / 2
    if offset is not None:
        x += offset.x()
        y += offset.y()

    # 阴影
    for spread, alpha in ((26, 26), (14, 34), (6, 44)):
        p.setBrush(QColor(0, 0, 0, alpha))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(x - spread, y - spread + 8, width + spread * 2, height + spread * 2), 24, 24)

    path = QPainterPath()
    path.addRoundedRect(QRectF(x, y, width, height), 14, 14)
    p.setClipPath(path)
    p.drawPixmap(QRectF(x, y, width, height), pix, QRectF(pix.rect()))
    p.setClipping(False)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 28), 1.4))
    p.drawRoundedRect(QRectF(x, y, width, height), 14, 14)
    return x, y, width / pix.width()


def draw_caption(p: QPainter, text: str, sub: str = "", progress: float = 1.0) -> None:
    alpha = int(255 * ease(progress))
    y = 988
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), alpha))
    p.drawRoundedRect(QRectF(IMG_X, y - 16, 10, 32), 5, 5)

    font = QFont("Microsoft YaHei UI", 21)
    font.setWeight(QFont.Weight.DemiBold)
    p.setFont(font)
    p.setPen(QColor(INK.red(), INK.green(), INK.blue(), alpha))
    p.drawText(QRectF(IMG_X + 26, y - 26, 1100, 42), Qt.AlignmentFlag.AlignVCenter, text)

    if sub:
        font2 = QFont("Microsoft YaHei UI", 14)
        p.setFont(font2)
        p.setPen(QColor(DIM.red(), DIM.green(), DIM.blue(), alpha))
        p.drawText(QRectF(IMG_X + 26, y + 12, 1200, 34), Qt.AlignmentFlag.AlignVCenter, sub)


def scene_title(t: float, duration: float) -> QImage:
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_background(p)

    k = ease(t / 0.8)
    fade = ease((duration - t) / 0.4) if t > duration - 0.4 else 1.0

    title_font = QFont("Microsoft YaHei UI", 62)
    title_font.setWeight(QFont.Weight.Black)
    p.setFont(title_font)
    p.setPen(QColor(INK.red(), INK.green(), INK.blue(), int(255 * k * fade)))
    p.drawText(QRectF(0, 380, W, 120), Qt.AlignmentFlag.AlignCenter, "快捷文件夹打开")

    # 主色横线
    line_w = 520 * k
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), int(255 * fade)))
    p.drawRoundedRect(QRectF((W - line_w) / 2, 530, line_w, 5), 3, 3)

    sub_font = QFont("Microsoft YaHei UI", 24)
    p.setFont(sub_font)
    p.setPen(QColor(DIM.red(), DIM.green(), DIM.blue(), int(255 * ease((t - 0.4) / 0.7) * fade)))
    p.drawText(QRectF(0, 566, W, 60), Qt.AlignmentFlag.AlignCenter, "一个窗口，同时看多个文件夹")

    tip_font = QFont("Microsoft YaHei UI", 15)
    p.setFont(tip_font)
    p.setPen(QColor(140, 128, 112, int(255 * ease((t - 1.0) / 0.7) * fade)))
    p.drawText(
        QRectF(0, 660, W, 40),
        Qt.AlignmentFlag.AlignCenter,
        "Windows · 免安装 · 开源免费",
    )
    p.end()
    return img


def scene_hero(t: float, duration: float) -> QImage:
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    draw_background(p)
    zoom = 1.0 + 0.045 * (t / duration)
    draw_shot(p, HERO, zoom)
    draw_caption(
        p,
        "多文件夹并排，一眼看全",
        "每个卡片独立导航、筛选、排序；双击文件用默认程序打开",
        t / 0.6,
    )
    p.end()
    return img


def scene_select(t: float, duration: float) -> QImage:
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    draw_background(p)
    x, y, scale = draw_shot(p, SELECT, 1.0 + 0.02 * (t / duration))

    # 框选动画：从第一行拖到第五行
    if 0.6 < t < 2.6:
        k = ease((t - 0.6) / 1.1)
        top = y + 150 * scale
        left = x + 30 * scale
        width = 300 * scale
        height = (34 + 200 * k) * scale
        p.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 40))
        p.setPen(QPen(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 190), 2))
        p.drawRect(QRectF(left, top, width, height))

    draw_caption(
        p,
        "左键框选，多选后直接拖",
        "Shift 连选 / Ctrl 加选 / Ctrl+A 全选；在已选中的行上按住即可整片拖走",
        t / 0.6,
    )
    p.end()
    return img


def scene_drag(t: float, duration: float) -> QImage:
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    draw_background(p)
    x, y, scale = draw_shot(p, DRAG, 1.0 + 0.02 * (t / duration))

    # 拖影：从左侧卡片移到右侧卡片
    if 0.5 < t < 3.4:
        k = ease((t - 0.5) / 1.6)
        start = QPointF(x + 200 * scale, y + 250 * scale)
        end = QPointF(x + IMG_W * 0.62, y + 250 * scale)
        pos = QPointF(start.x() + (end.x() - start.x()) * k, start.y() + math.sin(k * math.pi) * -26)

        label = "3 个文件"
        font = QFont("Microsoft YaHei UI", 13)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        width = 118
        height = 40
        p.setBrush(QColor(40, 34, 28, 225))
        p.setPen(QPen(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 210), 1.6))
        p.drawRoundedRect(QRectF(pos.x() - width / 2, pos.y() - height / 2, width, height), 9, 9)
        p.setPen(INK)
        p.drawText(
            QRectF(pos.x() - width / 2, pos.y() - height / 2, width, height),
            Qt.AlignmentFlag.AlignCenter,
            label,
        )

        if k > 0.92:  # 目标卡片高亮
            glow = QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 120)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(glow, 3))
            p.drawRoundedRect(
                QRectF(x + IMG_W * 0.40, y + 40 * scale, IMG_W * 0.58, IMG_H - 80 * scale),
                10,
                10,
            )

    draw_caption(
        p,
        "拖到另一张卡片 = 复制",
        "按住 Shift 拖动 = 移动；拖回原目录自动忽略，不会生成重复副本",
        t / 0.6,
    )
    p.end()
    return img


THEME_SHOTS = [HERO, NORD, PAPER, Y2K]


def scene_themes(t: float, duration: float) -> QImage:
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    draw_background(p)

    slot = duration / len(THEME_SHOTS)
    index = min(int(t / slot), len(THEME_SHOTS) - 1)
    local = t - index * slot
    blend = min(1.0, local / 0.55) if index > 0 else 1.0

    if index > 0 and blend < 1.0:
        p.setOpacity(1.0 - blend)
        draw_shot(p, THEME_SHOTS[index - 1], 1.03)
        p.setOpacity(blend)
    draw_shot(p, THEME_SHOTS[index], 1.0 + 0.02 * (local / slot))
    p.setOpacity(1.0)

    names = ["暖木 · 经典", "Nord 北极", "纸白 · 漫画分格", "复古 · Y2K"]
    draw_caption(
        p,
        "310 套配色 × 10 种形态",
        f"当前：{names[index]}　·　设置 → 外观，选中即时生效",
        min(1.0, local / 0.5),
    )
    p.end()
    return img


def scene_end(t: float, duration: float) -> QImage:
    img = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_background(p)

    k = ease(t / 0.7)
    title_font = QFont("Microsoft YaHei UI", 46)
    title_font.setWeight(QFont.Weight.Black)
    p.setFont(title_font)
    p.setPen(QColor(INK.red(), INK.green(), INK.blue(), int(255 * k)))
    p.drawText(QRectF(0, 400, W, 90), Qt.AlignmentFlag.AlignCenter, "开源免费 · 双击即用")

    font = QFont("Microsoft YaHei UI", 22)
    p.setFont(font)
    p.setPen(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), int(255 * ease((t - 0.4) / 0.6))))
    p.drawText(
        QRectF(0, 500, W, 60),
        Qt.AlignmentFlag.AlignCenter,
        "github.com/1099072409/quick-folder-opener",
    )

    font2 = QFont("Microsoft YaHei UI", 15)
    p.setFont(font2)
    p.setPen(QColor(DIM.red(), DIM.green(), DIM.blue(), int(255 * ease((t - 0.8) / 0.6))))
    p.drawText(
        QRectF(0, 566, W, 40),
        Qt.AlignmentFlag.AlignCenter,
        "解压后双击「打开文件夹组.cmd」；支持开机自启、备份恢复、多屏",
    )
    p.end()
    return img


SCENES = [
    (0.0, 3.4, scene_title),
    (3.4, 11.4, scene_hero),
    (11.4, 19.4, scene_select),
    (19.4, 27.0, scene_drag),
    (27.0, 37.0, scene_themes),
    (37.0, 42.5, scene_end),
]
TOTAL = SCENES[-1][1]
FADE = 0.5


def render(t: float) -> QImage:
    for index, (start, end, fn) in enumerate(SCENES):
        if start <= t < end:
            frame = fn(t - start, end - start)
            # 与上一场景交叉淡化
            if index > 0 and t - start < FADE:
                prev_start, prev_end, prev_fn = SCENES[index - 1]
                prev = prev_fn(prev_end - prev_start - 0.001, prev_end - prev_start)
                mix = (t - start) / FADE
                canvas = QImage(W, H, QImage.Format.Format_RGB32)
                painter = QPainter(canvas)
                painter.setOpacity(1.0 - mix)
                painter.drawImage(0, 0, prev)
                painter.setOpacity(mix)
                painter.drawImage(0, 0, frame)
                painter.end()
                return canvas
            return frame
    return SCENES[-1][2](SCENES[-1][1] - SCENES[-1][0] - 0.001, SCENES[-1][1] - SCENES[-1][0])


def make_audio(path: str, seconds: float, rate: int = 44100) -> None:
    """一段很轻的环境垫音（Am-F-G-C），纯标准库合成，音量压得很低。"""
    total = int(seconds * rate)
    chords = [
        (220.00, 261.63, 329.63),  # Am
        (174.61, 220.00, 261.63),  # F
        (196.00, 246.94, 293.66),  # G
        (261.63, 329.63, 392.00),  # C
    ]
    seg = seconds / len(chords)
    samples = [0.0] * total
    fade_in = 1.2
    fade_out_start = seconds - 1.4

    for index in range(total):
        time_s = index / rate
        slot = min(int(time_s / seg), len(chords) - 1)
        local = time_s - slot * seg
        env = min(1.0, local / 1.6) * min(1.0, (seg * 1.2 - local) / 1.0)
        env = max(0.0, min(1.0, env))
        if time_s < fade_in:
            env *= time_s / fade_in
        if time_s > fade_out_start:
            env *= max(0.0, (seconds - time_s) / (seconds - fade_out_start))
        value = 0.0
        for freq in chords[slot]:
            value += 0.16 * math.sin(2 * math.pi * freq * time_s)
            value += 0.05 * math.sin(2 * math.pi * freq * 2.005 * time_s)
        samples[index] = value * env

    peak = max(1e-9, max(abs(v) for v in samples))
    scale = 0.35 / peak
    pcm = array.array("h")
    for value in samples:
        left = int(max(-1.0, min(1.0, value * scale)) * 32767)
        right = int(left * 0.97)
        pcm.append(left)
        pcm.append(right)
    with wave.open(path, "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())


def find_ffmpeg() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pattern = (
            r"C://Users//10990//.workbuddy-ai//binaries//python//envs//default"
            r"\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg*.exe"
        )
        hits = glob.glob(pattern)
        if hits:
            return hits[0]
        raise


def main() -> int:
    ffmpeg = find_ffmpeg()
    audio = ".cache/promo_audio.wav"
    make_audio(audio, TOTAL)

    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", audio,
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "160k", "-shortest",
        OUT_MP4,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE)

    frames = int(TOTAL * FPS)
    for index in range(frames):
        img = render(index / FPS)
        img = img.convertToFormat(QImage.Format.Format_RGB888)
        ptr = img.constBits()
        data = bytes(ptr[: img.sizeInBytes()])
        # Qt 每行有 4 字节对齐，按行裁掉 padding
        stride = img.bytesPerLine()
        if stride != W * 3:
            rows = [data[r * stride : r * stride + W * 3] for r in range(H)]
            data = b"".join(rows)
        proc.stdin.write(data)
        if index % 90 == 0:
            print(f"  {index}/{frames} frames", flush=True)

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", "ignore")
    code = proc.wait()
    if code != 0:
        print(err[-2000:], file=sys.stderr)
        return code
    size = os.path.getsize(OUT_MP4)
    print(f"done: {OUT_MP4}  {size/1024/1024:.1f} MB  {TOTAL:.1f}s  {W}x{H}@{FPS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
