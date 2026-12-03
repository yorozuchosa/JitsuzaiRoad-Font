"""デバッグ画像・一覧画像用の共通描画ヘルパー（日本語キャプション対応）。"""
from __future__ import annotations

import io
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from common import load_config, rpath


@lru_cache(maxsize=8)
def _font(size: int):
    path = rpath(load_config()["templates"]["fonts"][0])
    return ImageFont.truetype(io.BytesIO(path.read_bytes()), size)


def caption(img: np.ndarray, lines: list[str], size: int = 15) -> np.ndarray:
    """BGR 画像の下に日本語テキストの行を付ける。"""
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    h = (size + 4) * len(lines) + 6
    out = Image.new("RGB", (pil.width, pil.height + h), (255, 255, 255))
    out.paste(pil, (0, 0))
    d = ImageDraw.Draw(out)
    for i, t in enumerate(lines):
        d.text((4, pil.height + 3 + i * (size + 4)), t, font=_font(size), fill=(20, 20, 20))
    return cv2.cvtColor(np.asarray(out), cv2.COLOR_RGB2BGR)


def grid(cells: list[np.ndarray], cols: int, gap: int = 6) -> np.ndarray:
    h = max(c.shape[0] for c in cells)
    w = max(c.shape[1] for c in cells)
    rows = (len(cells) + cols - 1) // cols
    sheet = np.full((rows * (h + gap), cols * (w + gap), 3), 255, np.uint8)
    for i, c in enumerate(cells):
        r, q = divmod(i, cols)
        sheet[r * (h + gap):r * (h + gap) + c.shape[0], q * (w + gap):q * (w + gap) + c.shape[1]] = c
    return sheet
