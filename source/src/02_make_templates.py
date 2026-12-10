"""Phase 1（v2）: お手本テンプレートと、字の型・対称性・紛らわしい字の表を作る。

道路は「線」なので、フォントの輪郭ではなく中心線（スケルトン）を手本にする（v1 と同じ）。
  1. 基準書体で各字を高解像度に描き、インクの外接矩形の長辺が枠の fill（型ごと）になるよう中央に置く
  2. スケルトン化し、角にできる短いヒゲを除く
  3. スケルトン点群（枠座標 0〜1）を保存 … 05 の精密評価・07 のフォント化で使う
  4. 点群を回転 → 描画 → 距離変換で 3 値化（+1 線の上 / 0 許容帯 / −λ 余計な道路）

v2 で足したもの
  - 字の型（A 線型 / B 離れた部品 / C 輪 / D 極端に単純）を中心線と穴から自動で分け、type_override で直せる
  - 部品（スケルトンの連結成分）ごとの役割・位置・向き・長さ。点群ごとに部品番号を持たせる（05 の部品別被覆率用）
  - 回転対称性（＋ は 90°、ー・０ は 180°）。粗探索で省ける角度を angle_unique に入れる
  - 紛らわしい字の表（v2 72 字 + v1 ひらがな 46 字の全ペア × 全回転の中心線距離）→ confusion.json / confusion_<書体>.npz
  - フォント上の大きさ・位置（参照書体のひらがなを v1 と同じ 800 単位に合わせる倍率で、各字をそのまま縮める）
  - v1 ひらがなのバンク（較正用。v1 と同じ fill なので v1 のバンクと完全一致するかを確かめる）

回転の定義: angle_deg は「地図（北が上）の上で文字が反時計回りに何度回っているか」。

出力（data/templates/）
  <書体>.npz, <書体>_skeleton.json          v2 の探索字（並びは charset().search）
  <書体>_v1.npz, <書体>_v1_skeleton.json    v1 ひらがな（較正用）
  templates_meta.json                       字ごとの型・部品・対称性・大きさ・位置・バンク内の位置
  confusion.json, confusion_<書体>.npz       紛らわしい字の表
"""
from __future__ import annotations

import argparse
import io
from pathlib import Path

import cv2
import numpy as np
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont
from skimage.morphology import skeletonize

from common import ROOT, Timer, charset, debug_run_dir, get_logger, imwrite, load_config, rel, rpath, write_json

log = get_logger("02_templates")

NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]

# 設計案（docs/v2_調査と設計案.md §2.1）で予想した型。自動分類との違いをログに出すだけで、結果には使わない
EXPECTED_TYPE = {
    **{c: "A" for c in "アイエオカキクケコサスセタチトナヌノフヘマムメモヤユヨレロワヲ２３４５７￥（）？"},
    **{c: "B" for c in "シツソンニミハリルテラウネホ！゛"},
    **{c: "C" for c in "０６８９＠％゜"},
    **{c: "D" for c in "１ー・、。「」＋"},
}


# ---------------------------------------------------------------- グリフ → スケルトン（v1 と同じ）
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


# ---------------------------------------------------------------- 点群 → 3値テンプレート（v1 と同じ）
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


def rot01(pts: np.ndarray, angle_deg: float) -> np.ndarray:
    """rasterize_points と同じ向きの回転（中心 0 の座標、y 下向き）。"""
    t = np.deg2rad(angle_deg)
    return np.column_stack((pts[:, 0] * np.cos(t) + pts[:, 1] * np.sin(t),
                            -pts[:, 0] * np.sin(t) + pts[:, 1] * np.cos(t)))


# ---------------------------------------------------------------- em 箱（参照書体での字の大きさ・位置）
def em_boxes(font_path: Path, chars) -> dict:
    """字ごとのインクの外接矩形（1000 単位、y 上向き、ベースライン 0）。"""
    f = TTFont(font_path)
    gs, cm, k = f.getGlyphSet(), f.getBestCmap(), 1000 / f["head"].unitsPerEm
    out = {}
    for ch in chars:
        g = cm.get(ord(ch))
        if g is None:
            raise ValueError(f"{font_path.name} に '{ch}' がありません")
        p = BoundsPen(gs)
        gs[g].draw(p)
        if p.bounds is None:
            raise ValueError(f"{font_path.name} の '{ch}' にインクがありません")
        out[ch] = np.array(p.bounds, float) * k
    return out


def placements(boxes_by_font: dict, cs, pcfg: dict, v1_fill: float) -> dict:
    """字ごとのフォント上のインクの箱（v2 のフォント単位）を決める。

    各書体で「ひらがな（中央値）の長辺 → anchor_long」の倍率をかけ、字の箱の大きさと
    ひらがなの中心からのずれをそのまま縮める。書体ごとの値を平均する（字の型によらず同じ規則）。
    カタカナ（center_groups）は v1 のひらがなと同じく枠の中央に置く。ひらがなは v0.1 のまま
    （長辺 anchor_long・中央）なので、その値を記録する。"""
    A = float(pcfg["anchor_long"])
    C0 = np.asarray(pcfg["center"], float)
    centered = "".join(cs.groups.get(g, "") for g in pcfg.get("center_groups", []))
    per = {}
    for st, bx in boxes_by_font.items():
        hb = np.array([bx[c] for c in cs.v1_base])
        Lh = float(np.median(np.maximum(hb[:, 2] - hb[:, 0], hb[:, 3] - hb[:, 1])))
        Ch = np.median((hb[:, :2] + hb[:, 2:]) / 2, axis=0)
        per[st] = (A / Lh, Ch, Lh)
    out = {}
    for ch in next(iter(boxes_by_font.values())):
        if ch in cs.v1_base:
            b = np.array(next(iter(boxes_by_font.values()))[ch])
            w, h = b[2] - b[0], b[3] - b[1]
            s = A / max(w, h)
            box = np.r_[C0 - [w * s / 2, h * s / 2], C0 + [w * s / 2, h * s / 2]]
            out[ch] = {"font_box": box, "rule": "v1"}
            continue
        sizes, offs = [], []
        for st, bx in boxes_by_font.items():
            k, Ch, _ = per[st]
            b = bx[ch]
            sizes.append([(b[2] - b[0]) * k, (b[3] - b[1]) * k])
            offs.append(((b[:2] + b[2:]) / 2 - Ch) * k)
        wh = np.mean(sizes, axis=0)
        c = C0 if ch in centered else C0 + np.mean(offs, axis=0)
        out[ch] = {"font_box": np.r_[c - wh / 2, c + wh / 2], "rule": "centered" if ch in centered else "ref"}
    for ch, d in out.items():
        b = d["font_box"]
        d["long"] = float(max(b[2] - b[0], b[3] - b[1]))
        d["font_box"] = [round(float(v), 1) for v in b]
    out["_scale_by_font"] = {st: {"k": round(v[0], 4), "hiragana_long": round(v[2], 1),
                                  "hiragana_center": [round(float(x), 1) for x in v[1]]} for st, v in per.items()}
    return out


# ---------------------------------------------------------------- 中心線の解析（部品・穴・折れ線）
def order_path(coords: np.ndarray) -> np.ndarray:
    """1 本の細線（8 連結の画素列）を端から順に並べる。閉じた線は任意の点から。"""
    S = {(int(y), int(x)) for y, x in coords}
    nb = {p: [(p[0] + dy, p[1] + dx) for dy, dx in NB8 if (p[0] + dy, p[1] + dx) in S] for p in S}
    start = next((p for p in S if len(nb[p]) <= 1), next(iter(S)))
    path, seen, cur = [start], {start}, start
    while True:
        nxt = [q for q in nb[cur] if q not in seen]
        if not nxt:
            break
        nxt.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))   # 4 近傍を先に（斜めの近道を避ける）
        cur = nxt[0]
        seen.add(cur)
        path.append(cur)
    return np.array(path)


def analyze(img: np.ndarray, sk: np.ndarray, ccfg: dict):
    """中心線を部品（連結成分）に分け、役割と形の特徴を返す。

    戻り値: (特徴 dict, 部品 list, 点ごとの部品番号 [スケルトン点の np.nonzero 順])"""
    R = img.shape[0]
    ys, xs = np.nonzero(img)
    L = float(max(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1))   # インク長辺（px）
    n_ink, ink_lab = cv2.connectedComponents(img.astype(np.uint8), connectivity=8)
    cnts, hier = cv2.findContours(img.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    holes = {}   # インク成分 → [{rect_fill, convexity, round}]
    # 輪かどうかは穴の形で決める。円形度（周長²）は画素の輪郭で不安定（。で 0.73）なので、
    # 「外接長方形をどれだけ埋めるか」（楕円 ≈0.785・角丸 ≈0.8〜0.85・ロ ≈1.0）と凸さを使う
    for c, h in zip(cnts, hier[0] if hier is not None else []):
        if h[3] == -1:
            continue
        a = cv2.contourArea(c)
        if a < ccfg["min_hole_frac"] * L * L:
            continue
        w, h_ = cv2.minAreaRect(c)[1]
        rect_fill = a / max(w * h_, 1e-9)
        convex = a / max(cv2.contourArea(cv2.convexHull(c)), 1e-9)
        y, x = c[0, 0, 1], c[0, 0, 0]
        holes.setdefault(int(ink_lab[y, x]), []).append({
            "rect_fill": round(float(rect_fill), 3), "convexity": round(float(convex), 3),
            "round": bool(rect_fill <= ccfg["ring_rect_fill_max"] and convex >= ccfg["ring_convexity_min"])})

    n_sk, sk_lab = cv2.connectedComponents(sk.astype(np.uint8), connectivity=8)
    nb = neighbor_count(sk)
    junction = (nb >= 3) & sk
    seg_mask = sk & ~cv2.dilate(junction.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    n_seg, seg_lab = cv2.connectedComponents(seg_mask.astype(np.uint8), connectivity=8)
    n_junc = cv2.connectedComponents(cv2.dilate(junction.astype(np.uint8), np.ones((3, 3), np.uint8)),
                                     connectivity=8)[0] - 1

    eps = ccfg["dp_tol_rel"] * L
    segs = []
    for s in range(1, n_seg):
        co = np.argwhere(seg_lab == s)
        if len(co) < 3:
            continue
        p = order_path(co)
        closed = len(p) > 8 and np.abs(p[0] - p[-1]).max() <= 1
        ap = cv2.approxPolyDP(p[:, ::-1].astype(np.int32).reshape(-1, 1, 2), eps, closed)[:, 0, :].astype(float)
        n_piece = len(ap) if closed else len(ap) - 1
        corners = []
        for i in range(1, len(ap) - 1):
            v1, v2 = ap[i - 1] - ap[i], ap[i + 1] - ap[i]
            cosv = v1 @ v2 / max(np.linalg.norm(v1) * np.linalg.norm(v2), 1e-9)
            corners.append(float(np.degrees(np.arccos(np.clip(cosv, -1, 1)))))
        lens = np.linalg.norm(np.diff(ap, axis=0), axis=1)
        segs.append({"comp": int(sk_lab[co[0][0], co[0][1]]), "n_piece": int(max(n_piece, 1)),
                     "closed": bool(closed), "corners": corners, "piece_len": lens.tolist(), "len_px": len(p)})

    parts, pt_comp = [], np.zeros(int(sk.sum()), np.int16)
    sy, sx = np.nonzero(sk)
    lab_pts = sk_lab[sy, sx]
    total_len = float(len(sy))
    for k in range(1, n_sk):
        m = lab_pts == k
        py, px = sy[m], sx[m]
        pt_comp[m] = k - 1
        ink_id = int(ink_lab[py[0], px[0]])
        hc = holes.get(ink_id, [])
        length_rel = len(py) / L
        P = np.column_stack((px, py)).astype(float)
        cen = P.mean(axis=0)
        if len(P) >= 3:
            w, v = np.linalg.eigh(np.cov((P - cen).T))
            d = v[:, -1]
            ang = float(np.degrees(np.arctan2(-d[1], d[0])) % 180)   # 図の上で右=0°・反時計回り（向きは 0〜180）
            elong = float(np.sqrt(max(w[0], 0) / max(w[-1], 1e-9)))
        else:
            ang, elong = 0.0, 1.0
        ks = [s for s in segs if s["comp"] == k]
        n_piece = sum(s["n_piece"] for s in ks)
        if hc:
            role = "ring"
        elif length_rel < ccfg["dot_len_rel"]:
            role = "dot"
        elif n_piece <= 1:
            role = "straight"
        else:
            role = "stroke"
        parts.append({
            "id": k - 1, "role": role, "n_points": int(m.sum()),
            "length_rel": round(length_rel, 3), "share": round(len(py) / total_len, 3),
            "centroid": [round(float(cen[0]) / R, 4), round(float(cen[1]) / R, 4)],
            "bbox": [round(float(px.min()) / R, 4), round(float(py.min()) / R, 4),
                     round(float(px.max() + 1) / R, 4), round(float(py.max() + 1) / R, 4)],
            "angle_deg": round(ang, 1), "elongation": round(elong, 3),
            "holes": len(hc), "round_holes": sum(h["round"] for h in hc),
            "hole_rect_fill": min(h["rect_fill"] for h in hc) if hc else None,
            "n_piece": int(n_piece),
        })

    # 似た部品だけが 2 つ以上あると B。点だけの字（・）は 1 部品
    all_corners = [a for s in segs for a in s["corners"]]
    all_pieces = [x for s in segs for x in s["piece_len"]]
    feat = {
        "n_parts": len(parts),
        "n_holes": sum(len(v) for v in holes.values()),
        "round_holes": sum(h["round"] for v in holes.values() for h in v),
        "holes": [h for v in holes.values() for h in v],
        "n_junctions": int(n_junc),
        "n_segments": len(segs),
        "n_pieces": int(sum(s["n_piece"] for s in segs)),
        "corners_deg": [round(a) for a in all_corners],
        "piece_len_rel": [round(x / L, 3) for x in all_pieces],
        "skeleton_len_rel": round(total_len / L, 3),
        "all_straight_segments": all(s["n_piece"] == 1 for s in segs),
    }
    return feat, parts, pt_comp


def classify(feat: dict, ink_long_em: float, ccfg: dict):
    """自動の型と、検索の振り分けに使う印（flags）を返す。優先順位 C > B > D > A。"""
    ring = feat["round_holes"] >= 1
    multipart = feat["n_parts"] >= 2
    tiny = ink_long_em <= ccfg["tiny_long_em"]
    simple = False
    if feat["n_parts"] == 1 and feat["n_holes"] == 0:
        pl = feat["piece_len_rel"]
        if feat["n_pieces"] == 1 and feat["n_junctions"] == 0:
            simple = True                                       # ー
        elif feat["n_pieces"] == 2 and feat["n_junctions"] == 0 and len(pl) == 2:
            right = all(70 <= a <= 110 for a in feat["corners_deg"])
            flag = min(pl) / max(sum(pl), 1e-9) <= ccfg["flag_ratio_max"]
            simple = right or flag                              # 「 」 / 旗付きの 1
        elif feat["n_junctions"] == 1 and feat["n_segments"] == 4 and feat["all_straight_segments"]:
            simple = True                                       # ＋
    flags = [f for f, on in (("ring", ring), ("multipart", multipart), ("tiny", tiny), ("simple", simple)) if on]
    t = "C" if ring else "B" if multipart else "D" if (tiny or simple) else "A"
    return t, flags


# ---------------------------------------------------------------- 対称性・紛らわしい字の表
class ShapeSet:
    """全字の中心線を「長辺 = 1・中心 0」にそろえ、回転ごとの距離変換を持つ。

    回した後に外接矩形で中心と大きさをそろえ直す（探索でも、回った字に合わせて枠の位置と大きさが決まるため）。
    距離の単位は「中心線の長辺 = 1」。"""

    SPAN = 1.5

    def __init__(self, pts_by_char: dict, res: int, n_points: int):
        self.res, self.n = res, n_points
        self.chars = list(pts_by_char)
        self.full = {c: p - 0.5 for c, p in pts_by_char.items()}   # 枠座標 → 中心 0
        self.cache = {}

    def pose(self, c: str, angle: float) -> np.ndarray:
        p = rot01(self.full[c], angle)
        lo, hi = p.min(axis=0), p.max(axis=0)
        return (p - (lo + hi) / 2) / max(float((hi - lo).max()), 0.3)

    def grid(self, p):
        ij = ((p + self.SPAN / 2) / self.SPAN * self.res).astype(int)
        return np.clip(ij, 0, self.res - 1)

    def dt(self, c: str, angle: float):
        key = (c, round(angle, 3))
        if key not in self.cache:
            p = self.pose(c, angle)
            img = np.ones((self.res, self.res), np.uint8)
            ij = self.grid(p)
            img[ij[:, 1], ij[:, 0]] = 0
            d = cv2.distanceTransform(img, cv2.DIST_L2, 5) * (self.SPAN / self.res)
            sub = p[np.linspace(0, len(p) - 1, min(len(p), self.n)).astype(int)]
            self.cache[key] = (d, self.grid(sub))
        return self.cache[key]

    def dist(self, x: str, y: str, angle: float, q: float = 95):
        """y を angle 回したものの点 → x の線、x の点 → 回した y の線、それぞれの (平均距離, q パーセンタイル)。

        平均だけでは、短い一画の有無（タ／ク）や角の丸さ（ロ／０）が薄まって見えなくなるので、
        ずれの大きい点の距離（q）も返す。"""
        dx, px = self.dt(x, 0.0)
        dy, py = self.dt(y, angle)
        a, b = dx[py[:, 1], py[:, 0]], dy[px[:, 1], px[:, 0]]
        return float(a.mean()), float(b.mean()), float(np.percentile(a, q)), float(np.percentile(b, q))


def confusion_matrix(ss: ShapeSet, angles) -> np.ndarray:
    """D[x, y, a] = 両方向の平均距離の平均（x を手本、y を angles[a] 回して比べる）。"""
    C = ss.chars
    for c in C:
        for a in angles:
            ss.dt(c, float(a))
    pts0 = [ss.dt(c, 0.0)[1] for c in C]
    seg = np.cumsum([0] + [len(p) for p in pts0])
    P0 = np.concatenate(pts0)
    D = np.zeros((len(C), len(C), len(angles)), np.float32)
    for j, y in enumerate(C):
        for ai, a in enumerate(angles):
            dy, py = ss.dt(y, float(a))
            x_to_y = np.add.reduceat(dy[P0[:, 1], P0[:, 0]], seg[:-1]) / np.diff(seg)   # x の点 → y の線
            y_to_x = np.array([ss.dt(x, 0.0)[0][py[:, 1], py[:, 0]].mean() for x in C])
            D[:, j, ai] = (x_to_y + y_to_x) / 2
    return D


def symmetry_order(D: np.ndarray, i: int, tol: float, i0: int) -> int:
    """自分自身と重なる最小の回転刻み k（15° の何倍か）を求め、回転の対称の次数 24/k を返す。"""
    A = D.shape[2]
    for k in range(1, A):   # angles は −180° から始まるので、0° の位置（i0）から数える
        if A % k == 0 and all(D[i, i, (i0 + m * k) % A] < tol for m in range(1, A // k)):
            return A // k
    return 1


def refine_pair(ss: ShapeSet, x: str, y: str, a0: float, span: int):
    best = None
    for a in np.arange(a0 - span, a0 + span + 0.5, 1.0):
        y2x, x2y, qy, qx = ss.dist(x, y, float(a))
        d = (y2x + x2y) / 2
        if best is None or d < best[0]:
            best = (d, float(a), y2x, x2y, max(qy, qx))
    return best


def wrap180(a: float) -> float:
    return float((a + 180) % 360 - 180)


# ---------------------------------------------------------------- デバッグ画像
ZONE_BGR = {1: (90, 220, 120), 0: (70, 70, 70), -1: (40, 30, 90)}
PART_RGB = [(220, 60, 50), (40, 120, 220), (30, 160, 80), (200, 130, 0), (150, 60, 200), (0, 160, 170)]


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


def rotation_sheet(zones_coarse, angles, path, cell=96, unique_n=None):
    n = len(angles)
    cols = 12
    rows = (n + cols - 1) // cols
    sheet = np.full((rows * (cell + 4), cols * (cell + 4), 3), 255, np.uint8)
    for i in range(n):
        r, c = divmod(i, cols)
        tile = zone_to_bgr(zones_coarse[i], cell)
        if unique_n is not None and i >= unique_n:
            tile = (tile * 0.35 + 160).astype(np.uint8)   # 対称で省ける角度は薄く
        sheet[r * (cell + 4):r * (cell + 4) + cell, c * (cell + 4):c * (cell + 4) + cell] = tile
    imwrite(path, sheet)


class Pil:
    """日本語の見出し付きの画像を PIL で描く。"""

    def __init__(self, w, h, font_path, bg=(255, 255, 255)):
        self.im = Image.new("RGB", (w, h), bg)
        self.d = ImageDraw.Draw(self.im)
        self.fp = str(font_path)
        self._f = {}

    def f(self, size):
        if size not in self._f:
            self._f[size] = ImageFont.truetype(self.fp, size)
        return self._f[size]

    def text(self, xy, s, size=14, fill=(20, 20, 20), **kw):
        self.d.text(xy, s, font=self.f(size), fill=fill, **kw)

    def save(self, path):
        buf = io.BytesIO()
        self.im.save(buf, format="PNG")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(buf.getvalue())


def type_sheet(chars, info, path, label_font, cell=150, cols=12):
    """型の一覧：字ごとに中心線を部品の色で描き、型・印・対称・設計表との違いを書く。"""
    groups = ["A", "B", "C", "D"]
    names = {"A": "A 線型（04a）", "B": "B 離れた部品（04b 主・04a 併用）",
             "C": "C 輪（01b の輪の部品 + 04a）", "D": "D 極端に単純（04c 面白枠）"}
    rows_by = {g: [c for c in chars if info[c]["type"] == g] for g in groups}
    H = 60 + sum(30 + ((len(v) + cols - 1) // cols) * (cell + 46) for v in rows_by.values())
    P = Pil(cols * (cell + 8) + 16, H, label_font)
    P.text((12, 10), "字の型（自動分類）　赤枠＝設計表の予想と違う　★＝type_override で手直し　灰色の字＝v1 ひらがな（較正用）", 18)
    y = 50
    for g in groups:
        P.text((12, y), f"{names[g]}：{len(rows_by[g])} 字", 18, fill=(0, 70, 160))
        y += 30
        for i, ch in enumerate(rows_by[g]):
            r, c = divmod(i, cols)
            x0, y0 = 12 + c * (cell + 8), y + r * (cell + 46)
            d = info[ch]
            exp = EXPECTED_TYPE.get(ch)
            border = (220, 40, 40) if exp and exp != d["type"] else (200, 200, 200)
            P.d.rectangle([x0, y0, x0 + cell, y0 + cell], outline=border, width=3 if border[0] == 220 else 1,
                          fill=(250, 250, 250) if d["set"] == "v2" else (236, 236, 236))
            pts, comp = d["_pts"], d["_comp"]
            for k in range(int(comp.max()) + 1 if len(comp) else 0):
                q = pts[comp == k]
                col = PART_RGB[k % len(PART_RGB)]
                for px, py in q[:: max(1, len(q) // 600)]:
                    X, Y = x0 + px * cell, y0 + py * cell
                    P.d.ellipse([X - 1.6, Y - 1.6, X + 1.6, Y + 1.6], fill=col)
            sym = d["symmetry"]
            tag = ("★" if d["override"] else "") + d["type"] + ("" if not exp or exp == d["type"] else f"（予想{exp}）")
            P.text((x0 + 2, y0 + cell + 2), f"{ch} {tag}", 15)
            P.text((x0 + 2, y0 + cell + 22),
                   " ".join(d["flags"]) + (f" 対称{360 // sym}°" if sym > 1 else ""), 11, fill=(90, 90, 90))
        y += ((len(rows_by[g]) + cols - 1) // cols) * (cell + 46)
    P.save(path)


def confusion_sheet(ss: ShapeSet, pairs, path, label_font, cell=150, cols=8):
    """紛らわしい組：手本の字（赤）と、最も重なる角度に回した相手（青）を重ねる。"""
    rows = (len(pairs) + cols - 1) // cols
    P = Pil(cols * (cell + 10) + 16, 50 + rows * (cell + 44), label_font)
    P.text((12, 10), "紛らわしい組（中心線の平均距離が小さい順。長辺=1）　赤＝手本の字　青＝相手を回して重ねたもの　"
                     "「同形」は マージン判定から外し、地点の重複除外で扱う", 16)
    for i, pr in enumerate(pairs):
        r, c = divmod(i, cols)
        x0, y0 = 12 + c * (cell + 10), 46 + r * (cell + 44)
        P.d.rectangle([x0, y0, x0 + cell, y0 + cell], outline=(200, 200, 200), fill=(252, 252, 252))
        for ch, ang, col in ((pr["rival"], pr["angle_deg"], (40, 110, 230)), (pr["char"], 0.0, (220, 50, 40))):
            p = ss.pose(ch, ang)
            for px, py in p[:: max(1, len(p) // 700)]:
                X, Y = x0 + (px / 1.25 + 0.5) * cell, y0 + (py / 1.25 + 0.5) * cell
                P.d.ellipse([X - 1.4, Y - 1.4, X + 1.4, Y + 1.4], fill=col)
        tag = "　同形" if pr["same_shape"] else ""
        P.text((x0 + 2, y0 + cell + 2), f"{pr['char']}↔{pr['rival']}  {pr['angle_deg']:+.0f}°{tag}", 15,
               fill=(190, 30, 30) if pr["same_shape"] else (20, 20, 20))
        P.text((x0 + 2, y0 + cell + 22), f"平均{pr['chamfer']:.3f}  最大側{pr['q95']:.3f}", 12, fill=(90, 90, 90))
    P.save(path)


def size_sheet(meta, pts_by_char, v1_ttf: Path, fill_of, texts, path, label_font, em=84, stroke=72, A=800.0):
    """混植の見本：v0.1 のひらがな（実物）と、v2 の字（お手本の中心線を道路の太さで描いたもの）を並べる。

    上が採用する置き方（参照書体の大きさの比率）、下が比較用の「全字 長辺 800・中央」（v1 のひらがなと同じ規則）。"""
    cols = max(len(t) for t in texts)
    rule_names = [("提案：参照書体の大きさの比率で置く（カタカナは中央、数字・記号は参照書体の位置）", "ref"),
                  ("比較：v1 と同じく全字を長辺 800・中央に置く", "flat")]
    line_h = int(em * 1.25)
    H = 40 + len(rule_names) * (40 + len(texts) * line_h) + 10
    P = Pil(30 + cols * em + 30, H, label_font, bg=(18, 20, 24))
    P.text((14, 8), "大きさの見本（灰色の線＝em 箱・ベースライン。ひらがなは v0.1 の実物、それ以外はお手本の中心線を道路の太さで描画）",
           15, fill=(200, 205, 210))
    vf = ImageFont.truetype(str(v1_ttf), em)
    s = em / 1000.0
    y = 40
    for title, rule in rule_names:
        P.text((14, y + 6), title, 16, fill=(250, 200, 90))
        y += 40
        for t in texts:
            base = y + int(880 * s) + 4
            for i, ch in enumerate(t):
                x0 = 30 + i * em
                P.d.rectangle([x0, base - 880 * s, x0 + em - 1, base + 120 * s], outline=(55, 60, 68))
                P.d.line([x0, base, x0 + em - 1, base], fill=(55, 60, 68))
                if ch == " ":
                    continue
                if ch not in pts_by_char:            # ひらがな（v0.1 の実物）
                    P.d.text((x0, base), ch, font=vf, fill=(235, 240, 245), anchor="ls")
                    continue
                pts = pts_by_char[ch]
                f = fill_of(ch)
                if rule == "ref":
                    b = meta[ch]["font_box"]
                    L = max(b[2] - b[0], b[3] - b[1])
                    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                else:
                    L, (cx, cy) = A, (500.0, 380.0)
                sc = L / f
                X = cx + (pts[:, 0] - 0.5) * sc
                Y = cy - (pts[:, 1] - 0.5) * sc
                r = stroke / 2 * s
                col = (120, 200, 255)
                for px, py in zip(X, Y):   # 間引くと画素の並び（行順）とぶつかって斜線が消える
                    u, v = x0 + px * s, base - py * s
                    P.d.ellipse([u - r, v - r, u + r, v + r], fill=col)
            y += line_h
    P.save(path)


# ---------------------------------------------------------------- main
def is_blob(img: np.ndarray, ccfg: dict) -> bool:
    """穴の無い、丸っこいインクの塊 1 つ（・ など）か。"""
    n, _ = cv2.connectedComponents(img.astype(np.uint8), connectivity=8)
    cnts, hier = cv2.findContours(img.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if n != 2 or len(cnts) != 1:
        return False
    w, h = cv2.minAreaRect(cnts[0])[1]
    return max(w, h) / max(min(w, h), 1e-9) <= ccfg["blob_max_aspect"]


def ring_skeleton(img: np.ndarray, frac: float) -> np.ndarray:
    """塊の中心に、インク長辺 × frac の直径の円を 1 画素幅で描く（道路では小さなロータリー・輪に当たる）。"""
    ys, xs = np.nonzero(img)
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    r = frac * max(xs.max() - xs.min(), ys.max() - ys.min()) / 2
    out = np.zeros(img.shape, np.uint8)
    cv2.circle(out, (int(round(cx)), int(round(cy))), int(round(r)), 1, 1)
    return skeletonize(out.astype(bool))


def make_font_set(font_bytes, chars, fills, tcfg, angles, ccfg, tiny=frozenset()):
    """1 書体・1 組の字のスケルトン・特徴・バンクを作る。

    tiny（極端に小さい字）は、枠に合わせて拡大すると線が太い塊になり、中心線にヒゲが出る。
    そこでヒゲを強めに刈り、丸い塊（・）は小さな輪の中心線に置き換える。"""
    R, S, SC = tcfg["render_px"], tcfg["size_px"], tcfg["coarse_size_px"]
    glyphs, skels, pts_all, strokes, feats, parts, comps = [], [], [], [], [], [], []
    for ch in chars:
        g = render_glyph(font_bytes, ch, R, fills[ch])
        sk, sw = glyph_skeleton(g, ccfg["tiny_spur_prune_ratio"] if ch in tiny else tcfg["spur_prune_ratio"])
        if ch in tiny and is_blob(g, ccfg):
            sk = ring_skeleton(g, ccfg["dot_ring_frac"])
        ys, xs = np.nonzero(sk)
        pts = np.column_stack(((xs + 0.5) / R, (ys + 0.5) / R)).astype(np.float32)
        ft, pa, pc = analyze(g, sk, ccfg)
        glyphs.append(g)
        skels.append(sk)
        pts_all.append(pts)
        strokes.append(sw)
        feats.append(ft)
        parts.append(pa)
        comps.append(pc)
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
    return dict(glyphs=glyphs, skels=skels, pts=pts_all, strokes=strokes, feats=feats, parts=parts, comps=comps,
                fine=np.stack(fine), fine_z=np.stack(fine_z), coarse=np.stack(coarse), coarse_z=np.stack(coarse_z))


def save_bank(out_dir, stem, chars, angles, fills, bank, unique_n, font_name, tcfg):
    npz = out_dir / f"{stem}.npz"
    A = len(angles)
    uniq = np.array([[a < unique_n[c] for a in range(A)] for c in chars], bool)
    np.savez_compressed(
        npz, chars=np.array(list(chars)), angles=angles,
        fine=bank["fine"], fine_zone=bank["fine_z"],            # (C, S, S)        回転 0°
        coarse=bank["coarse"], coarse_zone=bank["coarse_z"],    # (C, A, SC, SC)   回転バンク
        angle_unique=uniq,                                      # (C, A) 対称で重複しない角度（粗探索はこれだけでよい）
        fill=np.array([fills[c] for c in chars], np.float32),
    )
    write_json(out_dir / f"{stem}_skeleton.json", {
        "font": font_name,
        "render_px": tcfg["render_px"],
        "glyph_fill_ratio": tcfg["glyph_fill_ratio"],
        "note": "points: 枠座標 (x, y) 0〜1, y 下向き。間引きなしのスケルトン画素中心。"
                "fill: 枠に対するインク長辺の比率（v2 は字の型ごと）。comp: 点ごとの部品番号（templates_meta.json の parts の id）",
        "glyphs": {ch: {"fill": fills[ch], "stroke_width_px": round(sw, 1), "n_points": len(p),
                        "points": np.round(p, 4).tolist(), "comp": c.tolist()}
                   for ch, p, sw, c in zip(chars, bank["pts"], bank["strokes"], bank["comps"])},
    })
    return npz


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--chars", default=None, help="v2 の対象字を絞る（試験用。紛らわしい字の表もこの字＋ひらがなだけ）")
    args = ap.parse_args()

    cfg = load_config(args.config)
    cs = charset(cfg)
    tcfg = cfg["templates"]
    ccfg = tcfg["classify"]
    v2_chars = cs.order(args.chars) if args.chars else cs.search
    v1_chars = cs.v1_base
    rot = tcfg["rotations"]
    step, mx = rot["coarse_step_deg"], rot["max_abs_deg"]
    angles = np.array([a for a in np.arange(-180, 180, step) if abs(a) <= mx], np.float32)
    if mx < 180:
        raise SystemExit("v2 は回転を全周（max_abs_deg 180）で扱う前提です（対称性の省略・紛らわしい字の表）")
    out_dir = rpath(tcfg["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    dbg = debug_run_dir(cfg, "02_make_templates")
    fonts = [rpath(f) for f in tcfg["fonts"]]
    stems = [f.stem for f in fonts]
    label_font = fonts[0]
    v1_fill = float(tcfg["glyph_fill_ratio"])
    all_chars = v2_chars + v1_chars

    # --- 1. 参照書体での大きさ → 型の判定に使う「インク長辺 / em」と、フォント上の置き方
    boxes = {st: em_boxes(f, all_chars) for st, f in zip(stems, fonts)}
    place = placements(boxes, cs, tcfg["placement"], v1_fill)
    fs = int(ccfg.get("feature_font", 0))
    tiny = frozenset(c for c in v2_chars if max(boxes[stems[fs]][c][2] - boxes[stems[fs]][c][0],
                                                boxes[stems[fs]][c][3] - boxes[stems[fs]][c][1]) / 1000
                     <= ccfg["tiny_long_em"])

    # --- 2. 分類（主書体の、fill 0.8 で描いた中心線で特徴を出す）→ 型 → 型ごとの fill
    info = {}
    with Timer(log, f"classify ({len(all_chars)} chars, {stems[fs]})"):
        fb0 = fonts[fs].read_bytes()
        probe = make_font_set(fb0, all_chars, {c: v1_fill for c in all_chars}, {**tcfg, "coarse_size_px": 8},
                              np.array([0.0], np.float32), ccfg, tiny)
    over = tcfg.get("type_override") or {}
    for i, ch in enumerate(all_chars):
        b = boxes[stems[fs]][ch]
        long_em = max(b[2] - b[0], b[3] - b[1]) / 1000
        t_auto, flags = classify(probe["feats"][i], long_em, ccfg)
        t = over.get(ch, t_auto)
        info[ch] = {"set": "v2" if ch in v2_chars else "v1", "type": t, "type_auto": t_auto, "override": ch in over,
                    "flags": flags, "ink_long_em": round(long_em, 3)}
    fills = {ch: (v1_fill if info[ch]["set"] == "v1" else float(tcfg["fill_by_type"][info[ch]["type"]]))
             for ch in all_chars}

    # --- 3. 書体ごとのバンク（v2 と v1 ひらがなを別ファイルに）
    banks = {}
    for f, st in zip(fonts, stems):
        fbytes = f.read_bytes()
        for setname, chars in (("v2", v2_chars), ("v1", v1_chars)):
            with Timer(log, f"{st} [{setname}]: skeletons + banks ({len(chars)} chars)"):
                banks[(st, setname)] = make_font_set(fbytes, chars, fills, tcfg, angles, ccfg, tiny)

    # --- 4. 対称性・紛らわしい字の表（書体ごと）
    cf = tcfg["confusion"]
    conf_by_font, sym, ss_by_font = {}, {}, {}
    for st in stems:
        pts = {}
        for setname, chars in (("v2", v2_chars), ("v1", v1_chars)):
            for ch, p in zip(chars, banks[(st, setname)]["pts"]):
                pts[ch] = p
        ss = ShapeSet(pts, cf["res_px"], cf["n_points"])
        with Timer(log, f"{st}: confusion matrix ({len(pts)}² × {len(angles)})"):
            D = confusion_matrix(ss, angles)
        np.savez_compressed(out_dir / f"confusion_{st}.npz", chars=np.array(ss.chars), angles=angles, D=D)
        conf_by_font[st], ss_by_font[st] = D, ss
        for i, ch in enumerate(ss.chars):
            sym.setdefault(ch, {})[st] = symmetry_order(D, i, tcfg["symmetry_tol"], int(np.argmin(np.abs(angles))))

    A = len(angles)
    unique_n = {st: {ch: A // sym[ch][st] for ch in all_chars} for st in stems}
    for f, st in zip(fonts, stems):
        for setname, chars in (("v2", v2_chars), ("v1", v1_chars)):
            stem = st + ("" if setname == "v2" else tcfg["v1_suffix"])
            npz = save_bank(out_dir, stem, chars, angles, fills, banks[(st, setname)], unique_n[st], f.name, tcfg)
            log.info(f"wrote {rel(npz)}  coarse={banks[(st, setname)]['coarse'].shape}")

    # 紛らわしい相手：字ごとに上位 top_k ＋ 指定の組。最良の 15° 刻みから ±refine_deg を 1° 刻みで詰める
    idx = {ch: i for i, ch in enumerate(ss_by_font[stems[0]].chars)}
    forced = [(p[0], p[1]) for p in cf.get("force_pairs", []) if len(p) == 2 and p[0] in idx and p[1] in idx]
    rivals = {}
    with Timer(log, "confusion refine"):
        for x in all_chars:
            cand = set()
            for st in stems:
                D = conf_by_font[st]
                best = D[idx[x]].min(axis=1)
                best[idx[x]] = np.inf
                cand |= {ss_by_font[st].chars[j] for j in np.argsort(best)[:cf["top_k"]]}
            cand |= {b for a, b in forced if a == x} | {a for a, b in forced if b == x}
            rows = []
            for y in cand:
                byf = {}
                for st in stems:
                    D, ss = conf_by_font[st], ss_by_font[st]
                    a0 = float(angles[int(np.argmin(D[idx[x], idx[y]]))])
                    d, a, y2x, x2y, q = refine_pair(ss, x, y, a0, cf["refine_deg"])
                    byf[st] = {"angle_deg": wrap180(a), "chamfer": round(d, 4),
                               "rival_cover_dist": round(y2x, 4), "rival_extra_dist": round(x2y, 4),
                               "q95": round(q, 4)}
                worst = min(byf.values(), key=lambda v: v["chamfer"])   # 書体のうち紛らわしい方
                rows.append({"rival": y, "rival_set": info[y]["set"], **worst,
                             "same_shape": worst["chamfer"] < cf["same_shape_tol"] and worst["q95"] < cf["same_shape_q95"],
                             "forced": (x, y) in forced or (y, x) in forced, "by_font": byf})
            rows.sort(key=lambda r: r["chamfer"])
            rivals[x] = rows

    # 組の一覧（重複なし。v2 の字を含む組だけ）
    # 同じ組は x と rival を入れ替えた 2 通りがあるので、距離の小さい方を残す
    best_pair = {}
    for x, rows in rivals.items():
        for r in rows:
            key = tuple(sorted((x, r["rival"])))
            if info[x]["set"] == "v1" and info[r["rival"]]["set"] == "v1":
                continue
            row = {"char": x, **{k: r[k] for k in ("rival", "angle_deg", "chamfer", "rival_cover_dist",
                                                   "rival_extra_dist", "q95", "same_shape", "forced")}}
            if key not in best_pair or row["chamfer"] < best_pair[key]["chamfer"]:
                best_pair[key] = row
    pairs = sorted(best_pair.values(), key=lambda r: r["chamfer"])

    write_json(out_dir / "confusion.json", {
        "note": "x を手本、rival を angle_deg（反時計回り、02 と同じ定義）回して重ねたときの中心線の距離（中心線の長辺 = 1）。"
                "rival_cover_dist: rival の点 → x の線（小さいほど x の形の道で rival の被覆率が高い）。"
                "rival_extra_dist: x の点 → rival の線（小さいほど x の形の道で rival の余計な道が少ない）。"
                "x が姿勢 α で当たったとき、rival は α + angle_deg 付近で比べる。値は書体のうち紛らわしい方（by_font に各書体）。"
                "q95: 両方向のうち大きい方の 95 パーセンタイル距離（一画の有無・角の丸さが出る）。"
                "same_shape（chamfer < same_shape_tol かつ q95 < same_shape_q95）は同じ形（6/9・ヘ/へ）で、"
                "点の差の判定から外して地点の重複除外で扱う。",
        "fonts": stems, "angles": angles.tolist(), "same_shape_tol": cf["same_shape_tol"],
        "rivals": rivals, "pairs": pairs,
    })

    # --- 5. templates_meta.json（字ごとの型・部品・対称性・置き方・バンクの位置）
    meta_chars = {}
    for setname, chars in (("v2", v2_chars), ("v1", v1_chars)):
        for i, ch in enumerate(chars):
            pl = place[ch]
            L, b = pl["long"], pl["font_box"]
            meta_chars[ch] = {
                **{k: v for k, v in info[ch].items()},
                "group": cs.kind(ch) if setname == "v2" else "hiragana",
                "fill": fills[ch],
                "symmetry": sym[ch], "angle_unique_n": {st: unique_n[st][ch] for st in stems},
                "font_box": b, "font_place_rule": pl["rule"],
                # 枠座標 (0〜1, y 下) → フォント座標: X = cx + (x − 0.5)·scale, Y = cy − (y − 0.5)·scale
                "frame_to_font": {"scale": round(L / fills[ch], 2),
                                  "center": [round((b[0] + b[2]) / 2, 1), round((b[1] + b[3]) / 2, 1)]},
                "em_box": {st: [round(float(v), 1) for v in boxes[st][ch]] for st in stems},
                "bank": {"file_suffix": "" if setname == "v2" else tcfg["v1_suffix"], "index": i},
                "features": {st: banks[(st, setname)]["feats"][i] for st in stems},
                "parts": {st: banks[(st, setname)]["parts"][i] for st in stems},
            }
    write_json(out_dir / "templates_meta.json", {
        "fonts": stems, "primary_font": stems[fs], "angles": angles.tolist(),
        "placement": {**tcfg["placement"], "scale_by_font": place["_scale_by_font"]},
        "fill_by_type": tcfg["fill_by_type"], "v1_fill": v1_fill,
        "search_order": v2_chars, "v1_order": v1_chars,
        "chars": meta_chars,
    })

    # --- 6. 確認
    # 6a. v1 ひらがなのバンクが v1 と完全一致するか
    ref_dir = tcfg.get("v1_reference_dir")
    if ref_dir and rpath(ref_dir).exists():
        for st in stems:
            p = rpath(ref_dir) / f"{st}.npz"
            if not p.exists():
                continue
            r = np.load(p)
            b = banks[(st, "v1")]
            same = (list(r["chars"]) == list(v1_chars) and np.array_equal(r["fine"], b["fine"])
                    and np.array_equal(r["coarse"], b["coarse"]) and np.array_equal(r["coarse_zone"], b["coarse_z"]))
            log.info(f"v1 regression {st}: {'一致' if same else '不一致'}")
            if not same:
                raise SystemExit(f"v1 ひらがなのバンクが v1 と一致しません: {st}")

    # 6b. 型（設計表の予想との違い）
    diff = [(c, info[c]["type"], EXPECTED_TYPE[c]) for c in v2_chars if c in EXPECTED_TYPE and EXPECTED_TYPE[c] != info[c]["type"]]
    for g in "ABCD":
        log.info(f"type {g}: {''.join(c for c in v2_chars if info[c]['type'] == g)}")
    log.info("type 設計表と違う字: " + (", ".join(f"{c}={t}(予想{e})" for c, t, e in diff) or "なし"))
    log.info("対称（主書体）: " + ", ".join(f"{c}:{360 // sym[c][stems[fs]]}°" for c in v2_chars if sym[c][stems[fs]] > 1))
    for x, y in forced:
        r = next(r for r in rivals[x] if r["rival"] == y)
        log.info(f"pair {x}/{y}: d={r['chamfer']:.3f} q95={r['q95']:.3f} angle={r['angle_deg']:+.0f}° same={r['same_shape']}")

    # 6c. 画像
    for st in stems:
        for setname, chars in (("v2", v2_chars), ("v1", v1_chars)):
            b = banks[(st, setname)]
            contact_sheet(chars, b["glyphs"], b["skels"], b["fine_z"], dbg / f"{st}_{setname}_sheet.png")
        for ch in [c for c in "シ＋０ー" if c in v2_chars]:
            i = v2_chars.index(ch)
            rotation_sheet(banks[(st, "v2")]["coarse_z"][i], angles, dbg / f"{st}_rot_{ch}.png",
                           unique_n=unique_n[st][ch])
    b0 = {**{c: (banks[(stems[fs], "v2")], i) for i, c in enumerate(v2_chars)},
          **{c: (banks[(stems[fs], "v1")], i) for i, c in enumerate(v1_chars)}}
    for c in all_chars:
        b, i = b0[c]
        info[c]["_pts"], info[c]["_comp"] = b["pts"][i], b["comps"][i]
        info[c]["symmetry"] = sym[c][stems[fs]]
    type_sheet(v2_chars, info, dbg / "types_v2.png", label_font)
    type_sheet(v1_chars, info, dbg / "types_v1_hiragana.png", label_font)
    sp = cf.get("sheet_pairs", 48)
    confusion_sheet(ss_by_font[stems[fs]], pairs[:sp], dbg / "confusion_top.png", label_font)
    fp = [p for p in pairs if p["forced"]]
    confusion_sheet(ss_by_font[stems[fs]], fp, dbg / "confusion_forced.png", label_font)
    texts = ["アイスクリームはおいしい。", "トンネルを３つぬけた！", "シツソン・しつそん・ヘへ・リり",
             "（１２３）＋４５６％＠￥７８９０？", "「ロコ」は、ニセモノ。", "ーーーあーアー１ー・。゛゜"]
    texts = [t for t in texts if all(c in v2_chars or c in v1_chars or c == " " for c in t)]
    pts0 = {c: b0[c][0]["pts"][b0[c][1]] for c in v2_chars}
    size_sheet(meta_chars, pts0, cs.frozen_ttf, lambda c: fills[c], texts, dbg / "size_mix.png", label_font)
    log.info(f"debug: {rel(dbg)}")


if __name__ == "__main__":
    main()
