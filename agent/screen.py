"""Windows DPI-aware screen capture, coordinate grid overlay, and debug annotations."""

from __future__ import annotations

import base64
import ctypes
import io
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont


def enable_windows_dpi_awareness() -> None:
    """Make the process Per-Monitor DPI aware on Windows so screen & click coords match."""
    if platform.system() != "Windows":
        return
    try:
        # Windows 8.1+ Per-Monitor DPI Aware (2)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()  # type: ignore[attr-defined]
        except Exception:
            pass


@dataclass
class ScreenFrame:
    """Captured screenshot together with screen geometry and encoded payload."""

    image: Image.Image
    screen_width: int
    screen_height: int
    monitor_left: int = 0
    monitor_top: int = 0
    image_bytes: bytes = b""
    mime_type: str = "image/png"

    @property
    def base64_data(self) -> str:
        return base64.b64encode(self.image_bytes).decode("utf-8")


def draw_coordinate_grid(image: Image.Image, step: int = 100) -> Image.Image:
    """Draw a subtle 0-1000 normalized coordinate grid to help general VLMs aim accurately."""
    overlay = image.convert("RGBA")
    draw = ImageDraw.Draw(overlay)
    width, height = overlay.size

    line_color = (255, 64, 64, 90)
    label_bg = (0, 0, 0, 150)
    label_fg = (255, 255, 120, 230)

    try:
        font = ImageFont.load_default()
    except Exception:
        font = None

    for norm in range(step, 1000, step):
        x = int(round(norm / 1000.0 * width))
        y = int(round(norm / 1000.0 * height))

        draw.line([(x, 0), (x, height)], fill=line_color, width=1)
        draw.line([(0, y), (width, y)], fill=line_color, width=1)

        # Top X label
        draw.rectangle([x + 2, 2, x + 28, 15], fill=label_bg)
        draw.text((x + 4, 3), str(norm), fill=label_fg, font=font)

        # Left Y label
        draw.rectangle([2, y + 2, 28, y + 15], fill=label_bg)
        draw.text((4, y + 3), str(norm), fill=label_fg, font=font)

    return overlay.convert("RGB")


def annotate_action_point(
    image: Image.Image,
    pixel_x: int,
    pixel_y: int,
    screen_width: int,
    screen_height: int,
    label: str = "",
) -> Image.Image:
    """Save-ready copy of the screenshot with a crosshair marking where an action targeted."""
    annotated = image.copy().convert("RGB")
    draw = ImageDraw.Draw(annotated)
    img_w, img_h = annotated.size

    # Scale from full screen coordinates to resized image coordinates
    ix = int(round((pixel_x / max(1, screen_width)) * img_w))
    iy = int(round((pixel_y / max(1, screen_height)) * img_h))

    r = 16
    draw.ellipse([ix - r, iy - r, ix + r, iy + r], outline=(255, 0, 0), width=3)
    draw.line([(ix - r - 8, iy), (ix + r + 8, iy)], fill=(255, 0, 0), width=2)
    draw.line([(ix, iy - r - 8), (ix, iy + r + 8)], fill=(255, 0, 0), width=2)

    if label:
        tx = min(max(6, ix + 20), max(6, img_w - 220))
        ty = min(max(6, iy - 12), max(6, img_h - 24))
        draw.rectangle([tx - 3, ty - 2, tx + len(label) * 7 + 8, ty + 16], fill=(20, 20, 20))
        draw.text((tx + 2, ty), label, fill=(255, 255, 255))

    return annotated


def encode_image(
    image: Image.Image,
    max_width: int = 1280,
    image_format: Literal["png", "jpeg"] = "png",
    jpeg_quality: int = 85,
) -> tuple[Image.Image, bytes, str]:
    """Resize if wider than max_width and encode to PNG or JPEG bytes."""
    work = image.convert("RGB")
    if max_width > 0 and work.width > max_width:
        ratio = max_width / float(work.width)
        new_height = max(1, int(round(work.height * ratio)))
        work = work.resize((max_width, new_height), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    if image_format == "jpeg":
        work.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
        mime = "image/jpeg"
    else:
        work.save(buf, format="PNG", optimize=True)
        mime = "image/png"
    return work, buf.getvalue(), mime


class ScreenCapturer:
    """Cross-platform (Windows-optimized) screen capturer powered by mss."""

    def __init__(
        self,
        monitor_index: int = 1,
        max_image_width: int = 1280,
        image_format: Literal["png", "jpeg"] = "png",
        jpeg_quality: int = 85,
        draw_grid: bool = False,
    ) -> None:
        enable_windows_dpi_awareness()
        self.monitor_index = monitor_index
        self.max_image_width = max_image_width
        self.image_format = image_format
        self.jpeg_quality = jpeg_quality
        self.draw_grid = draw_grid

    def capture(self) -> ScreenFrame:
        """Capture the configured monitor and return a ScreenFrame."""
        import mss

        with mss.mss() as sct:
            monitors = sct.monitors
            idx = self.monitor_index
            if idx < 0 or idx >= len(monitors):
                idx = 1 if len(monitors) > 1 else 0
            mon = monitors[idx]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        screen_w, screen_h = img.size
        work_img = img
        if self.draw_grid:
            work_img = draw_coordinate_grid(work_img)

        resized_img, img_bytes, mime = encode_image(
            work_img,
            max_width=self.max_image_width,
            image_format=self.image_format,
            jpeg_quality=self.jpeg_quality,
        )

        return ScreenFrame(
            image=resized_img,
            screen_width=screen_w,
            screen_height=screen_h,
            monitor_left=int(mon.get("left", 0)),
            monitor_top=int(mon.get("top", 0)),
            image_bytes=img_bytes,
            mime_type=mime,
        )


def save_frame(frame: ScreenFrame, path: Path, target_pixel: tuple[int, int] | None = None, label: str = "") -> None:
    """Save a screenshot (optionally annotated with click crosshair) to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = frame.image
    if target_pixel is not None:
        img = annotate_action_point(
            img,
            pixel_x=target_pixel[0] - frame.monitor_left,
            pixel_y=target_pixel[1] - frame.monitor_top,
            screen_width=frame.screen_width,
            screen_height=frame.screen_height,
            label=label,
        )
    img.save(path)
