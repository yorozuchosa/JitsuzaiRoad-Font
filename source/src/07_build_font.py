"""Phase 3（v2.0）: JitsuzaiRoad v2.0 の TrueType フォントを組み立てる。

ひらがな（v0.1 固定 55 グリフ ＋ v2 差し替え 27 グリフ。2026-12-10 決定）
  - output/selected_hiragana_replacements.json がある場合、その 16 字（おかきそなねのはほみむめやゆよら）と
    連動する小書き（ぉゃゅょ）・濁音/半濁音（がぎぞばぱぼぽ。新 ゛ ゜ で合成）の計 27 グリフを v2 で再合成する。
  - それ以外の v0.1 ひらがな 55 グリフ（U+3041〜3096 の残り）は reference/v1/JitsuzaiRoad-Regular-v0.1.ttf
    から点の座標・メトリクスまでそのまま取り込み、回帰チェックで 1 点もずれていないことを検証する。
v2 の字（output/selected_glyphs_v2.json：カタカナ 46・数字 10・記号 14・゛゜ の 72 字）
  1. 採用地点の枠内の道路中心線を「文字が正立する向き」の探索枠座標へ変換（04c は simple 道路集合）
  2. road_filter=near_glyph でお手本の中心線の近くを通る道路片だけ残す（？ の下の点も道路から残す）
  3. templates_meta.json の frame_to_font で em 箱上の大きさ・位置に配置する
  4. 全中心線を同じ幅で太らせ → unary_union → orient → glyf
  5. 合成：小書きカタカナ（ァ〜ヶ）、カタカナ濁音/半濁音/ヴ（新 ゛゜）、ASCII 半角（0.55 / 0.60 em）

出力:
  output/font/JitsuzaiRoad-Regular.ttf
  output/font/specimen.png / specimen_mixed.png / regression_v0.1.json
  output/debug/07_build_font/<実行日時>/
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import math
from pathlib import Path

import cv2
import numpy as np
import shapely
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont
from scipy.spatial import cKDTree

from common import (ROOT, RUN_ID, Timer, archive_failure, charset, debug_run_dir, get_logger, load_config, read_roads,
                    rel, rpath, write_json)

log = get_logger("07_font")

DESCRIPTION = ("Hiragana, katakana, digits and symbols traced from real road networks in Japan found in OpenStreetMap. "
               "Glyph data: ODbL 1.0, Map data © OpenStreetMap contributors.")

# ひらがなの小書き・濁音・半濁音マップ（差し替え親文字からの連動合成用）
HIRA_SMALL = dict(zip("ぁぃぅぇぉっゃゅょゎ", "あいうえおつやゆよわ"))
HIRA_VOICED = dict(zip("がぎぐげござじずぜぞだぢづでどばびぶべぼゔ", "かきくけこさしすせそたちつてとはひふへほう"))
HIRA_SEMI = dict(zip("ぱぴぷぺぽ", "はひふへほ"))


# ---------------------------------------------------------------- 道路 → フォント座標の中心線
class Roads:
    """(地方, purpose) ごとの道路を必要になったときだけ読む（直近 2 つを保持）。"""

    def __init__(self, config_path):
        self.config_path, self.d = config_path, {}

    def get(self, region: str, purpose: str = "search"):
        key = (region, purpose)
        if key not in self.d:
            if len(self.d) >= 2:
                self.d.pop(next(iter(self.d)))
            cfg = load_config(self.config_path, region)
            g = read_roads(cfg, columns=[], purpose=purpose).geometry.values
            self.d[key] = (g, shapely.STRtree(g))
        return self.d[key]


def to_font(xy: np.ndarray, cx, cy, F, angle_deg, fc) -> np.ndarray:
    """UTM 座標 → 探索枠のフォント座標（[0,1000]×[descent, ascent]、文字が正立する向き）。"""
    t = math.radians(angle_deg)
    dx, dy = xy[:, 0] - cx, xy[:, 1] - cy
    u = dx * math.cos(t) + dy * math.sin(t)
    v = -dx * math.sin(t) + dy * math.cos(t)
    upm, mid = fc["upm"], (fc["ascent"] + fc["descent"]) / 2
    return np.column_stack((upm / 2 + u / F * upm, mid + v / F * upm))


def skeleton_font(pts01: np.ndarray, fc) -> np.ndarray:
    return np.column_stack((pts01[:, 0] * fc["upm"], fc["ascent"] - pts01[:, 1] * fc["upm"]))


def _skeleton_tangents(sk: np.ndarray) -> tuple[cKDTree, np.ndarray]:
    """スケルトン各点の局所接線ベクトル（k 近傍の主成分）を返す。"""
    kd = cKDTree(sk)
    k = min(9, len(sk))
    _, idx = kd.query(sk, k=k)
    if k == 1:
        idx = idx[:, None]
    tans = np.zeros((len(sk), 2), float)
    for i in range(len(sk)):
        pts = sk[idx[i]] - sk[idx[i]].mean(0)
        if len(pts) >= 2:
            _, _, vt = np.linalg.svd(pts, full_matrices=False)
            tans[i] = vt[0]
    return kd, tans


def _piece_metrics(p, kd: cKDTree, tans: np.ndarray, tol: float) -> tuple[float, float, float, float, float]:
    """道路片 p の (0.6*tol 内割合, 0.8*tol 内割合, スケルトン接線との cos 平均, 始端距離, 終端距離)。"""
    n = max(3, int(p.length / 5))
    s = shapely.get_coordinates(shapely.line_interpolate_point(p, np.linspace(0, p.length, n)))
    d, nn = kd.query(s)
    seg = np.diff(s, axis=0)
    seg_len = np.linalg.norm(seg, axis=1, keepdims=True)
    seg_u = seg / np.maximum(seg_len, 1e-9)
    cos_a = np.abs(np.sum(seg_u * tans[nn[:-1]], axis=1))
    return float(np.mean(d <= 0.6 * tol)), float(np.mean(d <= 0.8 * tol)), float(np.mean(cos_a)), float(d[0]), float(d[-1])


def _connected_groups(lines: list, snap_dist: float = 8.0) -> list[list]:
    """端点や線が snap_dist 以内で接する LineString どうしを連結グループにまとめる。"""
    n = len(lines)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        for j in range(i + 1, n):
            if shapely.distance(lines[i], lines[j]) <= snap_dist:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(lines[i])
    return list(groups.values())


def _is_redundant_parallel(p, keep_u, max_dist: float = 40.0, max_len: float = 260.0) -> bool:
    """すでに採用した線群 keep_u のすぐ脇（<= max_dist）を並走して太り・塊を作る短い道路片かどうか。"""
    if p.length >= max_len:
        return False
    ts = np.linspace(0.15, 0.85, max(5, int(p.length / 10))) * p.length
    s_int = shapely.points(shapely.get_coordinates(shapely.line_interpolate_point(p, ts)))
    return float(np.mean(shapely.distance(s_int, keep_u) <= max_dist)) >= 0.70


def load_manual_override_rot(fc: dict) -> dict[str, float]:
    """output/font/manual_glyph_overrides.json があれば {char: rot_deg} を返す。"""
    p = rpath(fc["out_dir"]) / "manual_glyph_overrides.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {ch: float(entry.get("rot_deg", 0.0)) for ch, entry in (data.get("glyphs") or {}).items()
            if entry.get("rot_deg")}


def load_manual_overrides(fc: dict) -> dict[str, list]:
    """output/font/manual_glyph_overrides.json があれば {char: [LineString, ...]} を返す（探索枠座標）。"""
    p = rpath(fc["out_dir"]) / "manual_glyph_overrides.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for ch, entry in (data.get("glyphs") or {}).items():
        lines = []
        for coords in (entry.get("strokes") or []):
            if len(coords) >= 2:
                ln = shapely.LineString(coords)
                if not ln.is_empty and ln.length > 0.5:
                    lines.append(ln)
        if lines:
            out[ch] = lines
    return out


def glyph_centerlines(g: dict, roads: Roads, skel01: np.ndarray | None, comp: np.ndarray | None, fc: dict,
                      purpose: str = "search", ignore_override: bool = False):
    """採用地点 g の道路中心線（探索枠座標の LineString 群）。(残す線, 枠内の全線) を返す。"""
    geoms, tree = roads.get(g["region"], purpose)
    F = g["frame_m"]
    R = F * 0.75
    idx = tree.query(shapely.box(g["cx"] - R, g["cy"] - R, g["cx"] + R, g["cy"] + R))
    lines = []
    for geom in geoms[idx]:
        c = shapely.get_coordinates(geom)
        lines.append(shapely.LineString(to_font(c, g["cx"], g["cy"], F, g["angle_deg"], fc)))
    box = shapely.box(0, fc["descent"], fc["upm"], fc["ascent"])
    inframe = [p for ln in lines for p in shapely.get_parts(shapely.intersection(ln, box))
               if p.geom_type == "LineString" and p.length > 0]
    if not ignore_override:
        ov = load_manual_overrides(fc).get(g.get("char"))
        if ov:
            log.info(f"  「{g.get('char')}」は手動調整オーバーライド（{len(ov)} 本）を適用")
            return ov, inframe
    if fc["road_filter"] == "all" or skel01 is None:
        return inframe, inframe

    tol = float(fc["near_glyph_tol"])
    sk = skeleton_font(skel01, fc)
    zone = shapely.buffer(shapely.multipoints(sk), tol, quad_segs=4)
    noded = shapely.unary_union(inframe)            # 交差点で切る
    pieces = [p for p in shapely.get_parts(shapely.intersection(noded, zone))
              if p.geom_type == "LineString" and not p.is_empty and p.length > 0]
    merged = list(shapely.get_parts(shapely.line_merge(shapely.MultiLineString(pieces)))) if pieces else []
    kd, tans = _skeleton_tangents(sk)

    dot_cids = set()
    if comp is not None:
        for cid in np.unique(comp):
            if int(np.sum(comp == cid)) < 15:
                dot_cids.add(int(cid))

    # 段 1：向きの一致（cos）を含めて文字の線に沿う道路片を候補化し、長い・近い線から貪欲に採用
    #       （並走する側道・ランプの重複による塊や、端の飛び出し枝・横切る枝を落とす）
    cands = []
    for p in merged:
        if p.length < 1e-3:
            continue
        n60, n80, mcos, d0, d1 = _piece_metrics(p, kd, tans, tol)
        is_dot_near = any(shapely.distance(p, shapely.multipoints(sk[comp == cid])) <= tol for cid in dot_cids)
        cos_ok = is_dot_near or mcos >= 0.55
        ok = (
            (n60 >= 0.70 and cos_ok)
            or (p.length >= fc["min_piece_factor"] * tol and n60 >= 0.50 and cos_ok)
            or (p.length >= 2.0 * tol and n80 >= 0.55 and mcos >= 0.65)
            or (p.length >= 1.3 * tol and n80 >= 0.72 and mcos >= 0.75)
            or (p.length >= 40.0 and n80 >= 0.75 and mcos >= 0.78 and max(d0, d1) < 0.92 * tol)
        )
        if ok:
            n = max(3, int(p.length / 5))
            s = shapely.get_coordinates(shapely.line_interpolate_point(p, np.linspace(0, p.length, n)))
            d, _ = kd.query(s)
            cands.append((p, float(np.mean(d)), mcos, is_dot_near))

    sk_pts = shapely.points(sk)
    covered = np.zeros(len(sk), bool)
    cands.sort(key=lambda x: -(x[0].length * (1.0 - x[1] / (tol * 1.5)) * (0.5 + 0.5 * x[2])))
    keep = []
    for p, _, mcos, is_dot_near in cands:
        d_sk = shapely.distance(sk_pts, p)
        hits = d_sk <= 0.85 * tol
        new_hits = hits & (~covered)
        n_hits = int(np.sum(hits))
        n_new = int(np.sum(new_hits))
        frac_new = n_new / max(n_hits, 1)
        if keep and not is_dot_near:
            keep_u = shapely.unary_union(keep)
            if _is_redundant_parallel(p, keep_u) and (n_new < 16 or frac_new < 0.30):
                continue
        is_bridge = False
        if keep and p.length >= 40.0 and mcos >= 0.70:
            p0, p1 = shapely.Point(p.coords[0]), shapely.Point(p.coords[-1])
            pmid = shapely.line_interpolate_point(p, 0.5, normalized=True)
            keep_u = shapely.unary_union(keep)
            if (shapely.distance(p0, keep_u) <= 10.0 and shapely.distance(p1, keep_u) <= 10.0
                    and shapely.distance(pmid, keep_u) >= 28.0):
                is_bridge = True
        if is_dot_near or n_new >= 15 or (n_new >= 6 and frac_new >= 0.30) or is_bridge:
            keep.append(p)
            covered |= (d_sk <= 0.65 * tol)

    # 1 部品文字で本体から切り離された孤立片（サの下の切れ端・のの外側道路・８の微小ゴミ等）を除く
    # ただしスケルトンど真ん中（n60 >= 0.85：め・ね の左画など）は残す
    n_skel_comps = len(np.unique(comp)) if comp is not None else 1
    if n_skel_comps == 1 and len(keep) >= 2:
        groups = _connected_groups(keep, snap_dist=8.0)
        if len(groups) > 1:
            g_lens = [sum(ln.length for ln in grp) for grp in groups]
            tot_len = sum(g_lens)
            filtered = []
            for grp, gl in zip(groups, g_lens):
                if gl < 75.0:
                    continue
                if gl < 300.0 and gl < 0.14 * tot_len:
                    ds = np.concatenate([
                        kd.query(shapely.get_coordinates(
                            shapely.line_interpolate_point(ln, np.linspace(0, ln.length, max(3, int(ln.length / 5))))
                        ))[0]
                        for ln in grp
                    ])
                    if float(np.mean(ds <= 0.6 * tol)) < 0.85:
                        continue
                filtered.extend(grp)
            if filtered:
                keep = filtered

    # 段 2：段 1 で未カバーのまま残った画（道路がお手本から 45〜90 単位ほど外へふくらむ箇所）を
    #       未カバー領域に限って向きの一致する道路で補完する（1 部品文字は本体と接する道のみ採用）
    if len(sk) >= 15:
        if keep:
            keep_u = shapely.unary_union(keep)
            uncov = shapely.distance(sk_pts, keep_u) > tol
        else:
            uncov = np.ones(len(sk), bool)
        if comp is not None:
            for cid in dot_cids:
                uncov &= (comp != cid)
        if int(np.sum(uncov)) >= 10:
            sk_u = sk[uncov]
            kd_u, tans_u = _skeleton_tangents(sk_u)
            tol_gap = 90.0
            gap_zone = shapely.buffer(shapely.multipoints(sk_u), tol_gap, quad_segs=4)
            rem = shapely.difference(noded, shapely.buffer(shapely.unary_union(keep), 1.0)) if keep else noded
            gpcs = [p for p in shapely.get_parts(shapely.intersection(rem, gap_zone))
                    if p.geom_type == "LineString" and not p.is_empty and p.length > 0]
            gmerged = list(shapely.get_parts(shapely.line_merge(shapely.MultiLineString(gpcs)))) if gpcs else []
            gcands = []
            for p in gmerged:
                if p.length < 45.0:
                    continue
                _, n80u, mcosu, _, _ = _piece_metrics(p, kd_u, tans_u, tol_gap)
                if n80u >= 0.55 and mcosu >= 0.65:
                    gcands.append((p, n80u, mcosu))
            gcands.sort(key=lambda x: -(x[0].length * x[2]))
            sk_u_pts = shapely.points(sk_u)
            cov_u = np.zeros(len(sk_u), bool)
            for p, _, _ in gcands:
                d_u = shapely.distance(sk_u_pts, p)
                new_u = (d_u <= 0.9 * tol_gap) & (~cov_u)
                n_new_u = int(np.sum(new_u))
                if keep:
                    keep_u = shapely.unary_union(keep)
                    if _is_redundant_parallel(p, keep_u) and n_new_u < 16:
                        continue
                    if n_skel_comps == 1 and shapely.distance(p, keep_u) > 20.0 and p.length < 320.0:
                        continue
                if n_new_u >= 12:
                    keep.append(p)
                    cov_u |= (d_u <= tol_gap)

    # 段 3：？ の下の点など、ごく小さい独立点部品（comp）が落ちた場合、
    #       点の中心付近（0.45 * tol）を通る実在道路片だけを切り出して残す（2026-12-10 決定 A3）
    if g.get("char") == "？" and comp is not None:
        for cid in dot_cids:
            c_sk = sk[comp == cid]
            dot_pt = shapely.multipoints(c_sk)
            if keep and min(shapely.distance(p, dot_pt) for p in keep) <= 0.6 * tol:
                continue
            tight = shapely.buffer(dot_pt, 0.45 * tol, quad_segs=4)
            dot_pcs = [p for p in shapely.get_parts(shapely.intersection(noded, tight))
                       if p.geom_type == "LineString" and p.length > 1.0]
            if dot_pcs:
                keep.extend(dot_pcs)
                log.info(f"  「？」の下の点部品を実在道路から保持（{len(dot_pcs)} 片・延長 {sum(p.length for p in dot_pcs):.1f} 単位）")

    return keep, inframe


# ---------------------------------------------------------------- 中心線 → アウトライン
def outline(lines, fc, broken=False, stroke_units: float | None = None):
    """中心線を同じ太さで太らせ、統合して輪郭の向きをそろえた Polygon のリスト（broken=True なら壊した版）。"""
    r = (fc["stroke_units"] if stroke_units is None else stroke_units) / 2
    if not lines:
        return []
    if broken:
        out = []
        for i, ln in enumerate(lines):
            for p in shapely.get_parts(shapely.buffer(ln, r, quad_segs=6)):
                p = shapely.geometry.polygon.orient(p, 1.0 if i % 2 else -1.0)
                out.append(p)
        return out
    u = shapely.unary_union(shapely.buffer(np.asarray(lines, dtype=object), r, quad_segs=6))
    u = shapely.simplify(u, fc["simplify_units"])
    return [shapely.geometry.polygon.orient(p, -1.0) for p in shapely.get_parts(u) if p.area > 1]


def draw_ttglyph(polys):
    pen = TTGlyphPen(None)
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            pts = np.round(np.asarray(ring.coords)[:-1]).astype(int)
            keep = np.ones(len(pts), bool)
            keep[1:] = np.any(pts[1:] != pts[:-1], axis=1)
            pts = pts[keep]
            if len(pts) >= 3 and np.any(pts[0] != pts[-1]):
                pen.moveTo(tuple(map(int, pts[0])))
                for q in pts[1:]:
                    pen.lineTo(tuple(map(int, q)))
                pen.closePath()
    return pen.glyph()


def affine(lines, scale, src_c, dst_c, rot_deg=0.0):
    t = math.radians(rot_deg)
    R = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]]) * scale
    out = []
    for ln in lines:
        c = np.asarray(ln.coords) - src_c
        out.append(shapely.LineString(c @ R.T + dst_c))
    return out


def fit_lines(lines, box, center):
    """線群を、外接矩形の長辺が box・中心が center になるよう縦横同じ比率で移す。"""
    allc = np.vstack([np.asarray(l.coords) for l in lines])
    lo, hi = allc.min(0), allc.max(0)
    s = box / max(float((hi - lo).max()), 1e-9)
    return affine(lines, s, (lo + hi) / 2, np.asarray(center, float))


def apply_frame_to_font(lines: list, f2f: dict | None, fc: dict) -> list:
    """探索枠座標 [0,1000]×[-120,880] の中心線を、templates_meta.json の frame_to_font で em 箱へ移す。"""
    if not lines or not f2f:
        return lines
    mid = np.array([fc["upm"] / 2, (fc["ascent"] + fc["descent"]) / 2], float)
    sc = float(f2f["scale"]) / float(fc["upm"])
    dst = np.asarray(f2f["center"], float)
    return affine(lines, sc, mid, dst)


# ---------------------------------------------------------------- v0.1 のひらがな（固定）
def replaced_hiragana_set(repl_base: set[str]) -> set[str]:
    """差し替えるひらがな親文字から、連動して再合成する全ひらがな（親＋小書き＋濁音/半濁音）を返す。"""
    out = set(repl_base)
    for sm, big in HIRA_SMALL.items():
        if big in repl_base:
            out.add(sm)
    for v, b in HIRA_VOICED.items():
        if b in repl_base:
            out.add(v)
    for v, b in HIRA_SEMI.items():
        if b in repl_base:
            out.add(v)
    return out


def load_frozen(cs, fc, exclude_chars: set[str] | None = None) -> dict:
    """v0.1 の .ttf から、固定するコードポイントのグリフをそのまま取り出す。{cp: (glyph 名, Glyph, (送り幅, lsb))}"""
    excl = exclude_chars or set()
    v1 = TTFont(str(cs.frozen_ttf))
    got = (v1["head"].unitsPerEm, v1["hhea"].ascent, v1["hhea"].descent)
    if got != (fc["upm"], fc["ascent"], fc["descent"]):
        raise SystemExit(f"v0.1 の upm/ascent/descent {got} が config.font と違います（取り込む輪郭の位置がずれる）")
    glyf, hmtx = v1["glyf"], v1["hmtx"]
    out = {}
    for cp, name in sorted(v1.getBestCmap().items()):
        if cs.is_frozen(cp) and chr(cp) not in excl:
            g = glyf[name]
            if g.isComposite():
                raise SystemExit(f"{name} が複合グリフです（部品ごとの取り込みは未対応）")
            out[cp] = (name, copy.deepcopy(g), hmtx[name])
    return out


def glyph_signature(font: TTFont, name: str):
    """輪郭の点の座標・輪郭の区切り・オンカーブの印（= 形を決めるもの全部）。"""
    glyf = font["glyf"]
    g = glyf[name]
    if g.numberOfContours == 0:
        return (), (), ()
    coords, ends, flags = g.getCoordinates(glyf)
    return tuple(map(tuple, coords)), tuple(ends), tuple(int(f) & 1 for f in flags)


def verify_frozen(v1_path: Path, out_path: Path, cs, dbg: Path, exclude_chars: set[str] | None = None) -> dict:
    """v0.1 と出来上がりの .ttf で、固定したグリフが 1 点もずれていないかを確かめる。"""
    excl = exclude_chars or set()
    a, b = TTFont(str(v1_path)), TTFont(str(out_path))
    ca, cb = a.getBestCmap(), b.getBestCmap()
    rows, bad = [], []
    for cp, na in sorted(ca.items()):
        if not cs.is_frozen(cp) or chr(cp) in excl:
            continue
        nb = cb.get(cp)
        sa = glyph_signature(a, na)
        sb = glyph_signature(b, nb) if nb else None
        r = {"char": chr(cp), "cp": f"U+{cp:04X}", "points": len(sa[0]),
             "sha1": hashlib.sha1(repr(sa).encode()).hexdigest()[:12],
             "same_shape": sa == sb, "same_metrics": bool(nb) and a["hmtx"][na] == b["hmtx"][nb]}
        rows.append(r)
        if not (r["same_shape"] and r["same_metrics"]):
            bad.append(r["char"])

    text = "".join(r["char"] for r in rows)
    imgs = []
    for p in (v1_path, out_path):
        f = ImageFont.truetype(io.BytesIO(Path(p).read_bytes()), 64)
        im = Image.new("L", (64 * 12 + 20, 64 * ((len(text) + 11) // 12) * 5 // 4 + 20), 0)
        d = ImageDraw.Draw(im)
        for i in range(0, len(text), 12):
            d.text((10, 10 + (i // 12) * 80), text[i:i + 12], font=f, fill=255)
        imgs.append(np.asarray(im))
    diff_px = int(np.count_nonzero(imgs[0] != imgs[1]))
    Image.fromarray(np.hstack([imgs[0], np.full((imgs[0].shape[0], 8), 128, np.uint8), imgs[1]])).save(
        dbg / "regression_v0.1_vs_v2.png")
    return {"v1_ttf": rel(v1_path), "out_ttf": rel(out_path), "checked": len(rows),
            "replaced_excluded": "".join(sorted(excl)), "mismatch": bad,
            "render_diff_pixels": diff_px, "ok": not bad and diff_px == 0, "glyphs": rows}


# ---------------------------------------------------------------- v2 の字＋差し替えひらがなの中心線
def load_all_skeletons(cfg: dict) -> dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]:
    tcfg = cfg["templates"]
    tdir = rpath(tcfg["out_dir"])
    v1_suf = tcfg.get("v1_suffix", "_v1")
    out = {}
    for fp in tcfg["fonts"]:
        st = rpath(fp).stem
        for suf in ("", v1_suf):
            p = tdir / f"{st}{suf}_skeleton.json"
            if not p.exists():
                continue
            sk = json.loads(p.read_text(encoding="utf-8"))["glyphs"]
            for c, v in sk.items():
                pts = np.asarray(v["points"], np.float32)
                comp = np.asarray(v["comp"], int) if "comp" in v else np.zeros(len(pts), int)
                out[(st, c)] = (pts, comp)
    return out


def extract_centerlines(glyph_list: list[dict], cfg: dict, config_path, dbg: Path,
                        apply_f2f: bool, sheet_name: str, order_chars: str) -> dict[str, list]:
    fc = cfg["font"]
    tdir = rpath(cfg["templates"]["out_dir"])
    meta = json.loads((tdir / "templates_meta.json").read_text(encoding="utf-8"))["chars"]
    skels = load_all_skeletons(cfg)
    fun_purpose = cfg["search_fun"]["roads"]
    roads = Roads(config_path)

    center, items = {}, []
    for g in sorted(glyph_list, key=lambda x: (x["region"], x.get("route", ""))):
        ch = g["char"]
        purpose = fun_purpose if g.get("route") == "04c" else "search"
        sk_pair = skels.get((g["font"], ch))
        pts = sk_pair[0] if sk_pair else None
        comp = sk_pair[1] if sk_pair else None
        keep_raw, allc_raw = glyph_centerlines(g, roads, pts, comp, fc, purpose=purpose)
        f2f = meta.get(ch, {}).get("frame_to_font") if apply_f2f else None
        keep = apply_frame_to_font(keep_raw, f2f, fc)
        allc = apply_frame_to_font(allc_raw, f2f, fc)
        sk_disp = None
        if pts is not None:
            sk_f = skeleton_font(pts, fc)
            if f2f:
                mid = np.array([fc["upm"] / 2, (fc["ascent"] + fc["descent"]) / 2], float)
                sc = float(f2f["scale"]) / float(fc["upm"])
                sk_f = (sk_f - mid) * sc + np.asarray(f2f["center"], float)
            sk_disp = sk_f
        center[ch] = keep
        tot = sum(l.length for l in allc)
        items.append((ch, keep, allc, sk_disp, f"使用{sum(l.length for l in keep) / max(tot, 1):.0%}"))
    items.sort(key=lambda t: order_chars.index(t[0]) if t[0] in order_chars else 999)
    if items:
        debug_sheet(items, fc, dbg / sheet_name)
    return center


def ref_ink_boxes(ref_ttf: Path, chars, fc) -> dict:
    """お手本書体での字の外接矩形（このフォントの単位に換算。{字: (x0, y0, x1, y1, 送り幅)}）。"""
    f = TTFont(str(ref_ttf))
    k = fc["upm"] / f["head"].unitsPerEm
    cmap, glyf, hmtx = f.getBestCmap(), f["glyf"], f["hmtx"]
    out = {}
    for ch in chars:
        n = cmap.get(ord(ch))
        if n is None:
            continue
        g = glyf[n]
        if g.numberOfContours == 0:
            continue
        out[ch] = (g.xMin * k, g.yMin * k, g.xMax * k, g.yMax * k, hmtx[n][0] * k)
    return out


def ascii_lines(lines, a: str, full: str, adv: int, boxes: dict, fc) -> list:
    """全角の字 full の中心線から、ASCII の字 a の中心線を作る（縦横同率縮小・太さは後で同じ幅に）。"""
    allc = np.vstack([np.asarray(l.coords) for l in lines])
    lo, hi = allc.min(0), allc.max(0)
    r = fc["stroke_units"] / 2
    bx0, by0, bx1, by1, badv = boxes[a]
    fx0, fy0, fx1, fy1, _ = boxes[full]
    s = min((by1 - by0) / max(fy1 - fy0, 1e-9), (bx1 - bx0) / max(fx1 - fx0, 1e-9))
    w = max(float(hi[0] - lo[0]), 1e-9)
    s = min(s, (adv - 2 * r - 40) / w)
    dst = np.array([adv / 2 + ((bx0 + bx1) / 2 - badv / 2) * adv / badv, (by0 + by1) / 2])
    return affine(lines, s, (lo + hi) / 2, dst)


def compose(v2_center: dict, hira_center: dict, cs, cfg, boxes: dict) -> dict:
    """v2 探索字＋差し替えひらがなから、小書き・濁音・半濁音・ASCII を合成する。"""
    fc = cfg["font"]
    mid = np.array([fc["upm"] / 2, (fc["ascent"] + fc["descent"]) / 2])
    out = dict(v2_center)
    out.update(hira_center)

    sk = fc["small_kana"]
    # 小書きカタカナ
    for small, big in cs.small.items():
        if big in v2_center and v2_center[big]:
            out[small] = affine(v2_center[big], sk["scale"], mid, np.array(sk["center"], float))
    # 差し替えひらがなの小書き（ゃゅょ）
    for small, big in HIRA_SMALL.items():
        if big in hira_center and hira_center[big]:
            out[small] = affine(hira_center[big], sk["scale"], mid, np.array(sk["center"], float))

    vc = fc["voiced"]
    shift = mid + np.array(vc["base_shift"], float)
    for marks, kata_tbl, hira_tbl in (("゛", cs.voiced, HIRA_VOICED), ("゜", cs.semi, HIRA_SEMI)):
        if marks not in v2_center or not v2_center[marks]:
            continue
        mk = fit_lines(v2_center[marks], vc["mark_box"] * (1.0 if marks == "゛" else 0.8), vc["mark_center"])
        # カタカナ濁音・半濁音・ヴ
        for v, b in kata_tbl.items():
            if b in v2_center and v2_center[b]:
                out[v] = affine(v2_center[b], vc["base_scale"], mid, shift) + mk
        # 差し替えひらがなの濁音・半濁音（がぎぞばぱぼぽ。新 ゛゜ で合成）
        for v, b in hira_tbl.items():
            if b in hira_center and hira_center[b]:
                out[v] = affine(hira_center[b], vc["base_scale"], mid, shift) + mk

    # ASCII 半角
    for a, full in cs.ascii_map.items():
        if full in v2_center and v2_center[full] and a in boxes and full in boxes:
            out[a] = ascii_lines(v2_center[full], a, full, cs.advance(a), boxes, fc)
    return out


# ---------------------------------------------------------------- フォント組み立て
def gname(ch):
    return f"uni{ord(ch):04X}"


def notdef_glyph():
    pen = TTGlyphPen(None)
    for x0, y0, x1, y1, cw in ((60, -100, 940, 860, True), (110, -50, 890, 810, False)):
        pts = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)] if cw else [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        pen.moveTo(pts[0])
        for q in pts[1:]:
            pen.lineTo(q)
        pen.closePath()
    return pen.glyph()


def build_ttf(path: Path, glyphs: dict, cmap: dict, metrics: dict, cfg, suffix=""):
    fc = cfg["font"]
    cs = charset(cfg)
    upm = fc["upm"]
    empty = TTGlyphPen(None).glyph
    allg = {".notdef": notdef_glyph(), "space": empty(), "uni3000": empty(), **glyphs}
    order = list(allg)
    cmap = {0x20: "space", 0x3000: "uni3000", **cmap}
    met = {".notdef": cs.full_advance, "space": cs.space_advance, "uni3000": cs.full_advance, **metrics}

    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(allg)
    glyf = fb.font["glyf"]
    ymax = max((getattr(glyf[g], "yMax", 0) for g in order), default=upm)
    ymin = min((getattr(glyf[g], "yMin", 0) for g in order), default=0)
    hm = {}
    for g in order:
        m = met[g]
        hm[g] = tuple(m) if isinstance(m, (tuple, list)) else (int(m), getattr(glyf[g], "xMin", 0))
    fb.setupHorizontalMetrics(hm)
    fb.setupHorizontalHeader(ascent=fc["ascent"], descent=fc["descent"])
    fam = fc["family"] + suffix
    ver = fc["version"]
    fb.setupNameTable({
        "copyright": fc["copyright"],
        "familyName": {"en": fam, "ja": fc["family_ja"] + suffix},
        "styleName": "Regular",
        "uniqueFontIdentifier": f"{fam}-Regular;{ver};{RUN_ID}",
        "fullName": {"en": f"{fam} Regular", "ja": f"{fc['family_ja']}{suffix} Regular"},
        "psName": f"{fam}-Regular",
        "version": f"Version {float(ver):.3f}",
        "description": DESCRIPTION,
        "licenseDescription": f"{fc['license']}. Glyph shapes are derived from OpenStreetMap data "
                              "(© OpenStreetMap contributors, ODbL 1.0, https://www.openstreetmap.org/copyright).",
        "licenseInfoURL": "https://openfontlicense.org",
    })
    fb.setupOS2(sTypoAscender=fc["ascent"], sTypoDescender=fc["descent"], sTypoLineGap=0,
                usWinAscent=max(ymax, fc["ascent"]), usWinDescent=max(-ymin, -fc["descent"]),
                sxHeight=500, sCapHeight=fc["ascent"], fsType=0, achVendID="NONE",
                ulCodePageRange1=(1 << 0) | (1 << 17))
    fb.font["OS/2"].recalcUnicodeRanges(fb.font)
    fb.setupPost()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))
    return path


# ---------------------------------------------------------------- 画像
def render_text_img(ttf: Path, lines, size=96, pad=30, bg=(244, 242, 236), fg=(27, 26, 23), width=None):
    font = ImageFont.truetype(io.BytesIO(ttf.read_bytes()), size)
    lab = ImageFont.truetype(io.BytesIO((ROOT / "data/raw/fonts/BIZUDGothic-Regular.ttf").read_bytes()), 20)
    h = pad * 2 + sum(size * 1.28 if not t.startswith("#") else 38 for t in lines)
    W = width or int(pad * 2 + max(len(t) for t in lines) * size)
    img = Image.new("RGB", (W, int(h)), bg)
    d = ImageDraw.Draw(img)
    y = pad
    for t in lines:
        if t.startswith("#"):
            d.text((pad, y + 8), t[1:], font=lab, fill=(100, 96, 88))
            y += 38
        else:
            d.text((pad, y), t, font=font, fill=fg)
            y += size * 1.28
    return img


def debug_sheet(items, fc, path, cell=240):
    from vis import caption, grid
    cells = []
    s = cell / fc["upm"]
    for ch, keep, allc, sk, info in items:
        img = np.full((cell, cell, 3), 20, np.uint8)
        def P(c):
            return np.column_stack((c[:, 0] * s, (fc["ascent"] - c[:, 1]) * s))
        for ln in allc:
            cv2.polylines(img, [(P(np.asarray(ln.coords)) * 16).astype(np.int32)], False, (90, 90, 90), 2, cv2.LINE_AA, 4)
        for ln in keep:
            cv2.polylines(img, [(P(np.asarray(ln.coords)) * 16).astype(np.int32)], False, (255, 220, 80), 3, cv2.LINE_AA, 4)
        if sk is not None:
            for x, y in P(sk)[::4]:
                cv2.circle(img, (int(x), int(y)), 1, (80, 80, 255), -1)
        cells.append(caption(img, [f"「{ch}」 {info}"], 14))
    cv2.imencode(".png", grid(cells, 8))[1].tofile(str(path))


def specimen_rows(cmap_chars: set, cs, repl_set: set[str]) -> list:
    def have(s):
        return "".join(c for c in s if c in cmap_chars or c == " ")

    hira_head = (f"#ひらがな（v0.1 固定 {46 - len(repl_set & set(cs.v1_base))} 字 ＋ v2 差し替え {len(repl_set & set(cs.v1_base))} 字）"
                 if repl_set else "#ひらがな（v0.1 で固定）")
    rows = []
    groups = [
        (hira_head, ["あいうえおかきくけこ", "さしすせそたちつてと", "なにぬねのはひふへほ", "まみむめもやゆよらり",
                     "るれろわをん"]),
        ("#ひらがなの濁音・半濁音・小書き", ["がぎぐげござじずぜぞ", "だぢづでどばびぶべぼ", "ぱぴぷぺぽゔ",
                                   "ぁぃぅぇぉっゃゅょゎ"]),
        ("#カタカナ（46 字）", [cs.groups["katakana"][i:i + 10] for i in range(0, len(cs.groups["katakana"]), 10)]),
        ("#カタカナの濁音・半濁音・小書き", ["".join(cs.voiced)[:10], "".join(cs.voiced)[10:20],
                                     "".join(cs.voiced)[20:] + "".join(cs.semi),
                                     "".join(cs.small)]),
        ("#数字・記号・濁点（全角）", [cs.groups["digits"],
                                 (cs.groups["symbols"] + cs.groups["marks"])[:10],
                                 (cs.groups["symbols"] + cs.groups["marks"])[10:]]),
        ("#半角（ASCII：0.55 / 0.60 em）", ["".join(cs.ascii_map)]),
    ]
    for head, lines in groups:
        body = [t for t in (have(x) for x in lines) if t.strip()]
        if body:
            rows += [head] + body
    return rows


def mixed_sample_rows() -> list[str]:
    return [
        "#全角・半角・ひらがな・カタカナ・数字・記号 混在サンプル",
        "にほんの どうろ で できた フォント (2026)!",
        "カタカナ46じ + すうじ 0123456789 + きごう !?%@+()¥",
        "「シツソン」も「6と9」も、ぜんぶ べつの みち!",
        "ほっかいどう 3318メートル「ー」・なかさつない 1800メートル「!」",
        "やまなし なんぶちょう「?」、いばらき しろさと「@」",
        "かがやき・ぱぴぷぺぽ・ヴァイオリン・ラーメン 850¥ (100%)",
        "がぎぐげご ざじずぜぞ ばびぶべぼ ぱぴぷぺぽ ぉゃゅょ",
        "ァィゥェォッャュョヮヵヶ  ０１２３４５６７８９",
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--selected", default=None, help="v2 の選定結果（省略時 config.review.selected_out）")
    ap.add_argument("--hiragana-replacements", default=None,
                    help="差し替えるひらがな JSON（省略時 output/selected_hiragana_replacements.json があれば使用）")
    ap.add_argument("--no-hiragana-replace", action="store_true", help="ひらがな差し替えを使わず v0.1 全固定にする")
    ap.add_argument("--broken-demo", action="store_true", help="失敗例 C（穴あき・反転グリフ）の比較画像も作る")
    args = ap.parse_args()

    cfg = load_config(args.config)
    fc = cfg["font"]
    cs = charset(cfg)
    out_dir = rpath(fc["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    dbg = debug_run_dir(cfg, "07_build_font")

    # ---- ひらがな差し替え（存在すれば読み込む）
    hira_repl_path = None if args.no_hiragana_replace else rpath(
        args.hiragana_replacements or "output/selected_hiragana_replacements.json")
    hira_repl_glyphs = []
    if hira_repl_path and hira_repl_path.exists():
        hira_repl_glyphs = json.loads(hira_repl_path.read_text(encoding="utf-8")).get("glyphs", [])
    repl_base = {g["char"] for g in hira_repl_glyphs}
    repl_all = replaced_hiragana_set(repl_base)
    if repl_all:
        log.info(f"ひらがな差し替え: 親 {len(repl_base)} 字（{''.join(sorted(repl_base))}）→ 派生込み {len(repl_all)} グリフ")

    glyphs, cmap, metrics = {}, {}, {}

    # ---- ひらがな：v0.1 から固定分（82 - 27 = 55 グリフ）をそのまま取り込む
    frozen = load_frozen(cs, fc, exclude_chars=repl_all)
    for cp, (name, g, m) in frozen.items():
        glyphs[name], cmap[cp], metrics[name] = g, name, m
    log.info(f"v0.1 から {len(frozen)} グリフを固定取り込み（{rel(cs.frozen_ttf)}）")

    # ---- v2 の字＋差し替えひらがな
    sel_path = rpath(args.selected or cfg["review"]["selected_out"])
    all_lines = {}
    if sel_path.exists():
        sel = json.loads(sel_path.read_text(encoding="utf-8"))
        with Timer(log, "v2 centerlines"):
            v2_center = extract_centerlines(sel["glyphs"], cfg, args.config, dbg, apply_f2f=True,
                                            sheet_name="centerlines_v2.png", order_chars=cs.search)
        hira_center = {}
        if hira_repl_glyphs:
            with Timer(log, "hiragana replacement centerlines"):
                hira_center = extract_centerlines(hira_repl_glyphs, cfg, args.config, dbg, apply_f2f=False,
                                                  sheet_name="centerlines_hiragana_repl.png", order_chars=cs.v1_base)
        ref = rpath(cfg["templates"]["fonts"][0])
        boxes = ref_ink_boxes(ref, list(cs.ascii_map) + list(cs.ascii_map.values()), fc)
        all_lines = compose(v2_center, hira_center, cs, cfg, boxes)
        with Timer(log, "outlines"):
            for c, ls in all_lines.items():
                if cs.is_frozen(ord(c)) and c not in repl_all:
                    raise SystemExit(f"{c} は v0.1 で固定する字です（上書き禁止）")
                name = gname(c)
                # 単独の ゛・゜ や 、。 は極端に小さいので、線幅だけわずかに細くして潰れを防ぐ（既定は stroke_units）
                sw = 54.0 if c in ("゛", "゜") else None
                glyphs[name], cmap[ord(c)], metrics[name] = draw_ttglyph(outline(ls, fc, stroke_units=sw)), name, cs.advance(c)
        log.info(f"v2 の字 {len(v2_center)} ＋ 差し替えひらがな {len(hira_center)} → 合成込み {len(all_lines)} グリフ")
    else:
        log.warning(f"v2 の選定結果がまだありません（{rel(sel_path)}）→ ひらがなだけの土台を作ります")

    ttf = build_ttf(out_dir / f"{fc['family']}-Regular.ttf", glyphs, cmap, metrics, cfg)
    log.info(f"wrote {rel(ttf)}  ({ttf.stat().st_size / 1024:.0f} KB, {len(glyphs)} glyphs + 3)")

    # ---- 回帰チェック（固定した v0.1 ひらがな 56 グリフの完全一致）
    rep = verify_frozen(cs.frozen_ttf, ttf, cs, dbg, exclude_chars=repl_all)
    write_json(out_dir / "regression_v0.1.json", rep)
    write_json(dbg / "regression_v0.1.json", rep)
    log.info(f"回帰チェック: 固定 {rep['checked']} グリフ  不一致 {len(rep['mismatch'])}  描画の差 {rep['render_diff_pixels']} px"
             f"  → {'OK' if rep['ok'] else 'NG'}")

    # ---- 見本（全グリフ＆全角半角混在）
    img = render_text_img(ttf, specimen_rows({chr(c) for c in cmap}, cs, repl_all), size=92, width=1360)
    img.save(out_dir / "specimen.png")
    img.save(dbg / "specimen.png")
    img_mix = render_text_img(ttf, mixed_sample_rows(), size=58, width=1880)
    img_mix.save(out_dir / "specimen_mixed.png")
    img_mix.save(dbg / "specimen_mixed.png")

    # ---- 失敗例 C
    if args.broken_demo and all_lines:
        demo = "".join(c for c in "ネヌメ＠％８" if c in all_lines)
        bad = {}
        for c, ls in all_lines.items():
            n = gname(c)
            bad[n] = draw_ttglyph(outline(ls, fc, broken=True))
        bttf = build_ttf(out_dir / "broken" / f"{fc['family']}-BrokenDemo.ttf", bad,
                         {ord(c): gname(c) for c in all_lines}, {gname(c): cs.advance(c) for c in all_lines},
                         cfg, suffix="BrokenDemo")
        a = render_text_img(bttf, ["#修正前：unary_union・orient なし（交差点が穴あき・反転）", demo], 200, width=1400)
        b = render_text_img(ttf, ["#修正後：統合して輪郭の向きをそろえた", demo], 200, width=1400)
        both = Image.new("RGB", (1400, a.height + b.height), (244, 242, 236))
        both.paste(a, (0, 0))
        both.paste(b, (0, a.height))
        p = dbg / "broken_before_after.png"
        both.save(p)
        archive_failure(cfg, p, "font_broken", "フォント化で交差点が穴あき・反転したグリフ（修正前／修正後）",
                        {"script": "07_build_font", "chars": demo})
    log.info(f"debug: {rel(dbg)}")
    if not rep["ok"]:
        raise SystemExit(f"回帰チェック NG：v0.1 と違うグリフ {''.join(rep['mismatch'])}")


if __name__ == "__main__":
    main()
