"""部品の当てはめ（v2：04b・04c 共通）。

04a は「字の絵」と「道路の絵」の相関を全面で取るので、シ の点・！の点のような**離れた小さな部品**は
スコアにほとんど効かず、本体の画だけが合った場所が上に来る。04b・04c は逆に、道路の部品
（01b の鎖・面・交差点）から「この部品が字のこの画なら、字の枠はここ・この向き・この大きさ」という
仮説を立て、字の**部品ごとに**道路が沿っているかを確かめる。

座標の決まり（04a・05 と同じ）
  字の枠の座標 (px, py) は 0..1、y は下向き。u = (px − 0.5)·F、v = (0.5 − py)·F（m、v は上向き）
  地図上の点 = 中心 (cx, cy) + R(angle)·(u, v)。angle は 05 の render が戻す角度（度で保存）

仮説の作り方
  chain  字の部品の両端 ↔ 鎖の両端（2 点の対応で大きさ・向き・位置が決まる。逆向きも試す）
  face   字の穴 ↔ 道に囲まれた面（面積で大きさ、細長い穴なら長軸で向き、丸ければ 360°/対称 を全部）
  node   ＋ の交差点 ↔ 次数 4 の交差点（腕の向きの 4θ 平均で向き、大きさは枠幅の段を全部）

確かめ方（どれも KD 木で一度にまとめて）
  段 1  部品ごとに数点（key）だけ、道路が tol 以内にあるか。全部の部品で半分以上なければ捨てる
  段 2  部品ごとの被覆率 cov_j（字の線のうち道路が沿う割合）と、字の外接枠（少し広げた）の中の
        道路のうち字の線の上にある割合 precision。外接枠の外の道は数えない（シ の点が行き止まりの
        枝で、その根元の道が字の画の外にある、という形を許すため）
        shape = F_β(cov, precision)。最小の部品の被覆率が part_cov_min 未満なら不合格
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import cv2
import numpy as np
import pandas as pd
import shapely
from scipy.spatial import cKDTree


# ---------------------------------------------------------------- 字の部品のモデル
@dataclass
class Part:
    idx: np.ndarray           # 字の点の番号
    arc: float                # 線の長さ（枠＝1）
    chord: float              # 両端の距離
    straight: float           # chord / arc
    end_a: np.ndarray         # 両端（枠の座標）
    end_b: np.ndarray


@dataclass
class Hole:
    area: float               # 枠＝1 の面積
    centroid: np.ndarray      # 枠の座標
    elong: float              # 短軸 ÷ 長軸
    theta: float              # 長軸の向き（u, v 座標で rad）
    circ: float


@dataclass
class Glyph:
    ch: str
    pts: np.ndarray           # (N, 2) 枠の座標
    comp: np.ndarray          # (N,) 部品の番号
    parts: list
    holes: list
    sym: int                  # 回転対称の次数（1 = 対称でない）
    key: np.ndarray           # (K, 2) 段 1 の点
    key_part: np.ndarray
    full: np.ndarray          # (M, 2) 段 2 の点
    full_part: np.ndarray
    bbox: tuple               # 字の外接枠 (x0, y0, x1, y1)
    dt: np.ndarray            # 字の線からの距離（枠＝1）。RES×RES
    res: int = 128
    extra: dict = field(default_factory=dict)


def to_uv(p):
    p = np.asarray(p, float)
    return np.column_stack((p[..., 0] - 0.5, 0.5 - p[..., 1])) if p.ndim == 2 else np.array([p[0] - 0.5, 0.5 - p[1]])


def _subsample_by_part(pts, comp, n_per, rng):
    out, lab = [], []
    for c in np.unique(comp):
        idx = np.flatnonzero(comp == c)
        k = min(len(idx), n_per(len(idx)))
        sel = idx[np.linspace(0, len(idx) - 1, k).round().astype(int)] if k < len(idx) else idx
        out.append(pts[sel])
        lab.append(np.full(len(sel), c))
    return np.vstack(out), np.concatenate(lab)


def build_glyph(ch, pts, comp, sym, res=128, rng=None, render_px=512, min_piece=0.08, short_arc=0.3):
    rng = rng or np.random.default_rng(0)
    pts = np.asarray(pts, np.float64)
    comp = np.asarray(comp)
    nn = cKDTree(pts).query(pts, k=2)[0][:, 1]
    parts = []
    for c in np.unique(comp):
        idx = np.flatnonzero(comp == c)
        p = pts[idx]
        if len(p) > 400:
            sub = p[np.linspace(0, len(p) - 1, 400).astype(int)]
        else:
            sub = p
        D = np.linalg.norm(sub[:, None] - sub[None], axis=2)
        i, j = np.unravel_index(np.argmax(D), D.shape)
        chord = float(D[i, j])
        # 線の長さ＝画素数 × その部品の最近傍の間隔の平均（横線は 1 画素、斜め線は √2 画素ずつ進む）
        arc = len(p) * float(np.mean(nn[idx]))
        parts.append(Part(idx, arc, chord, min(1.0, chord / max(arc, 1e-9)), sub[i].copy(), sub[j].copy()))

    # 穴（線を少し太らせた絵の、外とつながらない背景）
    img = np.zeros((res, res), np.uint8)
    q = np.clip((pts * res).astype(int), 0, res - 1)
    img[q[:, 1], q[:, 0]] = 1
    img = cv2.dilate(img, np.ones((3, 3), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats((1 - img).astype(np.uint8), connectivity=4)
    holes = []
    for k in range(1, n):
        x, y, w, h, a = st[k]
        if x == 0 or y == 0 or x + w >= res or y + h >= res or a < 0.002 * res * res:
            continue
        ys, xs = np.nonzero(lab == k)
        P = np.column_stack(((xs + 0.5) / res, (ys + 0.5) / res))
        uv = to_uv(P)
        cov = np.cov(uv.T)
        ev, evec = np.linalg.eigh(cov)
        elong = float(np.sqrt(max(ev[0], 1e-12) / max(ev[1], 1e-12)))
        theta = float(math.atan2(evec[1, 1], evec[0, 1]))
        m = (lab == k).astype(np.uint8)
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        per = cv2.arcLength(cs[0], True) / res if cs else 1.0
        area = (a + per * res * 0.5) / (res * res)      # 太らせた分を戻す（輪郭の半画素）
        holes.append(Hole(area, P.mean(0), elong, theta, 4 * math.pi * area / max(per, 1e-9) ** 2))

    piece = split_pieces(pts, comp, render_px, min_piece)
    key, key_part = _subsample_by_part(pts, piece, lambda n: 6 if n >= 6 else n, rng)
    full, full_part = _subsample_by_part(pts, piece, lambda n: max(6, int(round(160 * n / len(pts)))), rng)
    parc = np.bincount(piece, weights=nn)                 # 画ごとの長さ（枠＝1）
    key_dir = tangents(pts, piece, key, key_part)
    full_dir = tangents(pts, piece, full, full_part)

    sk = np.ones((res, res), np.uint8)
    sk[q[:, 1], q[:, 0]] = 0
    dt = cv2.distanceTransform(sk, cv2.DIST_L2, 3) / res
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    G = Glyph(ch, pts, comp, parts, holes, int(sym), key, key_part, full, full_part, (x0, y0, x1, y1), dt, res)
    G.extra.update(piece=piece, key_dir=key_dir, full_dir=full_dir, n_pieces=int(len(np.unique(piece))),
                   key_arc=parc[key_part], full_arc=parc[full_part])
    G.extra.update(glyph_gaps(pts, comp, piece))
    G.extra.update(glyph_ends(pts, render_px))
    # 端がどの部品のものか・その部品が短いか（短い部品＝点・払いの端は、道が外へ続いていてはいけない）
    if len(G.extra["end_pts"]):
        ec = comp[G.extra["end_src"]]
        arcs = {int(c): p.arc for c, p in zip(np.unique(comp), parts)}
        G.extra["end_short"] = np.array([arcs[int(c)] < short_arc for c in ec])
    else:
        G.extra["end_short"] = np.zeros(0, bool)
    return G


def glyph_ends(pts, R, steps=(0.05, 0.08, 0.11), r=0.03):
    """線の端（つながる画素が 1 つ）から外へ、線の向きに延ばした点。道がその向きに続いていたら、
    画がそこで終わって見えない（ソ の点が長い道の一部、など）。"""
    ix = np.round(pts[:, 0] * R - 0.5).astype(int)
    iy = np.round(pts[:, 1] * R - 0.5).astype(int)
    img = np.zeros((R + 2, R + 2), np.uint8)
    img[iy + 1, ix + 1] = 1
    nb = cv2.filter2D(img, -1, np.ones((3, 3), np.float32), borderType=cv2.BORDER_CONSTANT) - img
    endm = nb[iy + 1, ix + 1] == 1
    t = cKDTree(pts)
    ep, ed, el, src = [], [], [], []
    k = 0
    for i in np.flatnonzero(endm):
        nb_i = pts[t.query_ball_point(pts[i], r)]
        if len(nb_i) < 5:
            continue
        v = pts[i] - nb_i.mean(0)
        n = np.linalg.norm(v)
        if n < 1e-6:
            continue
        v = v / n
        ep.append(pts[i] + np.outer(steps, v))
        ed.append(np.full(len(steps), math.atan2(-v[1], v[0])))
        el.append(np.full(len(steps), k))
        src.append(i)
        k += 1
    return {"end_pts": np.vstack(ep) if ep else np.zeros((0, 2)), "end_dir": np.concatenate(ed) if ed else np.zeros(0),
            "end_lab": np.concatenate(el) if el else np.zeros(0, int), "end_src": np.array(src, int)}


def glyph_gaps(pts, comp, piece, n=5):
    """離れた部品どうしのすき間（いちばん近い 2 点を結ぶ線分の中ほど n 点）と、点（ごく短い画）の中心。
    すき間を道がつないでいたら（すき間の向きに沿う道がある）、部品が離れて見えない（！ が 1 本の棒になる）。"""
    gp, gd, gl = [], [], []
    cs = np.unique(comp)
    k = 0
    for i in range(len(cs)):
        for j in range(i + 1, len(cs)):
            A, B = pts[comp == cs[i]], pts[comp == cs[j]]
            d, jj = cKDTree(B).query(A)
            ii = int(np.argmin(d))
            pa, pb = A[ii], B[jj[ii]]
            t = np.linspace(0.3, 0.7, n)[:, None]
            gp.append(pa + (pb - pa) * t)
            v = pb - pa
            gd.append(np.full(n, math.atan2(-v[1], v[0])))
            gl.append(np.full(n, k))
            k += 1
    dots = []
    for c in np.unique(piece):
        p = pts[piece == c]
        if len(p) < 10:
            dots.append(p.mean(0))
    return {"gap_pts": np.vstack(gp) if gp else np.zeros((0, 2)), "gap_dir": np.concatenate(gd) if gd else np.zeros(0),
            "gap_lab": np.concatenate(gl) if gl else np.zeros(0, int), "dots": np.array(dots).reshape(-1, 2)}


def split_pieces(pts, comp, R, min_piece):
    """部品を、線の分かれ目（3 方向以上につながる画素）で切った「画」に分ける。
    ６ なら 輪 と 尾、８ なら 上の輪 と 下の輪。短すぎる切れ端（min_piece 未満、枠＝1）は隣の画に入れる。"""
    ix = np.round(pts[:, 0] * R - 0.5).astype(int)
    iy = np.round(pts[:, 1] * R - 0.5).astype(int)
    img = np.zeros((R + 2, R + 2), np.uint8)
    img[iy + 1, ix + 1] = 1
    nb = cv2.filter2D(img, -1, np.ones((3, 3), np.float32), borderType=cv2.BORDER_CONSTANT) - img
    junc = (img > 0) & (nb >= 3)
    jd = cv2.dilate(junc.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    rest = ((img > 0) & ~jd).astype(np.uint8)
    n, lab = cv2.connectedComponents(rest, connectivity=8)
    pl = lab[iy + 1, ix + 1].astype(int)          # 0 = 分かれ目のまわり
    # 部品をまたがないよう、部品の番号と組にして番号を付け直す
    key = np.where(pl > 0, comp.astype(np.int64) * 100000 + pl, -1)
    step = 1.0 / R * 1.08
    ids, cnt = np.unique(key[key >= 0], return_counts=True)
    big = set(ids[cnt * step >= min_piece].tolist())
    out = np.full(len(pts), -1, np.int64)
    for i in big:
        out[key == i] = i
    # 部品に大きい画が無ければ、部品まるごと 1 つの画
    for c in np.unique(comp):
        m = comp == c
        if not (out[m] >= 0).any():
            out[m] = c * 100000
    # 残り（分かれ目・切れ端）は同じ部品の最も近い画へ
    todo = np.flatnonzero(out < 0)
    if len(todo):
        for c in np.unique(comp[todo]):
            t = todo[comp[todo] == c]
            src = np.flatnonzero((comp == c) & (out >= 0))
            _, j = cKDTree(pts[src]).query(pts[t])
            out[t] = out[src[j]]
    return np.unique(out, return_inverse=True)[1]


def tangents(pts, piece, P, P_piece, r=0.02):
    """P の各点での、同じ画の線の向き（u, v 座標の角度 rad。向きは 180° の不定を持つ）。"""
    out = np.zeros(len(P))
    for c in np.unique(P_piece):
        src = pts[piece == c]
        if len(src) < 10:                 # 点（！？の点）は向きを問わない
            out[P_piece == c] = np.nan
            continue
        t = cKDTree(src)
        for i in np.flatnonzero(P_piece == c):
            nb = src[t.query_ball_point(P[i], r)]
            if len(nb) < 3:
                nb = src[t.query(P[i], k=min(5, len(src)))[1]]
            d = nb - nb.mean(0)
            ev, evec = np.linalg.eigh(d.T @ d)
            dx, dy = evec[0, 1], evec[1, 1]
            out[i] = math.atan2(-dy, dx)
    return out


def load_glyphs(cfg, chars, font_idx=0):
    """字の部品モデル。v1 のひらがなは templates_meta の bank（file_suffix "_v1"）の骨格から作る。
    font_idx は templates.fonts の番号か、書体のファイル名（stem）。"""
    from common import rpath
    tc = cfg["templates"]
    stem = font_idx if isinstance(font_idx, str) else rpath(tc["fonts"][font_idx]).stem
    meta = json.loads((rpath(tc["out_dir"]) / "templates_meta.json").read_text(encoding="utf-8"))["chars"]
    banks = {}
    out = {}
    for ch in chars:
        suf = meta[ch].get("bank", {}).get("file_suffix", "")
        if suf not in banks:
            js = json.loads((rpath(tc["out_dir"]) / f"{stem}{suf}_skeleton.json").read_text(encoding="utf-8"))
            banks[suf] = (js["glyphs"], int(js["render_px"]))
        sk, render_px = banks[suf]
        g = sk[ch]
        out[ch] = build_glyph(ch, g["points"], g["comp"], meta[ch]["symmetry"][stem], render_px=render_px)
        out[ch].extra.update(type=meta[ch]["type"], flags=meta[ch]["flags"], fill=g["fill"])
    return out


# ---------------------------------------------------------------- 道路の点の索引
class RoadIndex:
    """道路の線を一定間隔の点にした KD 木を、間隔ごとに持つ（枠幅の約 1/50 の間隔を使う）。"""

    def __init__(self, gdf, spacings=(4, 16, 64, 256, 1024), frac=0.02, dir_tol_deg=30.0, k_near=4):
        self.frac = frac
        self.cos_tol = math.cos(math.radians(dir_tol_deg))
        self.k = k_near
        self.spacings = list(spacings)
        geoms = gdf.geometry.values
        L = shapely.length(geoms)
        self.levels = []
        self.line = []     # 各点がどの道（gdf の行番号）の上か（05 の道路の種類の集計用）
        for sp in self.spacings:
            n = np.maximum(np.ceil(L / sp).astype(int), 1) + 1
            li = np.repeat(np.arange(len(geoms)), n)
            first = np.r_[0, np.cumsum(n)[:-1]]
            k = np.arange(n.sum()) - np.repeat(first, n)
            d = k / np.repeat(n - 1, n) * np.repeat(L, n)
            xy = shapely.get_coordinates(shapely.line_interpolate_point(geoms[li], d))
            # 各点の道の向き（同じ線の次の点との差。最後の点は前の点との差）
            nxt = np.r_[xy[1:], xy[-1:]]
            prv = np.r_[xy[:1], xy[:-1]]
            last = np.r_[li[1:] != li[:-1], True]
            dv = np.where(last[:, None], xy - prv, nxt - xy)
            th = np.arctan2(dv[:, 1], dv[:, 0]).astype(np.float32)
            self.levels.append((xy, cKDTree(xy, balanced_tree=False, compact_nodes=False), th))
            self.line.append(li.astype(np.int32))

    def level_of(self, F):
        sp = np.asarray(self.spacings)
        want = np.asarray(F) * self.frac
        return np.clip(np.searchsorted(sp, want, side="right") - 1, 0, len(sp) - 1)


# ---------------------------------------------------------------- 姿勢と点の変換
def world_points(P, cx, cy, F, a):
    """P (M, 2) 枠の座標 → 各仮説の地図座標 (H, M, 2)。"""
    uv = to_uv(P)
    c, s = np.cos(a)[:, None], np.sin(a)[:, None]
    u = uv[None, :, 0] * F[:, None]
    v = uv[None, :, 1] * F[:, None]
    return np.stack((cx[:, None] + u * c - v * s, cy[:, None] + u * s + v * c), axis=2)


def frame_points(XY, cx, cy, F, a):
    """地図座標 (N, 2)（仮説番号 h ごと）→ 枠の座標。cx…a は各点の仮説の値。"""
    dx, dy = XY[:, 0] - cx, XY[:, 1] - cy
    c, s = np.cos(a), np.sin(a)
    u = (dx * c + dy * s) / F
    v = (-dx * s + dy * c) / F
    return np.column_stack((u + 0.5, 0.5 - v))


def hyps_df(ch, cx, cy, F, a, src, anchor):
    return pd.DataFrame({"char": ch, "cx": cx, "cy": cy, "frame_m": F, "angle": a, "src": src, "anchor": anchor})


# ---------------------------------------------------------------- 仮説
def chain_hyps(G: Glyph, chains: pd.DataFrame, Fmin, Fmax, anchor_min_arc=0.25, max_anchors=2,
               straight_tol=0.08, straight_min=0.95):
    """字の長い部品の両端 ↔ 鎖の両端。"""
    out = []
    order = sorted(range(len(G.parts)), key=lambda k: -G.parts[k].arc)
    anchors = [k for k in order if G.parts[k].arc >= anchor_min_arc][:max_anchors] or order[:1]
    ax, ay, bx, by = (chains[c].to_numpy() for c in ("ax", "ay", "bx", "by"))
    chord = chains["chord_m"].to_numpy()
    st = chains["straightness"].to_numpy()
    for k in anchors:
        p = G.parts[k]
        if p.chord < 0.05:
            continue
        if p.straight >= 0.97:
            ok_s = st >= straight_min
        else:
            ok_s = np.abs(st - p.straight) <= straight_tol
        ok = ok_s & (chord >= Fmin * p.chord) & (chord <= Fmax * p.chord)
        idx = np.flatnonzero(ok)
        if len(idx) == 0:
            continue
        ga, gb = to_uv(p.end_a), to_uv(p.end_b)
        g = gb - ga
        for rev in (False, True):
            Ax, Ay = (bx, by) if rev else (ax, ay)
            Bx, By = (ax, ay) if rev else (bx, by)
            rx, ry = Bx[idx] - Ax[idx], By[idx] - Ay[idx]
            F = np.hypot(rx, ry) / np.linalg.norm(g)
            a = np.arctan2(ry, rx) - math.atan2(g[1], g[0])
            c, s = np.cos(a), np.sin(a)
            cx = Ax[idx] - F * (ga[0] * c - ga[1] * s)
            cy = Ay[idx] - F * (ga[0] * s + ga[1] * c)
            out.append(hyps_df(G.ch, cx, cy, F, a, "chain", chains["chain_id"].to_numpy()[idx]))
    return pd.concat(out, ignore_index=True) if out else hyps_df(G.ch, *[np.zeros(0)] * 4, "chain", np.zeros(0))


def face_hyps(G: Glyph, faces: pd.DataFrame, Fmin, Fmax, elong_tol=0.25, n_round=24, round_elong=0.8):
    """字の穴 ↔ 面。faces には cx, cy, area_m2, f_elong, f_theta が要る。"""
    out = []
    if not G.holes or len(faces) == 0:
        return hyps_df(G.ch, *[np.zeros(0)] * 4, "face", np.zeros(0))
    fa = faces["area_m2"].to_numpy()
    fe = faces["f_elong"].to_numpy()
    ft = faces["f_theta"].to_numpy()
    fx, fy = faces["cx"].to_numpy(), faces["cy"].to_numpy()
    fid = faces.index.to_numpy()
    for h in G.holes:
        F = np.sqrt(fa / h.area)
        ok = (F >= Fmin) & (F <= Fmax) & (np.abs(fe - h.elong) <= elong_tol)
        idx = np.flatnonzero(ok)
        if len(idx) == 0:
            continue
        hu = to_uv(h.centroid)
        if h.elong < round_elong:
            angs = [ft[idx] - h.theta, ft[idx] - h.theta + math.pi]
            if G.sym % 2 == 0:
                angs = angs[:1]
        else:
            n = max(1, n_round // max(G.sym, 1))
            angs = [np.full(len(idx), 2 * math.pi * k / n_round) for k in range(n)]
        for a in angs:
            c, s = np.cos(a), np.sin(a)
            Fi = F[idx]
            cx = fx[idx] - Fi * (hu[0] * c - hu[1] * s)
            cy = fy[idx] - Fi * (hu[0] * s + hu[1] * c)
            out.append(hyps_df(G.ch, cx, cy, Fi, a, "face", fid[idx]))
    return pd.concat(out, ignore_index=True) if out else hyps_df(G.ch, *[np.zeros(0)] * 4, "face", np.zeros(0))


def node_hyps(G: Glyph, nodes: pd.DataFrame, frames):
    """交差点（x, y, theta4：腕の向きの 4θ 平均から出した向き）を中心に、枠幅の段ごと。"""
    out = []
    for F in frames:
        n = len(nodes)
        out.append(hyps_df(G.ch, nodes["x"].to_numpy(), nodes["y"].to_numpy(), np.full(n, float(F)),
                           nodes["theta4"].to_numpy(), "node", nodes.index.to_numpy()))
    return pd.concat(out, ignore_index=True) if out else hyps_df(G.ch, *[np.zeros(0)] * 4, "node", np.zeros(0))


# ---------------------------------------------------------------- 確かめる
def _covered(RI: RoadIndex, P, H: pd.DataFrame, tol_rel, Pdir=None, Ptol=None):
    """各仮説・各点に、道路が tol 以内に**同じ向きで**あるか (H, M) bool。
    向き（Pdir：字の線の向き、u, v 座標）を渡すと、近くの k 点のうち向きの差が dir_tol 以内のものだけ数える
    （シ の点の上を別の道が横切っているだけ、を「沿っている」と数えないため）。"""
    cx, cy, F, a = (H[c].to_numpy() for c in ("cx", "cy", "frame_m", "angle"))
    out = np.zeros((len(H), len(P)), bool)
    lv = RI.level_of(F)
    k = RI.k if Pdir is not None else 1
    for L in np.unique(lv):
        hi = np.flatnonzero(lv == L)
        xy, tree, th = RI.levels[L]
        for s0 in range(0, len(hi), 20000 // k):
            h = hi[s0:s0 + 20000 // k]
            W = world_points(P, cx[h], cy[h], F[h], a[h])
            tol = (tol_rel * F[h])[:, None] * (1.0 if Ptol is None else Ptol[None, :])
            d, j = tree.query(W.reshape(-1, 2), k=k, distance_upper_bound=float(tol.max()), workers=-1)
            if k == 1:
                out[h] = d.reshape(len(h), len(P)) <= np.broadcast_to(tol, (len(h), len(P)))
                continue
            d = d.reshape(len(h), len(P), k)
            j = j.reshape(len(h), len(P), k)
            near = d <= np.broadcast_to(tol, (len(h), len(P)))[:, :, None]
            gdir = Pdir[None, :, None] + a[h][:, None, None]
            rd = th[np.minimum(j, len(th) - 1)]
            ok = (np.abs(np.cos(rd - gdir)) >= RI.cos_tol) | np.isnan(gdir)
            out[h] = (near & ok).any(2)
    return out


def short_tol(arc, tol_rel, k=0.15, lo=0.5):
    """短い画（ソ の点・シ の点）は、許容距離を 画の長さ × k に縮める（tol の lo 倍まで）。
    点の長さに比べて tol が大きいと、すぐ近くを通るだけの道で「沿っている」になるため。"""
    return np.clip(k * np.asarray(arc) / tol_rel, lo, 1.0)


def part_cov(hit, lab):
    labs = np.unique(lab)
    return np.stack([hit[:, lab == c].mean(1) for c in labs], axis=1), labs


def stage1(RI, G: Glyph, H: pd.DataFrame, tol_rel, key_min=0.5):
    if len(H) == 0:
        return H
    hit = _covered(RI, G.key, H, tol_rel, G.extra["key_dir"], short_tol(G.extra["key_arc"], tol_rel))
    pc, _ = part_cov(hit, G.key_part)
    return H[pc.min(1) >= key_min].reset_index(drop=True)


def precision(RI, G: Glyph, H: pd.DataFrame, tol_rel, margin=0.06, whole_frame=False, min_extent=0.5,
              return_dt=False, dt_cap=0.1):
    """字の外接枠（margin だけ広げる。whole_frame なら枠全体）の中の道路のうち、字の線から tol 以内の割合。
    返り値 (precision, 枠内の道路の点の数)。return_dt なら 3 つめに「道路の点から字の線までの距離の平均」
    （枠＝1、dt_cap で頭打ち。双方向 Chamfer の 道路→字 の側）。"""
    cx, cy, F, a = (H[c].to_numpy() for c in ("cx", "cy", "frame_m", "angle"))
    if whole_frame:
        x0 = y0 = 0.0
        x1 = y1 = 1.0
    else:
        x0, y0, x1, y1 = G.bbox
        x0, y0, x1, y1 = x0 - margin, y0 - margin, x1 + margin, y1 + margin
        # 細い字（！ １）は外接枠が細すぎて、すぐ横の道を数えないので、最低 min_extent の幅にする
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        x0, x1 = min(x0, mx - min_extent / 2), max(x1, mx + min_extent / 2)
        y0, y1 = min(y0, my - min_extent / 2), max(y1, my + min_extent / 2)
    # 外接枠を囲む円で取ってから枠で絞る
    cu, cv_ = (x0 + x1) / 2 - 0.5, 0.5 - (y0 + y1) / 2
    r = 0.5 * math.hypot(x1 - x0, y1 - y0)
    prec = np.zeros(len(H))
    npt = np.zeros(len(H), int)
    mdt = np.full(len(H), dt_cap)
    lv = RI.level_of(F)
    for L in np.unique(lv):
        hi = np.flatnonzero(lv == L)
        xy, tree, _ = RI.levels[L]
        for s0 in range(0, len(hi), 5000):
            h = hi[s0:s0 + 5000]
            c, s = np.cos(a[h]), np.sin(a[h])
            qx = cx[h] + F[h] * (cu * c - cv_ * s)
            qy = cy[h] + F[h] * (cu * s + cv_ * c)
            res = tree.query_ball_point(np.column_stack((qx, qy)), r * F[h], workers=-1, return_sorted=False)
            cnt = np.array([len(x) for x in res])
            if cnt.sum() == 0:
                continue
            pid = np.concatenate([np.asarray(x, int) for x in res])
            hh = np.repeat(np.arange(len(h)), cnt)
            fp = frame_points(xy[pid], cx[h][hh], cy[h][hh], F[h][hh], a[h][hh])
            inb = (fp[:, 0] >= x0) & (fp[:, 0] <= x1) & (fp[:, 1] >= y0) & (fp[:, 1] <= y1)
            fp, hh = fp[inb], hh[inb]
            q = np.clip((fp * G.res).astype(int), 0, G.res - 1)
            dtv = G.dt[q[:, 1], q[:, 0]]
            good = dtv <= tol_rel
            n_in = np.bincount(hh, minlength=len(h))
            n_good = np.bincount(hh, weights=good, minlength=len(h))
            prec[h] = np.where(n_in > 0, n_good / np.maximum(n_in, 1), 0.0)
            npt[h] = n_in
            if return_dt:
                sdt = np.bincount(hh, weights=np.minimum(dtv, dt_cap), minlength=len(h))
                mdt[h] = np.where(n_in > 0, sdt / np.maximum(n_in, 1), dt_cap)
    if return_dt:
        return prec, npt, mdt
    return prec, npt


def dot_end(RI, dots, H, r_rel=0.08, max_ratio=1.3):
    """点（！？の点）のまわり半径 r の道の長さが、通り抜ける道（2r）より短く、何かはある（> 0.2r）か。
    行き止まりの先端・小さな切れ端なら約 r 以下、横切る道なら 2r。全部の点で満たせば 1、でなければ 0。"""
    cx, cy, F, a = (H[c].to_numpy() for c in ("cx", "cy", "frame_m", "angle"))
    ok = np.ones(len(H), bool)
    lv = RI.level_of(F)
    for L in np.unique(lv):
        hi = np.flatnonzero(lv == L)
        _, tree, _ = RI.levels[L]
        sp = RI.spacings[L]
        W = world_points(dots, cx[hi], cy[hi], F[hi], a[hi])
        r = np.repeat(r_rel * F[hi], len(dots))
        n = tree.query_ball_point(W.reshape(-1, 2), r, return_length=True, workers=-1).reshape(len(hi), len(dots))
        length = n * sp
        rr = r.reshape(len(hi), len(dots))
        ok[hi] = ((length <= max_ratio * rr) & (length >= 0.2 * rr)).all(1)
    return ok.astype(float)


def fbeta(c, p, beta):
    b2 = beta * beta
    return np.where(c + p > 0, (1 + b2) * c * p / np.maximum(b2 * p + c, 1e-9), 0.0)


def stage2(RI, G: Glyph, H: pd.DataFrame, tol_rel, beta=0.7, margin=0.06, whole_frame=False):
    if len(H) == 0:
        return H.assign(coverage=[], part_cov_min=[], precision=[], n_road_pts=[], shape=[], gap_open=[], dot_end=[],
                        end_open=[], short_end_open=[])
    hit = _covered(RI, G.full, H, tol_rel, G.extra["full_dir"], short_tol(G.extra["full_arc"], tol_rel))
    pc, labs = part_cov(hit, G.full_part)
    w = np.array([np.sum(G.full_part == c) for c in labs], float)
    cov = (pc * w).sum(1) / w.sum()
    prec, npt = precision(RI, G, H, tol_rel, margin, whole_frame)
    H = H.copy()
    gx = G.extra
    if len(gx["gap_pts"]):
        b = _covered(RI, gx["gap_pts"], H, tol_rel * 0.8, gx["gap_dir"])
        bp, _ = part_cov(b, gx["gap_lab"])
        H["gap_open"] = 1.0 - bp.max(1)          # いちばんつながっているすき間
    else:
        H["gap_open"] = 1.0
    H["dot_end"] = dot_end(RI, gx["dots"], H) if len(gx["dots"]) else 1.0
    if len(gx["end_pts"]):
        b = _covered(RI, gx["end_pts"], H, tol_rel * 0.8, gx["end_dir"])
        bp, _ = part_cov(b, gx["end_lab"])
        H["end_open"] = 1.0 - bp.mean(1)         # 端の外へ同じ向きに道が続いていない割合（端の平均）
        es = gx["end_short"]
        H["short_end_open"] = (1.0 - bp[:, es]).min(1) if es.any() else 1.0
    else:
        H["end_open"] = 1.0
        H["short_end_open"] = 1.0
    H["coverage"] = cov
    H["part_cov_min"] = pc.min(1)
    H["precision"] = prec
    H["n_road_pts"] = npt
    H["shape"] = fbeta(cov, prec, beta)
    return H


def nms(df: pd.DataFrame, key: str, radius_frac=0.5, frame_ratio=1.6):
    """同じ字で、中心が 大きい方の枠 × radius_frac 以内・枠幅の比が frame_ratio 以内なら良い方だけ残す。"""
    if len(df) == 0:
        return df
    df = df.sort_values(key, ascending=False).reset_index(drop=True)
    xy = df[["cx", "cy"]].to_numpy()
    F = df["frame_m"].to_numpy()
    tree = cKDTree(xy)
    alive = np.ones(len(df), bool)
    keep = []
    for i in range(len(df)):
        if not alive[i]:
            continue
        keep.append(i)
        nb = tree.query_ball_point(xy[i], radius_frac * F[i] * frame_ratio)
        nb = np.asarray(nb, int)
        if len(nb) == 0:
            continue
        r = np.maximum(F[nb], F[i])
        close = np.hypot(xy[nb, 0] - xy[i, 0], xy[nb, 1] - xy[i, 1]) <= radius_frac * r
        ratio = np.maximum(F[nb], F[i]) / np.minimum(F[nb], F[i])
        alive[nb[close & (ratio <= frame_ratio)]] = False
    return df.iloc[keep].reset_index(drop=True)


# ---------------------------------------------------------------- 紛らわしい字との比べ
def load_rivals(cfg, chars, top=3, sets=("v2",)):
    """02 の confusion.json から、字ごとに比べる相手（同じ形の組は除く。v2 の字だけ）。
    [(相手, 角度の差 deg)]。強制の組（シツ・ソン など）は順位に関係なく入れる。"""
    from common import rpath
    c = json.loads((rpath(cfg["templates"]["out_dir"]) / "confusion.json").read_text(encoding="utf-8"))
    out = {}
    for ch in chars:
        rs = [r for r in c["rivals"].get(ch, []) if r["rival_set"] in sets and not r["same_shape"]]
        pick = rs[:top] + [r for r in rs[top:] if r["forced"]]
        out[ch] = [(r["rival"], float(r["angle_deg"])) for r in pick]
    return out


def rival_check(RI, Gx: Glyph, rivals: dict, H: pd.DataFrame, sc: dict, font=None):
    """各候補の地点で、紛らわしい字の形も当ててみて、いちばん合う相手とその shape を返す。
    相手の姿勢は 字の角度 + 表の角度の差 ± d_angle、大きさは インクの長辺がそろう枠幅 × scales。"""
    best = np.full(len(H), 0.0)
    who = np.full(len(H), "", dtype=object)
    if len(H) == 0:
        return best, who
    ext_x = float(np.max(Gx.pts.max(0) - Gx.pts.min(0)))
    for rv, dang in rivals:
        Gr = rivals_glyph(rv, font)
        ext_r = float(np.max(Gr.pts.max(0) - Gr.pts.min(0)))
        rows = []
        for da in sc["rival_d_angle_deg"]:
            for k in sc["rival_scales"]:
                rows.append(H.assign(angle=H["angle"] + math.radians(dang + da),
                                     frame_m=H["frame_m"] * ext_x / ext_r * k, _i=np.arange(len(H))))
        R = pd.concat(rows, ignore_index=True)
        R = stage2(RI, Gr, R, sc["tol_rel"], sc["beta"], sc["bbox_margin"])
        okp = R["part_cov_min"] >= sc["part_cov_min"]
        sh = np.where(okp, R["shape"], 0.0)
        m = np.zeros(len(H))
        np.maximum.at(m, R["_i"].to_numpy(), sh)
        upd = m > best
        best[upd] = m[upd]
        who[upd] = rv
    return best, who


_RIVAL_CACHE: dict = {}


def rivals_glyph(ch, font=None):
    if font is None:
        font = next(f for f, c in _RIVAL_CACHE if c == ch)
    return _RIVAL_CACHE[(font, ch)]


def prepare_rivals(cfg, rivals: dict, font_idx=0):
    from common import rpath
    stem = font_idx if isinstance(font_idx, str) else rpath(cfg["templates"]["fonts"][font_idx]).stem
    need = sorted({r for v in rivals.values() for r, _ in v} - {c for f, c in _RIVAL_CACHE if f == stem})
    if need:
        for ch, g in load_glyphs(cfg, "".join(need), stem).items():
            _RIVAL_CACHE[(stem, ch)] = g


# ---------------------------------------------------------------- 部品の表に端・面の形を足す
def chain_ends(chains):
    g = chains.geometry.values
    # MultiLineString（まれ）は get_point が None になるので外す
    ok = shapely.get_type_id(g) == 1
    A = np.full((len(g), 2), np.nan)
    B = np.full((len(g), 2), np.nan)
    A[ok] = shapely.get_coordinates(shapely.get_point(g[ok], 0))
    B[ok] = shapely.get_coordinates(shapely.get_point(g[ok], -1))
    out = chains.assign(ax=A[:, 0], ay=A[:, 1], bx=B[:, 0], by=B[:, 1])
    return out[ok].reset_index(drop=True)


def face_shape(faces):
    """面の 2 次モーメントから 長軸の向き f_theta・細長さ f_elong（√(短/長) の固有値比）。"""
    P = faces.geometry.values
    coords, gi = shapely.get_coordinates(shapely.get_exterior_ring(P), return_index=True)
    # 輪郭の頂点を辺の長さで重み付け（面の 2 次モーメントの近似）
    same = np.r_[gi[1:] == gi[:-1], False]
    seg = np.roll(coords, -1, 0) - coords
    w = np.where(same, np.hypot(seg[:, 0], seg[:, 1]), 0.0)
    mid = coords + seg / 2
    n = len(P)
    W = np.maximum(np.bincount(gi, w, minlength=n), 1e-9)
    mx = np.bincount(gi, w * mid[:, 0], minlength=n) / W
    my = np.bincount(gi, w * mid[:, 1], minlength=n) / W
    dx, dy = mid[:, 0] - mx[gi], mid[:, 1] - my[gi]
    sxx = np.bincount(gi, w * dx * dx, minlength=n) / W
    syy = np.bincount(gi, w * dy * dy, minlength=n) / W
    sxy = np.bincount(gi, w * dx * dy, minlength=n) / W
    tr, det = sxx + syy, sxx * syy - sxy * sxy
    disc = np.sqrt(np.maximum(tr * tr / 4 - det, 0))
    l1, l2 = tr / 2 + disc, np.maximum(tr / 2 - disc, 0)
    theta = 0.5 * np.arctan2(2 * sxy, sxx - syy)
    return faces.assign(f_elong=np.sqrt(l2 / np.maximum(l1, 1e-12)), f_theta=theta)


def node_arms(g, nodes_xyz, deg_min=4, deg_max=4):
    """次数 deg_min〜deg_max の交差点と、腕の向きの 4θ 平均から出した向き theta4（rad）と腕の最短長。
    g は topology.retopo 済み（u_i, v_i）。"""
    import topology
    x, y, deg, _ = nodes_xyz
    geoms = g.geometry.values
    ui, vi = g["u_i"].to_numpy(), g["v_i"].to_numpy()
    p0, p0n = topology.coord_at(geoms, 0), topology.coord_at(geoms, 1)
    p1, p1n = topology.coord_at(geoms, -1), topology.coord_at(geoms, -2)
    L = shapely.length(geoms)
    n_id = np.concatenate((ui, vi))
    d = np.vstack((p0n - p0, p1n - p1))
    th = np.arctan2(d[:, 1], d[:, 0])
    N = len(x)
    c4 = np.bincount(n_id, np.nan_to_num(np.cos(4 * th)), minlength=N)
    s4 = np.bincount(n_id, np.nan_to_num(np.sin(4 * th)), minlength=N)
    r4 = np.hypot(c4, s4) / np.maximum(deg, 1)
    theta4 = np.arctan2(s4, c4) / 4
    armL = np.full(N, np.inf)
    np.minimum.at(armL, n_id, np.concatenate((L, L)))
    k = (deg >= deg_min) & (deg <= deg_max)
    return pd.DataFrame({"x": x[k], "y": y[k], "deg": deg[k], "theta4": theta4[k], "r4": r4[k],
                         "arm_min_m": armL[k]})


# ---------------------------------------------------------------- 確認画像
PALETTE = [(60, 90, 240), (60, 200, 240), (200, 120, 240), (90, 220, 90), (240, 160, 60), (220, 220, 220)]
def gallery_cells(df, G: dict, RI_geoms_tree, geoms, cell=200, label=None):
    """候補ごとに、まわりの道路（灰）と字の線（色）を描いた小さな絵。"""
    import vis
    cells = []
    for r in df.itertuples():
        g = G[r.char]
        F = r.frame_m
        span = F * 1.5
        s = cell / span
        img = np.full((cell, cell, 3), 18, np.uint8)
        hit = RI_geoms_tree.query(shapely.box(r.cx - span / 2, r.cy - span / 2, r.cx + span / 2, r.cy + span / 2))
        ca, sa = math.cos(r.angle), math.sin(r.angle)

        def P(xy):
            dx, dy = xy[:, 0] - r.cx, xy[:, 1] - r.cy
            u = dx * ca + dy * sa
            v = -dx * sa + dy * ca
            return (np.column_stack(((u / span + 0.5) * cell, (0.5 - v / span) * cell)) * 16).astype(np.int32)

        # 枠
        h = cell / 1.5 / 2
        c0 = cell / 2
        cv2.rectangle(img, (int(c0 - h), int(c0 - h)), (int(c0 + h), int(c0 + h)), (70, 70, 70), 1)
        # 字の線を太い暗い帯で下に描き（画ごとに色）、道路を上に白で描く
        q = ((g.pts - 0.5) / 1.5 + 0.5) * cell
        for (px, py), pl in zip(q, g.extra["piece"]):
            col = tuple(int(c * 0.55) for c in PALETTE[int(pl) % len(PALETTE)])
            cv2.circle(img, (int(px), int(py)), 3, col, -1)
        for gg in geoms[hit]:
            for part in shapely.get_parts(gg):
                cv2.polylines(img, [P(shapely.get_coordinates(part))], False, (235, 235, 235), 1, cv2.LINE_AA, 4)
        txt = label(r) if label else ""
        cells.append(vis.caption(img, txt if isinstance(txt, list) else [txt], 12))
    return cells


def sheet(cells, cols, title, path):
    import vis
    from common import imwrite
    from PIL import Image, ImageDraw
    if not cells:
        return None
    gimg = vis.grid(cells, cols)
    im = Image.new("RGB", (gimg.shape[1], gimg.shape[0] + 34), (255, 255, 255))
    im.paste(Image.fromarray(cv2.cvtColor(gimg, cv2.COLOR_BGR2RGB)), (0, 34))
    ImageDraw.Draw(im).text((8, 6), title, font=vis._font(20), fill=(20, 20, 20))
    imwrite(path, cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR))
    return path
