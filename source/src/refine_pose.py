"""05/05b 共通: 候補の姿勢を詰める（v1 の 05 の姿勢探索をそのまま移したもの。並列プロセスで動く）。

各候補について:
  1. 候補周辺の道路だけを取り出し、「文字が正立する向き」に回した 64px 枠に描く
     （テンプレートではなく地図側を回すので、1°刻みでも補間による劣化がない）
  2. 角度 ±angle_range（1°刻み）× 縮尺 ±scale_range × 位置 ±shift_px を総当たりし、
     3値テンプレート相関が最大の姿勢を選ぶ
  3. 最良姿勢で coverage / precision / f1（64px。v1 と同じ定義の「一致度%」）と 枠内の道路の総延長 を出す
v1 のひらがな（05b の較正）は templates_meta の bank（"_v1"）のテンプレートを使う。
"""
from __future__ import annotations

import json
import math

import cv2
import numpy as np
import shapely

from common import read_roads, rpath

S = 64
G: dict = {}   # ワーカープロセス内の共有データ


def load_shared(cfg: dict, purpose: str = "search") -> dict:
    tcfg, rc = cfg["templates"], cfg["search_refine"]
    gdf = read_roads(cfg, columns=[], purpose=purpose)
    geoms = gdf.geometry.values
    tdir = rpath(tcfg["out_dir"])
    lam = float(tcfg["background_penalty"])
    meta = json.loads((tdir / "templates_meta.json").read_text(encoding="utf-8"))["chars"]
    suffixes = sorted({m.get("bank", {}).get("file_suffix", "") for m in meta.values()})
    weights, skel = {}, {}
    for fp in tcfg["fonts"]:
        stem = rpath(fp).stem
        for suf in suffixes:
            p = tdir / f"{stem}{suf}.npz"
            if not p.exists():
                continue
            d = np.load(p)
            z = d["fine_zone"]
            pos, neg = (z == 1), (z == -1)
            npos = pos.sum((-1, -2), keepdims=True).clip(min=1)
            if tcfg.get("negative_norm", "per_pixel") == "per_pixel":
                w = pos / npos - lam * neg / npos
            else:
                w = pos / npos - lam * neg / neg.sum((-1, -2), keepdims=True).clip(min=1)
            sk = json.loads((tdir / f"{stem}{suf}_skeleton.json").read_text(encoding="utf-8"))["glyphs"]
            for i, c in enumerate(d["chars"].tolist()):
                weights[(stem, c)] = w[i].astype(np.float32)
                skel[(stem, c)] = np.asarray(sk[c]["points"], np.float32)
    a = rc["angle_range_deg"]
    return {
        "geoms": geoms, "tree": shapely.STRtree(geoms),
        "weights": weights, "skel": skel,
        "dangles": np.arange(-a, a + 1e-6, rc["angle_step_deg"]),
        "scales": 1 + np.arange(-rc["scale_range"], rc["scale_range"] + 1e-6, rc["scale_step"]),
        "shift": int(rc["shift_px"]), "thick": int(rc["template_line_px"]), "tol": float(rc["match_tol_px"]),
        "w": rc["metrics"],
    }


def init_worker(cfg: dict, purpose: str = "search"):
    G.update(load_shared(cfg, purpose))


def local_coords(sh, cx, cy, R):
    idx = sh["tree"].query(shapely.box(cx - R, cy - R, cx + R, cy + R))
    if len(idx) == 0:
        return None
    coords, gi = shapely.get_coordinates(sh["geoms"][idx], return_index=True)
    return coords - (cx, cy), np.flatnonzero(np.diff(gi)) + 1


def render(coords, splits, angle_deg, Fk, size, margin, thick) -> np.ndarray:
    """中心からの相対座標(m)を、文字が正立する向き（地図上で angle 回っている分を戻す）で描く。"""
    t = math.radians(angle_deg)
    c, s = math.cos(t), math.sin(t)
    u = coords[:, 0] * c + coords[:, 1] * s
    v = -coords[:, 0] * s + coords[:, 1] * c
    col = (u / Fk + 0.5) * size + margin
    row = (0.5 - v / Fk) * size + margin
    pts = (np.column_stack((col, row)) * 16).astype(np.int32)
    img = np.zeros((size + 2 * margin, size + 2 * margin), np.uint8)
    cv2.polylines(img, np.split(pts, splits), False, 1, thick, cv2.LINE_8, 4)
    return img


def uv_to_world(u, v, angle_deg):
    t = math.radians(angle_deg)
    return u * math.cos(t) - v * math.sin(t), u * math.sin(t) + v * math.cos(t)


def frame_polygon(cx, cy, Fk, angle_deg):
    h = Fk / 2
    pts = [uv_to_world(u, v, angle_deg) for u, v in ((-h, -h), (h, -h), (h, h), (-h, h))]
    return shapely.Polygon([(cx + x, cy + y) for x, y in pts])


def evaluate(rec: dict) -> dict | None:
    """rec: char, font, cx, cy, frame_m, angle_deg（と、そのまま返す付帯の列 _keep）。"""
    sh = G
    m = sh["shift"]
    key = (rec["font"], rec["char"])
    W = sh["weights"][key]
    Fmax = rec["frame_m"] * sh["scales"].max()
    loc = local_coords(sh, rec["cx"], rec["cy"], Fmax * (0.75 + m / S))
    if loc is None:
        return None
    coords, splits = loc

    best = (-1e9, 0.0, 1.0, (m, m))
    for sc in sh["scales"]:
        Fk = rec["frame_m"] * sc
        for a in rec["angle_deg"] + sh["dangles"]:
            img = render(coords, splits, a, Fk, S, m, sh["thick"]).astype(np.float32)
            res = cv2.matchTemplate(img, W, cv2.TM_CCORR)
            _, mx, _, ml = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (mx, float(a), float(sc), ml)
    tscore, ang, sc, (dx, dy) = best
    Fk = rec["frame_m"] * sc
    du, dv = (dx - m) * Fk / S, -(dy - m) * Fk / S
    wx, wy = uv_to_world(du, dv, ang)
    cx, cy = rec["cx"] + wx, rec["cy"] + wy
    coords2 = coords - (wx, wy)

    road1 = render(coords2, splits, ang, Fk, S, 0, 1)
    pts = np.clip((sh["skel"][key] * S).astype(int), 0, S - 1)
    dist_road = cv2.distanceTransform((road1 == 0).astype(np.uint8), cv2.DIST_L2, 3)
    coverage = float(np.mean(dist_road[pts[:, 1], pts[:, 0]] <= sh["tol"]))
    sk_img = np.zeros((S, S), np.uint8)
    sk_img[pts[:, 1], pts[:, 0]] = 1
    dist_g = cv2.distanceTransform((sk_img == 0).astype(np.uint8), cv2.DIST_L2, 3)
    rp = road1 > 0
    precision = float(np.mean(dist_g[rp] <= sh["tol"])) if rp.any() else 0.0
    f1 = 2 * coverage * precision / (coverage + precision) if coverage + precision > 0 else 0.0
    w = sh["w"]
    b2 = w["beta"] ** 2
    fbeta = (1 + b2) * coverage * precision / (b2 * precision + coverage) if coverage + precision > 0 else 0.0
    final = w["w_template"] * tscore + (1 - w["w_template"]) * fbeta

    poly = frame_polygon(cx, cy, Fk, ang)
    idx = sh["tree"].query(poly)
    road_len = float(shapely.length(shapely.intersection(sh["geoms"][idx], poly)).sum()) if len(idx) else 0.0

    out = dict(rec.get("_keep", {}))
    out.update({
        "char": rec["char"], "font": rec["font"],
        "angle_deg": round(((ang + 180) % 360) - 180, 1), "scale": round(sc, 3), "frame_m": round(Fk, 1),
        "cx": cx, "cy": cy, "template_score": float(tscore), "cov64": coverage, "prec64": precision,
        "f1": f1, "density": float(rp.mean()), "road_length_m": road_len, "final64": float(final),
    })
    return out


def run_pool(cfg, recs, workers, purpose="search", desc=""):
    from concurrent.futures import ProcessPoolExecutor

    from tqdm import tqdm
    with ProcessPoolExecutor(workers, initializer=init_worker, initargs=(cfg, purpose)) as ex:
        res = list(tqdm(ex.map(evaluate, recs, chunksize=16), total=len(recs), ncols=90, mininterval=5, desc=desc))
    return [r for r in res if r]


def upright_view(sh, r, size=192, margin=32) -> np.ndarray:
    """確認画像：文字が正立する向きの道路（白）と字の線（緑）。"""
    loc = local_coords(sh, r.cx, r.cy, r.frame_m * (0.75 + margin / size))
    img = np.full((size + 2 * margin, size + 2 * margin, 3), 22, np.uint8)
    if loc is not None:
        lines = render(loc[0], loc[1], r.angle_deg, r.frame_m, size, margin, 2)
        img[lines > 0] = (235, 235, 235)
    pts = (sh["skel"][(r.font, r.char)] * size + margin).astype(int)
    ov = img.copy()
    for x, y in pts[::2]:
        cv2.circle(ov, (int(x), int(y)), 2, (80, 200, 60), -1)
    img = cv2.addWeighted(ov, 0.55, img, 0.45, 0)
    cv2.rectangle(img, (margin, margin), (margin + size - 1, margin + size - 1), (0, 140, 255), 1)
    return img
