"""Phase 1: ひらがなの 3値スコアテンプレートを生成する。

道路は「線」なので、フォントの輪郭ではなく中心線（スケルトン）を手本にする。
  1. 基準フォントで各文字を高解像度に描画し、枠の glyph_fill_ratio に収まるよう配置
  2. スケルトン化し、角にできる短いヒゲを除去
  3. スケルトン点群（枠座標 0〜1）を保存 … 05 の精密評価・07 のフォント化で再利用
  4. 点群を回転 → 目的サイズに描画 → 距離変換で 3値化
       +w_pos : 線から stroke/2 以内（道路があるべき）
        0     : その外側 dont_care 帯（位置ズレの許容）
       -w_neg : それ以外（道路があってはいけない）
     正領域の合計 = 1。負領域は negative_norm に従う。
     道路マスク（0/1）との相関がそのままスコアになる。

回転の定義: angle_deg は「地図（北が上）の上で文字が反時計回りに何度回っているか」。

出力: data/templates/<font>.npz, <font>_skeleton.json, デバッグ画像
"""
from __future__ import annotations

import argparse
import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.morphology import skeletonize

from common import ROOT, Timer, debug_run_dir, get_logger, imwrite, load_config, rpath, write_json

log = get_logger("02_templates")

NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


# ---------------------------------------------------------------- グリフ → スケルトン
def render_glyph(font_bytes: bytes, ch: str, render_px: int, fill: float) -> np.ndarray:
    """文字を描画し、インク外接矩形を枠中央・長辺 = fill*render_px に合わせた二値画像を返す。"""
    font = ImageFont.truetype(io.BytesIO(font_bytes), render_px)
    canvas = Image.new("L", (render_px * 2, render_px * 2), 0)
    ImageDraw.Draw(canvas).text((render_px // 2, render_px // 2), ch, font=font, fill=255)
    ink = np.asarray(canvas) > 127
    ys, xs = np.nonzero(ink)
    if len(xs) == 0:
        raise ValueError(f"フォントに '{ch}' のグリフがありません")
    crop = ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    h, w = crop.shape
    s = fill * render_px / max(h, w)
    nh, nw = max(1, round(h * s)), max(1, round(w * s))
    crop = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA)
    out = np.zeros((render_px, render_px), np.uint8)
    y0, x0 = (render_px - nh) // 2, (render_px - nw) // 2
    out[y0:y0 + nh, x0:x0 + nw] = crop
    return out > 127


def neighbor_count(sk: np.ndarray) -> np.ndarray:
    k = np.ones((3, 3), np.float32)
    k[1, 1] = 0
    return cv2.filter2D(sk.astype(np.float32), -1, k, borderType=cv2.BORDER_CONSTANT).astype(np.int32) * sk


def prune_spurs(sk: np.ndarray, min_len: int) -> np.ndarray:
    """分岐点から伸びる min_len 未満の枝（輪郭の角から生じるヒゲ）を除去。端点同士の独立線分は残す。"""
    sk = sk.copy()
    for _ in range(3):
        nb = neighbor_count(sk)
        ends = np.argwhere((nb == 1))
        removed = False
        for y, x in ends:
            path = [(y, x)]
            prev, cur = None, (y, x)
            hit_branch = False
            while len(path) <= min_len:
                nxt = [(cur[0] + dy, cur[1] + dx) for dy, dx in NB8
                       if 0 <= cur[0] + dy < sk.shape[0] and 0 <= cur[1] + dx < sk.shape[1]
                       and sk[cur[0] + dy, cur[1] + dx] and (cur[0] + dy, cur[1] + dx) != prev
                       and (cur[0] + dy, cur[1] + dx) not in path]
                if not nxt:
                    break  # 反対側も端点 → 独立線分
                if len(nxt) > 1 or nb[nxt[0]] >= 3:
                    hit_branch = True
                    break
                prev, cur = cur, nxt[0]
                path.append(cur)
            if hit_branch and len(path) < min_len:
                for p in path:
                    sk[p] = False
                removed = True
        if not removed:
            break
    return skeletonize(sk)


def glyph_skeleton(img: np.ndarray, prune_ratio: float):
    dist = cv2.distanceTransform(img.astype(np.uint8), cv2.DIST_L2, 5)
    sk = skeletonize(img)
    stroke_w = 2.0 * float(np.median(dist[sk])) if sk.any() else 0.0
    sk = prune_spurs(sk, max(2, int(round(stroke_w * prune_ratio))))
    return sk, stroke_w


# ---------------------------------------------------------------- 点群 → 3値テンプレート
def rasterize_points(pts01: np.ndarray, size: int, angle_deg: float) -> np.ndarray:
    """枠座標(0〜1, y下向き)の点群を中心回転して size×size の二値画像に。"""
    c = pts01 - 0.5
    t = np.deg2rad(angle_deg)
    # 画像座標は y 下向きなので、見た目で反時計回り = (x, y) -> (x cos + y sin, -x sin + y cos)
    rx = c[:, 0] * np.cos(t) + c[:, 1] * np.sin(t)
    ry = -c[:, 0] * np.sin(t) + c[:, 1] * np.cos(t)
    ix = np.clip(((rx + 0.5) * size).astype(int), 0, size - 1)
    iy = np.clip(((ry + 0.5) * size).astype(int), 0, size - 1)
    img = np.zeros((size, size), np.uint8)
    img[iy, ix] = 1
    return img


def three_valued(skel_img: np.ndarray, pos_r: float, dc_r: float, lam: float, norm: str):
    dist = cv2.distanceTransform((1 - skel_img).astype(np.uint8), cv2.DIST_L2, 5)
    pos = dist <= pos_r
    neg = dist > dc_r
    t = np.zeros(skel_img.shape, np.float32)
    n_pos = max(int(pos.sum()), 1)
    t[pos] = 1.0 / n_pos
    if lam > 0 and neg.any():
        t[neg] = -lam / n_pos if norm == "per_pixel" else -lam / int(neg.sum())
    zone = np.where(pos, 1, np.where(neg, -1, 0)).astype(np.int8)
    return t, zone


def build_bank(pts01, size, angles, tcfg, pos_r, dc_r):
    lam = float(tcfg["background_penalty"])
    norm = tcfg.get("negative_norm", "per_pixel")
    ts, zs = [], []
    for a in angles:
        t, z = three_valued(rasterize_points(pts01, size, a), pos_r, dc_r, lam, norm)
        ts.append(t)
        zs.append(z)
    return np.stack(ts), np.stack(zs)


# ---------------------------------------------------------------- デバッグ画像
ZONE_BGR = {1: (90, 220, 120), 0: (70, 70, 70), -1: (40, 30, 90)}


def zone_to_bgr(z: np.ndarray, cell: int) -> np.ndarray:
    img = np.zeros(z.shape + (3,), np.uint8)
    for v, c in ZONE_BGR.items():
        img[z == v] = c
    return cv2.resize(img, (cell, cell), interpolation=cv2.INTER_NEAREST)


def contact_sheet(chars, glyphs, skels, zones64, path, cols=10, cell=160):
    """1文字につき [グリフ＋スケルトン | 64px 3値テンプレート] を並べる。"""
    rows = (len(chars) + cols - 1) // cols
    sheet = np.full((rows * (cell + 8), cols * (cell * 2 + 12), 3), 255, np.uint8)
    for i, ch in enumerate(chars):
        r, c = divmod(i, cols)
        y, x = r * (cell + 8) + 4, c * (cell * 2 + 12) + 4
        g = cv2.resize(glyphs[i].astype(np.uint8) * 255, (cell, cell), interpolation=cv2.INTER_AREA)
        gb = cv2.cvtColor(255 - (g // 3), cv2.COLOR_GRAY2BGR)
        sk = cv2.resize(cv2.dilate(skels[i].astype(np.uint8), np.ones((5, 5), np.uint8)), (cell, cell),
                        interpolation=cv2.INTER_AREA) > 0
        gb[sk] = (0, 0, 220)
        sheet[y:y + cell, x:x + cell] = gb
        sheet[y:y + cell, x + cell + 4:x + cell * 2 + 4] = zone_to_bgr(zones64[i], cell)
    imwrite(path, sheet)


def rotation_sheet(zones_coarse, angles, path, cell=96):
    n = len(angles)
    cols = 12
    rows = (n + cols - 1) // cols
    sheet = np.full((rows * (cell + 4), cols * (cell + 4), 3), 255, np.uint8)
    for i in range(n):
        r, c = divmod(i, cols)
        sheet[r * (cell + 4):r * (cell + 4) + cell, c * (cell + 4):c * (cell + 4) + cell] = \
            zone_to_bgr(zones_coarse[i], cell)
    imwrite(path, sheet)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--chars", default=None, help="対象文字（省略時 chars.base 全46文字）")
    args = ap.parse_args()

    cfg = load_config(args.config)
    tcfg = cfg["templates"]
    chars = args.chars or cfg["chars"]["base"]
    R, S, SC = tcfg["render_px"], tcfg["size_px"], tcfg["coarse_size_px"]
    rot = tcfg["rotations"]
    step, mx = rot["coarse_step_deg"], rot["max_abs_deg"]
    angles = np.array([a for a in np.arange(-180, 180, step) if abs(a) <= mx], np.float32)
    out_dir = rpath(tcfg["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    dbg = debug_run_dir(cfg, "02_make_templates")

    for font_path in tcfg["fonts"]:
        font_path = rpath(font_path)
        name = font_path.stem
        font_bytes = font_path.read_bytes()
        glyphs, skels, pts_all, strokes = [], [], [], []
        with Timer(log, f"{name}: skeletons ({len(chars)} chars)"):
            for ch in chars:
                g = render_glyph(font_bytes, ch, R, tcfg["glyph_fill_ratio"])
                sk, sw = glyph_skeleton(g, tcfg["spur_prune_ratio"])
                ys, xs = np.nonzero(sk)
                pts = np.column_stack(((xs + 0.5) / R, (ys + 0.5) / R)).astype(np.float32)
                glyphs.append(g)
                skels.append(sk)
                pts_all.append(pts)
                strokes.append(sw)

        with Timer(log, f"{name}: template banks"):
            fine, fine_z, coarse, coarse_z = [], [], [], []
            f_pos = tcfg["stroke_px"] / 2
            f_dc = f_pos + tcfg["dont_care_band_px"]
            c_pos, c_dc = tcfg["coarse_pos_radius_px"], tcfg["coarse_dont_care_radius_px"]
            for pts in pts_all:
                t, z = build_bank(pts, S, [0.0], tcfg, f_pos, f_dc)
                fine.append(t[0])
                fine_z.append(z[0])
                t, z = build_bank(pts, SC, angles, tcfg, c_pos, c_dc)
                coarse.append(t)
                coarse_z.append(z)
            fine, fine_z = np.stack(fine), np.stack(fine_z)
            coarse, coarse_z = np.stack(coarse), np.stack(coarse_z)

        npz = out_dir / f"{name}.npz"
        np.savez_compressed(
            npz, chars=np.array(list(chars)), angles=angles,
            fine=fine, fine_zone=fine_z,            # (C, S, S)        回転 0°
            coarse=coarse, coarse_zone=coarse_z,    # (C, A, SC, SC)   回転バンク
        )
        write_json(out_dir / f"{name}_skeleton.json", {
            "font": font_path.name,
            "render_px": R,
            "glyph_fill_ratio": tcfg["glyph_fill_ratio"],
            "note": "points: 枠座標 (x, y) 0〜1, y 下向き。間引きなしのスケルトン画素中心",
            "glyphs": {ch: {"stroke_width_px": round(sw, 1), "n_points": len(p),
                            "points": np.round(p, 4).tolist()}
                       for ch, p, sw in zip(chars, pts_all, strokes)},
        })
        log.info(f"wrote {npz.relative_to(ROOT)}  fine={fine.shape} coarse={coarse.shape}")

        contact_sheet(chars, glyphs, skels, fine_z, dbg / f"{name}_sheet.png")
        for ch in [c for c in "あのへ" if c in chars][:2]:
            i = chars.index(ch)
            rotation_sheet(coarse_z[i], angles, dbg / f"{name}_rot_{i:02d}.png")
        pos_counts = (fine_z == 1).sum(axis=(1, 2))
        log.info(f"{name}: positive px per 64x64 template  min={pos_counts.min()} "
                 f"median={int(np.median(pos_counts))} max={pos_counts.max()}")

    log.info(f"debug: {dbg.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
