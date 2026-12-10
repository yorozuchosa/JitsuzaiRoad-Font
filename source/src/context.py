"""文脈マップ（v2）：枠の外側の道路の様子から「住宅街の格子を切り抜いただけ」かを測る。

03 が作る探索タイル（ノイズの印の道を除き、上下線を中心線にまとめた道路を 1px 線で描いたもの）と、
同じ道路集合から数え直した交差点（次数 3 以上）を入力にする。探索で字の形を当てる道路と、
周りの混み具合を測る道路を同じものにしておくことで、「格子の一部を切り抜いた」判定がぶれない。

マップは粗探索の解像度（1 文字枠 = s px）で、枠の中心の画素に値を持つ。
  dens_in    枠の中の道路画素の割合
  dens_ring  枠の外側（一辺 ring_outer_frac × 枠 の正方形から枠を除いた帯）の道路画素の割合
  grid       周辺の帯（枠の中は数えない＝字そのものの画は入れない）の「直交格子らしさ」0〜1
             = max(0, R4 − R2)。R4 / R2 は道路の線分の向き θ を 4θ / 2θ にして長さで重み付け平均した
             ベクトルの長さ（Boeing の道路方位と同じ考え方）。直交格子は R4≈1・R2≈0（2 方向が打ち消す）で高く、
             平行線だけ・1 本道は R4≈R2 で 0、向きがばらばらなら両方 0。
             （ニ・ミ のような平行な画の字が、平行な道の続く場所で下げられないようにするため）
             粗い画像の勾配で測ると、線が密な所で線どうしが混ざって向きが打ち消し合う（松山 500 m 枠でほぼ 0）ので、
             向きはベクタ（SegmentField）から測る
  ring_lines 周辺を「枠幅あたり何本の道が通るか」に直した値 = dens_ring × s / 2（線は 1px なので、
             道路率のままだと縮尺で意味が変わる。枠と同じ大きさの区画の格子で約 1、密な格子で 2 以上）
  junc_km2   周辺の交差点の密度（個/km²）
  penalty    μ × max(0, grid − g0) × min(ring_lines, ring_lines_cap)   （04a の粗スコアから引く）
"""
from __future__ import annotations

import cv2
import numpy as np


class SegmentField:
    """道路の全線分の中点・長さ・4θ の向き（探索タイルと同じ道路集合から作る）。"""

    def __init__(self, gdf):
        import shapely

        coords, idx = shapely.get_coordinates(gdf.geometry.values, return_index=True)
        same = idx[1:] == idx[:-1]
        a, b = coords[:-1][same], coords[1:][same]
        d = b - a
        L = np.hypot(d[:, 0], d[:, 1])
        th = np.arctan2(d[:, 1], d[:, 0])
        k = L > 0
        self.x = ((a[:, 0] + b[:, 0]) / 2)[k]
        self.y = ((a[:, 1] + b[:, 1]) / 2)[k]
        self.L = L[k].astype(np.float32)
        self.c = (L * np.cos(4 * th))[k].astype(np.float32)
        self.s = (L * np.sin(4 * th))[k].astype(np.float32)
        self.c2 = (L * np.cos(2 * th))[k].astype(np.float32)
        self.s2 = (L * np.sin(2 * th))[k].astype(np.float32)
        # 1px の線で描いたときの画素数 ∝ 長さ × max(|cosθ|, |sinθ|)（ring_lines を 04a と同じ尺度で測るため）
        self.Lpix = (L * np.maximum(np.abs(np.cos(th)), np.abs(np.sin(th))))[k].astype(np.float32)
        o = np.argsort(self.x)
        for n in ("x", "y", "L", "c", "s", "c2", "s2", "Lpix"):
            setattr(self, n, getattr(self, n)[o])

    def rasters(self, ox, oy, mpp, x_px, y_px, H, W):
        """タイル（左上 x_px, y_px、H×W px）の画素ごとに 長さ・長さ×(cos4θ, sin4θ, cos2θ, sin2θ) の合計を返す。"""
        x0, x1 = ox + x_px * mpp, ox + (x_px + W) * mpp
        i0, i1 = np.searchsorted(self.x, [x0, x1])
        x, y = self.x[i0:i1], self.y[i0:i1]
        ix = ((x - ox) / mpp - x_px).astype(int)
        iy = ((oy - y) / mpp - y_px).astype(int)
        ok = (ix >= 0) & (ix < W) & (iy >= 0) & (iy < H)
        flat = iy[ok] * W + ix[ok]
        out = []
        for v in (self.L, self.c, self.s, self.c2, self.s2):
            out.append(np.bincount(flat, v[i0:i1][ok], minlength=H * W).reshape(H, W).astype(np.float32))
        return out


def ring_size(s: int, ccfg: dict) -> int:
    R = int(round(ccfg["ring_outer_frac"] * s))
    return R + (R % 2 == 0)          # 奇数（中心の画素がある）


def junction_raster(jx: np.ndarray, jy: np.ndarray, shape) -> np.ndarray:
    """タイル画素座標の交差点を数え上げた画像。"""
    H, W = shape
    img = np.zeros((H, W), np.float32)
    ix, iy = jx.astype(int), jy.astype(int)
    ok = (ix >= 0) & (ix < W) & (iy >= 0) & (iy < H)
    np.add.at(img, (iy[ok], ix[ok]), 1.0)
    return img


def _box(img: np.ndarray, k: int) -> np.ndarray:
    return cv2.boxFilter(img, -1, (k, k), normalize=False, borderType=cv2.BORDER_CONSTANT)


def _pool(img: np.ndarray, f: int) -> np.ndarray:
    """f×f の画素の合計（端は 0 で埋める）。"""
    H, W = img.shape
    h, w = -(-H // f), -(-W // f)
    p = np.zeros((h * f, w * f), np.float32)
    p[:H, :W] = img
    return p.reshape(h, f, w, f).sum((1, 3))


def context_maps(mask: np.ndarray, junc: np.ndarray, orient, s: int, mpp: float, ccfg: dict) -> dict:
    """mask: 0/1 の道路（float32）、junc: 交差点の数の画像、orient: SegmentField.rasters の (L, C, S)、
    s: 枠の一辺 px、mpp: m/px。

    どの値も枠以上の大きさの箱でならした滑らかなものなので、pool_px 画素ずつまとめた粗い格子で計算して
    元の解像度に戻す（タイル 1 枚 0.23 秒 → 0.02 秒。値の差は箱の端の 1 画素ぶん）。"""
    f = int(ccfg.get("pool_px", 4))
    H, W = mask.shape
    if f > 1:
        small = context_maps_full(_pool(mask.astype(np.float32), f), _pool(junc, f),
                                  [_pool(o, f) for o in orient], s / f, mpp * f, ccfg, area_px=f * f)
        out = {k: v for k, v in small.items()}
        out["penalty"] = upsample(small["penalty"], f, (H, W))   # 探索で全画素に使うのは減点だけ
        out["_f"] = f
        return out
    out = context_maps_full(mask, junc, orient, s, mpp, ccfg)
    out["_f"] = 1
    return out


def upsample(v: np.ndarray, f: int, shape) -> np.ndarray:
    if f == 1:
        return v
    return cv2.resize(v, (v.shape[1] * f, v.shape[0] * f), interpolation=cv2.INTER_LINEAR)[:shape[0], :shape[1]]


def at(cm: dict, name: str, y, x):
    """元の解像度の画素 (y, x) での値（粗い格子のマップから読む）。"""
    f = cm["_f"]
    v = cm[name]
    if v.shape[0] * f > v.shape[0] and name != "penalty":
        return v[np.minimum(np.asarray(y) // f, v.shape[0] - 1), np.minimum(np.asarray(x) // f, v.shape[1] - 1)]
    return v[y, x]


def full(cm: dict, name: str, shape) -> np.ndarray:
    """確認画像用：元の解像度に戻したマップ。"""
    return cm[name] if name == "penalty" else upsample(cm[name], cm["_f"], shape)


def context_maps_full(mask, junc, orient, s, mpp, ccfg, area_px=1) -> dict:
    """context_maps の本体。s は枠の一辺（この格子の画素で。小数可）、area_px は 1 画素に入っている元の画素数。"""
    m = mask.astype(np.float32) / area_px
    s_full = s * np.sqrt(area_px)          # 元の解像度での枠の一辺（ring_lines の換算用）
    R = int(round(ccfg["ring_outer_frac"] * s))
    R = R + (R % 2 == 0)
    s_odd = int(round(s))
    s_odd = s_odd + (s_odd % 2 == 0)
    a_in, a_out = float(s_odd * s_odd), float(R * R)
    S_in, S_out = _box(m, s_odd), _box(m, R)
    dens_in = S_in / a_in
    dens_ring = np.clip((S_out - S_in) / (a_out - a_in), 0, 1)

    # 向きは枠の外の帯だけ（外の正方形の合計 − 枠の中の合計）
    ring = [_box(o, R) - _box(o, s_odd) for o in orient]
    M, C4, S4, C2, S2 = ring
    Mp = np.maximum(M, 1e-6)
    r4 = np.sqrt(C4 * C4 + S4 * S4) / Mp
    r2 = np.sqrt(C2 * C2 + S2 * S2) / Mp
    grid = np.where(M > 1e-6, np.clip(r4 - r2, 0, 1), 0.0).astype(np.float32)

    junc_km2 = _box(junc.astype(np.float32), R) / (a_out * mpp * mpp / 1e6)
    ring_lines = dens_ring * s_full / 2.0
    penalty = (float(ccfg["mu"]) * np.maximum(0.0, grid - float(ccfg["g0"]))
               * np.minimum(ring_lines, float(ccfg["ring_lines_cap"])))
    return {"dens_in": dens_in, "dens_ring": dens_ring, "ring_lines": ring_lines.astype(np.float32), "grid": grid,
            "junc_km2": junc_km2.astype(np.float32), "penalty": penalty.astype(np.float32)}


def context_at(field: SegmentField, jxy, cx, cy, F, ccfg: dict, tree=None, jtree=None) -> dict:
    """候補の点ごとの文脈（04b・04c 用。04a のタイルのマップと同じ定義を、ベクタから直接数える）。

    枠は軸に平行な正方形（一辺 F）、外の正方形は ring_outer_frac × F（04a の箱フィルタと同じ）。
      ring_lines = 帯の中の道の画素数 ÷ 帯の画素数 × s/2 = Σ Lpix × F ÷ (2 × 帯の面積)（m で約分）
    field と交差点 jxy（(x, y)）は、その探索が使う道路集合から作ったものを渡すこと。"""
    from scipy.spatial import cKDTree

    cx, cy, F = (np.asarray(v, float) for v in (cx, cy, F))
    if tree is None:
        tree = cKDTree(np.column_stack((field.x, field.y)))
    if jtree is None:
        jtree = cKDTree(np.column_stack(jxy)) if len(jxy[0]) else None
    k = float(ccfg["ring_outer_frac"])
    out = {n: np.zeros(len(cx), np.float32) for n in ("dens_in", "ring_lines", "grid", "junc_km2", "penalty")}
    for i in range(len(cx)):
        ho, hi = k * F[i] / 2, F[i] / 2
        idx = np.asarray(tree.query_ball_point((cx[i], cy[i]), ho * 1.4143), int)
        if len(idx):
            dx, dy = np.abs(field.x[idx] - cx[i]), np.abs(field.y[idx] - cy[i])
            outer = (dx <= ho) & (dy <= ho)
            inner = (dx <= hi) & (dy <= hi)
            ring = outer & ~inner
            Lp_in = float(field.Lpix[idx][inner].sum())
            r = idx[ring]
            M = float(field.L[r].sum())
            Lp = float(field.Lpix[r].sum())
            if M > 1e-6:
                r4 = np.hypot(field.c[r].sum(), field.s[r].sum()) / M
                r2 = np.hypot(field.c2[r].sum(), field.s2[r].sum()) / M
                out["grid"][i] = max(0.0, min(1.0, r4 - r2))
            A_ring = (2 * ho) ** 2 - (2 * hi) ** 2
            out["ring_lines"][i] = Lp * F[i] / (2 * A_ring)
            s = float(ccfg.get("_s_px", 32))
            out["dens_in"][i] = Lp_in / ((2 * hi) ** 2) * (F[i] / s)
        if jtree is not None:
            jj = np.asarray(jtree.query_ball_point((cx[i], cy[i]), ho * 1.4143), int)
            if len(jj):
                ok = (np.abs(jxy[0][jj] - cx[i]) <= ho) & (np.abs(jxy[1][jj] - cy[i]) <= ho)
                out["junc_km2"][i] = ok.sum() / ((2 * ho) ** 2 / 1e6)
    out["penalty"] = (float(ccfg["mu"]) * np.maximum(0.0, out["grid"] - float(ccfg["g0"]))
                      * np.minimum(out["ring_lines"], float(ccfg["ring_lines_cap"]))).astype(np.float32)
    return out


def colorize(v: np.ndarray, vmax: float, cmap=cv2.COLORMAP_INFERNO) -> np.ndarray:
    u = np.clip(v / max(vmax, 1e-9), 0, 1)
    return cv2.applyColorMap((u * 255).astype(np.uint8), cmap)
