"""Phase 3: 目視選定した実在道路から TrueType フォント（JitsuzaiRoad-Regular.ttf）を作る。

入力  output/selected_glyphs.json（06 --apply の結果）と各地方の道路 GeoParquet
処理
  1. 各文字の採用地点で、文字枠内の道路中心線を「文字が正立する向き」のフォント座標へ変換
     （文字枠 1 辺 = 1000 単位。枠の大きさに関係なく同じ太さで描けるよう、中心線のまま扱う）
  2. road_filter=near_glyph なら、お手本の中心線の近くを通る道路片だけ残す（横切るだけの道は捨てる）
  3. 全中心線を同じ幅で太らせ → unary_union で 1 つの面に統合 → 輪郭の向きを統一（orient）→ glyf
拡張（自動合成）
  濁点 ゛ = 全国から探した「並走する短い直線道路 2 本」、半濁点 ゜・句点 。= ロータリー、読点 、= 短い曲がった道
  小書き ぁぃぅぇぉっゃゅょゎ = 大きい字の中心線を縮小してから同じ太さで描く
出力  output/font/
  JitsuzaiRoad-Regular.ttf / specimen.png / parts_selected.json / README.txt / OFL.txt
  JitsuzaiRoad-Font-v<version>.zip   配布用（ODbL 4.6 条に従い、元データと再現スクリプトを同梱）

  --broken-demo  失敗例 C：unary_union と orient を省いた「穴あき・反転グリフ」の比較画像を
                 failures/font_broken/ に退避（壊れた .ttf は output/font/broken/ に置き、配布しない）
  --search-parts 濁点・句読点用パーツの全国探索をやり直す（既定は結果キャッシュを使う）
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import math
import shutil
import time
import zipfile
from pathlib import Path

import cv2
import geopandas as gpd
import numpy as np
import pyproj
import shapely
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from PIL import Image, ImageDraw, ImageFont
from scipy.spatial import cKDTree

from common import ROOT, RUN_ID, Timer, archive_failure, debug_run_dir, get_logger, load_config, rel, rpath, write_json

log = get_logger("07_font")

VOICED = dict(zip("がぎぐげござじずぜぞだぢづでどばびぶべぼゔ", "かきくけこさしすせそたちつてとはひふへほう"))
SEMI = dict(zip("ぱぴぷぺぽ", "はひふへほ"))


def load_refine():
    spec = importlib.util.spec_from_file_location("refine05", ROOT / "src" / "05_search_refine.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- 道路 → フォント座標の中心線
class Roads:
    """地方ごとの道路を必要になったときだけ読む（直近 2 地方を保持）。"""

    def __init__(self, config_path):
        self.config_path, self.d = config_path, {}

    def get(self, region):
        if region not in self.d:
            if len(self.d) >= 2:
                self.d.pop(next(iter(self.d)))
            cfg = load_config(self.config_path, region)
            g = gpd.read_parquet(rpath(cfg["data"]["filtered_out"]), columns=["geometry"]).geometry.values
            self.d[region] = (g, shapely.STRtree(g))
        return self.d[region]


def to_font(xy: np.ndarray, cx, cy, F, angle_deg, fc) -> np.ndarray:
    """UTM 座標 → フォント座標（文字枠 [0,1000]×[descent, ascent]、文字が正立する向き）。"""
    t = math.radians(angle_deg)
    dx, dy = xy[:, 0] - cx, xy[:, 1] - cy
    u = dx * math.cos(t) + dy * math.sin(t)
    v = -dx * math.sin(t) + dy * math.cos(t)
    upm, mid = fc["upm"], (fc["ascent"] + fc["descent"]) / 2
    return np.column_stack((upm / 2 + u / F * upm, mid + v / F * upm))


def skeleton_font(pts01: np.ndarray, fc) -> np.ndarray:
    return np.column_stack((pts01[:, 0] * fc["upm"], fc["ascent"] - pts01[:, 1] * fc["upm"]))


def glyph_centerlines(g: dict, roads: Roads, skel01: np.ndarray, fc: dict):
    """採用地点 g の道路中心線（フォント座標の LineString 群）。(残す線, 枠内の全線) を返す。"""
    geoms, tree = roads.get(g["region"])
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
    if fc["road_filter"] == "all" or skel01 is None:
        return inframe, inframe

    tol = float(fc["near_glyph_tol"])
    sk = skeleton_font(skel01, fc)
    zone = shapely.buffer(shapely.multipoints(sk), tol, quad_segs=4)
    noded = shapely.unary_union(inframe)            # 交差点で切る
    pieces = [p for p in shapely.get_parts(shapely.intersection(noded, zone)) if p.geom_type == "LineString"]
    merged = shapely.get_parts(shapely.line_merge(shapely.MultiLineString(pieces))) if pieces else []
    kd = cKDTree(sk)
    keep = []
    for p in merged:
        n = max(2, int(p.length / 5))
        s = shapely.get_coordinates(shapely.line_interpolate_point(p, np.linspace(0, p.length, n)))
        d, _ = kd.query(s)
        near = float(np.mean(d <= 0.6 * tol))
        # 文字の線に沿っている片だけ残す（横切るだけ・枝分かれの根元だけの短い片は捨てる）
        if near >= 0.7 or (p.length >= fc["min_piece_factor"] * tol and near >= 0.5):
            keep.append(p)
    return keep, inframe


# ---------------------------------------------------------------- 中心線 → アウトライン
def outline(lines, fc, broken=False):
    """中心線を同じ太さで太らせ、統合して輪郭の向きをそろえた Polygon のリスト（broken=True なら壊した版）。"""
    r = fc["stroke_units"] / 2
    if not lines:
        return []
    if broken:
        # 失敗例 C：線ごとに太らせたまま重ね、向きもそろえない（交差点で巻き方向が打ち消し合って穴が開く）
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


# ---------------------------------------------------------------- 濁点・句読点パーツの全国探索
def _straightness(coords, offs):
    start, end = coords[offs[:-1]], coords[offs[1:] - 1]
    chord = np.linalg.norm(end - start, axis=1)
    return start, end, chord


def search_parts(cfg, config_path) -> dict:
    pc = cfg["font"]["parts"]
    found = {"roundabout": [], "tick_pair": [], "comma": []}
    for region in cfg["regions"]:
        rc = load_config(config_path, region)
        p = rpath(rc["data"]["filtered_out"])
        if not p.exists():
            continue
        with Timer(log, f"parts [{region}]"):
            g = gpd.read_parquet(p, columns=["geometry", "highway"])
            geoms = g.geometry.values
            L = shapely.length(geoms)
            coords, gi = shapely.get_coordinates(geoms, return_index=True)
            offs = np.concatenate(([0], np.cumsum(np.bincount(gi, minlength=len(geoms)))))
            start, end, chord = _straightness(coords, offs)
            closed = chord < 0.01
            npts = np.diff(offs)
            loc = coords - start[gi]           # 面積計算は各 way の始点基準で（UTM の大きな値のままだと桁落ちする）
            inv = pyproj.Transformer.from_crs(rc["data"]["crs"], "EPSG:4326", always_xy=True)

            def rec(kind, score, lines_xy, center, extra=None):
                lon, lat = inv.transform(center[0], center[1])
                return {"kind": kind, "score": float(score), "region": region, "crs": rc["data"]["crs"],
                        "cx": float(center[0]), "cy": float(center[1]), "lon": float(lon), "lat": float(lat),
                        "lines": [np.round(np.asarray(l) - center, 2).tolist() for l in lines_xy], **(extra or {})}

            # --- ロータリー（閉じた円い道）
            m = closed & (L >= pc["roundabout_len_m"][0]) & (L <= pc["roundabout_len_m"][1]) & (npts >= 8)
            same = gi[:-1] == gi[1:]
            cr = loc[:-1, 0] * loc[1:, 1] - loc[1:, 0] * loc[:-1, 1]
            area = 0.5 * np.abs(np.bincount(gi[:-1][same], weights=cr[same], minlength=len(geoms)))
            circ = 4 * math.pi * area / np.maximum(L, 1e-9) ** 2
            ok = np.flatnonzero(m & (circ >= pc["roundabout_min_circularity"]))
            for i in ok[np.argsort(-circ[ok])][:300]:
                c = coords[offs[i]:offs[i + 1]]
                found["roundabout"].append(rec("roundabout", circ[i], [c], c[:-1].mean(0),
                                               {"diameter_m": round(float(L[i] / math.pi), 1),
                                                "highway": g["highway"].iloc[i]}))

            # --- 並走する短い直線 2 本（濁点）
            st = np.where(L > 0, chord / np.maximum(L, 1e-9), 0)
            m = (~closed) & (L >= pc["tick_len_m"][0]) & (L <= pc["tick_len_m"][1]) & (st >= pc["tick_min_straightness"])
            ti = np.flatnonzero(m)
            mid = (start[ti] + end[ti]) / 2
            d = (end[ti] - start[ti]) / chord[ti, None]
            ang = np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 180
            pairs = set()
            rmax = pc["tick_len_m"][1] * pc["tick_perp_ratio"][1]
            for a0 in range(0, 180, 5):
                sel = np.flatnonzero(((ang - a0) % 180) < pc["tick_max_angle_diff_deg"] * 2)
                if len(sel) < 2:
                    continue
                pr = cKDTree(mid[sel]).query_pairs(rmax, output_type="ndarray")
                if len(pr):
                    pairs.update(map(tuple, np.sort(sel[pr], axis=1).tolist()))
            if pairs:
                P = np.array(sorted(pairs))
                a, b = P[:, 0], P[:, 1]
                da = np.abs(((ang[a] - ang[b]) + 90) % 180 - 90)
                La, Lb = L[ti[a]], L[ti[b]]
                Lm, ratio = (La + Lb) / 2, np.minimum(La, Lb) / np.maximum(La, Lb)
                dv = mid[b] - mid[a]
                along = np.abs(np.sum(dv * d[a], 1))
                perp = np.abs(dv[:, 0] * d[a, 1] - dv[:, 1] * d[a, 0])
                ok = ((da <= pc["tick_max_angle_diff_deg"]) & (ratio >= 0.75)
                      & (along / Lm <= pc["tick_max_along_ratio"])
                      & (perp / Lm >= pc["tick_perp_ratio"][0]) & (perp / Lm <= pc["tick_perp_ratio"][1]))
                score = (1 - 0.3 * da / pc["tick_max_angle_diff_deg"] - np.abs(perp / Lm - 0.55)
                         - along / Lm - 0.5 * (1 - ratio))
                k = np.flatnonzero(ok)
                for j in k[np.argsort(-score[k])][:300]:
                    ia, ib = ti[a[j]], ti[b[j]]
                    ca, cb = coords[offs[ia]:offs[ia + 1]], coords[offs[ib]:offs[ib + 1]]
                    found["tick_pair"].append(rec("tick_pair", score[j], [ca, cb], (mid[a[j]] + mid[b[j]]) / 2,
                                                  {"length_m": round(float(Lm[j]), 1),
                                                   "gap_m": round(float(perp[j]), 1)}))

            # --- 短い弓なりの道（読点）
            m = ((~closed) & (L >= pc["comma_len_m"][0]) & (L <= pc["comma_len_m"][1])
                 & (st >= pc["comma_straightness"][0]) & (st <= pc["comma_straightness"][1]) & (npts >= 5))
            ci = np.flatnonzero(m)
            rng = np.random.default_rng(0)
            for i in rng.choice(ci, min(len(ci), 20000), replace=False) if len(ci) else []:
                c = coords[offs[i]:offs[i + 1]]
                v = c[-1] - c[0]
                n = np.array([-v[1], v[0]]) / np.linalg.norm(v)
                sd = (c - c[0]) @ n
                if np.all(sd >= -0.5) or np.all(sd <= 0.5):     # 一方向にだけふくらむ（S 字でない）
                    k = int(np.argmax(np.abs(sd)))
                    pos = float(np.linalg.norm(c[k] - c[0]) / np.linalg.norm(v))
                    sag = float(np.abs(sd).max() / np.linalg.norm(v))
                    if 0.3 <= pos <= 0.7:
                        found["comma"].append(rec("comma", 1 - abs(sag - 0.14) * 4 - abs(pos - 0.5), [c],
                                                  c.mean(0), {"length_m": round(float(L[i]), 1)}))
        del g, geoms, coords
    for k in found:
        found[k].sort(key=lambda r: -r["score"])
        found[k] = found[k][:200]
    ref = load_refine()
    adm = ref.load_admin(cfg)
    for k, lst in found.items():
        if lst:
            import pandas as pd
            df = ref.reverse_geocode(pd.DataFrame([{"lon": r["lon"], "lat": r["lat"]} for r in lst]), adm)
            for r, pref, muni in zip(lst, df["prefecture"], df["municipality"]):
                r["prefecture"], r["municipality"] = pref, muni
    return found


def pick_distinct(lst, n, used_xyz, min_m=1000):
    out = []
    for r in lst:
        la, lo = math.radians(r["lat"]), math.radians(r["lon"])
        x = 6371008.8 * np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
        if all(np.linalg.norm(x - u) >= min_m for u in used_xyz):
            out.append(r)
            used_xyz.append(x)
            if len(out) >= n:
                break
    return out


def part_lines(r, box, center, rot_target=None):
    """パーツ（メートル座標）を回して、最大寸法 box 単位・中心 center のフォント座標の線にする。"""
    ls = [np.asarray(l, float) for l in r["lines"]]
    rot = 0.0
    if rot_target is not None:
        v = ls[0][-1] - ls[0][0]
        rot = rot_target - math.degrees(math.atan2(v[1], v[0]))

        def rotated(dr):
            t = math.radians(rot + dr)
            R = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
            return [l @ R.T for l in ls]

        # 線の傾きは同じまま 180° 回した場合と比べ、
        # 濁点は 2 本目が右に、読点はふくらみが右上に来る向きを選ぶ（裏返しはしない）
        cand = []
        for dr in (0.0, 180.0):
            rl = rotated(dr)
            if r["kind"] == "tick_pair":
                key = float((rl[1].mean(0) - rl[0].mean(0))[0])
            else:
                key = float(np.sum(rl[0].mean(0) - (rl[0][0] + rl[0][-1]) / 2))
            cand.append((key, dr))
        rot += max(cand)[1]
    t = math.radians(rot)
    R = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
    ls = [l @ R.T for l in ls]
    allc = np.vstack(ls)
    lo, hi = allc.min(0), allc.max(0)
    s = box / max(hi - lo)
    c0 = (lo + hi) / 2
    return [shapely.LineString((l - c0) * s + center) for l in ls], rot


# ---------------------------------------------------------------- フォント組み立て
def gname(ch):
    return f"uni{ord(ch):04X}"


def build_ttf(path: Path, outlines: dict, cfg, suffix=""):
    fc = cfg["font"]
    order = [".notdef", "space", "uni3000"] + [gname(c) for c in outlines]
    cmap = {0x20: "space", 0x3000: "uni3000", **{ord(c): gname(c) for c in outlines}}
    glyphs = {}
    pen = TTGlyphPen(None)
    for ring in ((60, -100, 940, 860), (110, -50, 890, 810)):
        x0, y0, x1, y1 = ring
        pts = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)] if ring[0] == 60 else [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        pen.moveTo(pts[0])
        for q in pts[1:]:
            pen.lineTo(q)
        pen.closePath()
    glyphs[".notdef"] = pen.glyph()
    glyphs["space"] = TTGlyphPen(None).glyph()
    glyphs["uni3000"] = TTGlyphPen(None).glyph()
    for c, polys in outlines.items():
        glyphs[gname(c)] = draw_ttglyph(polys)

    upm = fc["upm"]
    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    glyf = fb.font["glyf"]
    ymax = max((getattr(glyf[g], "yMax", 0) for g in order), default=upm)
    ymin = min((getattr(glyf[g], "yMin", 0) for g in order), default=0)
    fb.setupHorizontalMetrics({g: (upm, getattr(glyf[g], "xMin", 0)) for g in order})
    fb.setupHorizontalHeader(ascent=fc["ascent"], descent=fc["descent"])
    fam = fc["family"] + suffix
    ver = fc["version"]
    names = {
        "copyright": fc["copyright"],
        "familyName": {"en": fam, "ja": fc["family_ja"] + suffix},
        "styleName": "Regular",
        "uniqueFontIdentifier": f"{fam}-Regular;{ver};{RUN_ID}",
        "fullName": {"en": f"{fam} Regular", "ja": f"{fc['family_ja']}{suffix} Regular"},
        "psName": f"{fam}-Regular",
        "version": f"Version {float(ver):.3f}",
        "description": "Hiragana glyphs traced from real road networks in Japan found in OpenStreetMap. "
                       "Glyph data: ODbL 1.0, Map data © OpenStreetMap contributors.",
        "licenseDescription": f"{fc['license']}. Glyph shapes are derived from OpenStreetMap data "
                              "(© OpenStreetMap contributors, ODbL 1.0, https://www.openstreetmap.org/copyright).",
        "licenseInfoURL": "https://openfontlicense.org",
    }
    fb.setupNameTable(names)
    fb.setupOS2(sTypoAscender=fc["ascent"], sTypoDescender=fc["descent"], sTypoLineGap=0,
                usWinAscent=max(ymax, fc["ascent"]), usWinDescent=max(-ymin, -fc["descent"]),
                sxHeight=500, sCapHeight=fc["ascent"], fsType=0, achVendID="NONE",
                ulCodePageRange1=(1 << 17))
    fb.font["OS/2"].recalcUnicodeRanges(fb.font)
    fb.setupPost()
    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(path))
    return path


# ---------------------------------------------------------------- 画像
def render_text_img(ttf: Path, lines, size=96, pad=30, bg=(18, 20, 24), fg=(235, 240, 245), width=None):
    font = ImageFont.truetype(io.BytesIO(ttf.read_bytes()), size)
    lab = ImageFont.truetype(io.BytesIO((ROOT / "data/raw/fonts/BIZUDGothic-Regular.ttf").read_bytes()), 22)
    h = pad * 2 + sum(size * 1.25 if not t.startswith("#") else 40 for t in lines)
    W = width or int(pad * 2 + max(len(t) for t in lines) * size)
    img = Image.new("RGB", (W, int(h)), bg)
    d = ImageDraw.Draw(img)
    y = pad
    for t in lines:
        if t.startswith("#"):
            d.text((pad, y + 8), t[1:], font=lab, fill=(140, 150, 160))
            y += 40
        else:
            d.text((pad, y), t, font=font, fill=fg)
            y += size * 1.25
    return img


def debug_sheet(items, fc, path, cell=240):
    """文字ごと：灰＝枠内の全道路、水色＝フォントに使った道路片、赤点＝お手本の中心線。"""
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


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--selected", default=None, help="selected_glyphs.json（省略時 config.review.selected_out）")
    ap.add_argument("--search-parts", action="store_true", help="濁点・句読点パーツの全国探索をやり直す")
    ap.add_argument("--broken-demo", action="store_true", help="失敗例 C（穴あき・反転グリフ）の比較画像も作る")
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args()

    cfg = load_config(args.config)
    fc = cfg["font"]
    out_dir = rpath(fc["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    dbg = debug_run_dir(cfg, "07_build_font")
    sel_path = rpath(args.selected or cfg["review"]["selected_out"])
    sel = json.loads(sel_path.read_text(encoding="utf-8"))
    tdir = rpath(cfg["templates"]["out_dir"])
    skel = {}
    for fp in cfg["templates"]["fonts"]:
        st = rpath(fp).stem
        sk = json.loads((tdir / f"{st}_skeleton.json").read_text(encoding="utf-8"))["glyphs"]
        skel[st] = {c: np.asarray(v["points"], np.float32) for c, v in sk.items()}

    # ---- 46 文字の中心線
    roads = Roads(args.config)
    center = {}
    dbg_items = []
    with Timer(log, "base glyphs"):
        for g in sorted(sel["glyphs"], key=lambda g: g["region"]):
            ch = g["char"]
            sk = skel.get(g["font"], {}).get(ch)
            keep, allc = glyph_centerlines(g, roads, sk, fc)
            center[ch] = keep
            tot = sum(l.length for l in allc)
            dbg_items.append((ch, keep, allc, None if sk is None else skeleton_font(sk, fc),
                              f"使用{sum(l.length for l in keep) / max(tot, 1):.0%}"))
    base_order = [c for c in cfg["chars"]["base"] if c in center]
    dbg_items.sort(key=lambda t: cfg["chars"]["base"].index(t[0]))
    debug_sheet(dbg_items, fc, dbg / "centerlines.png")
    log.info(f"{len(base_order)} base glyphs   debug: {rel(dbg / 'centerlines.png')}")

    # ---- パーツ（濁点・半濁点・句読点）
    pc = fc["parts"]
    cache = rpath(pc["cache"])
    if args.search_parts or not cache.exists():
        with Timer(log, "search parts (all regions)"):
            parts = search_parts(cfg, args.config)
        write_json(cache, parts)
    parts = json.loads(cache.read_text(encoding="utf-8"))
    used = []
    for g in sel["glyphs"]:
        la, lo = math.radians(g["lat"]), math.radians(g["lon"])
        used.append(6371008.8 * np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)]))
    rb = pick_distinct(parts["roundabout"], 2, used)
    tk = pick_distinct(parts["tick_pair"], 1, used)
    cm = pick_distinct(parts["comma"], 1, used)
    if len(rb) < 2 or not tk or not cm:
        raise SystemExit(f"パーツが足りません: ロータリー{len(rb)} 並走{len(tk)} 読点{len(cm)}（--search-parts の条件を緩める）")
    vc = fc["voiced"]
    mb, mcen = vc["mark_box"], np.array(vc["mark_center"], float)
    dakuten, rot_d = part_lines(tk[0], mb, mcen, rot_target=-55)
    handaku, _ = part_lines(rb[1], mb * 0.8, mcen)
    maru, _ = part_lines(rb[0], 290, np.array([215.0, 85.0]))
    ten, rot_c = part_lines(cm[0], 260, np.array([215.0, 110.0]), rot_target=-50)
    parts_sel = {"dakuten": {**tk[0], "rotation_deg": rot_d}, "handakuten": rb[1], "kuten": rb[0],
                 "touten": {**cm[0], "rotation_deg": rot_c}}

    # ---- 合成
    mid = np.array([fc["upm"] / 2, (fc["ascent"] + fc["descent"]) / 2])
    all_lines = {c: center[c] for c in base_order}
    sk_cfg = fc["small_kana"]
    for small, big in zip(sk_cfg["chars"], sk_cfg["from"]):
        if big in center:
            all_lines[small] = affine(center[big], sk_cfg["scale"], mid, np.array(sk_cfg["center"], float))
    shift = mid + np.array(vc["base_shift"], float)
    for v, b in VOICED.items():
        if b in center:
            all_lines[v] = affine(center[b], vc["base_scale"], mid, shift) + dakuten
    for v, b in SEMI.items():
        if b in center:
            all_lines[v] = affine(center[b], vc["base_scale"], mid, shift) + handaku
    all_lines["゛"] = affine(dakuten, 1.0, mcen, mid + [0, 150])
    all_lines["゜"] = affine(handaku, 1.0, mcen, mid + [0, 150])
    all_lines["、"] = ten
    all_lines["。"] = maru

    with Timer(log, "outlines"):
        outlines = {c: outline(ls, fc) for c, ls in all_lines.items()}
    ttf = build_ttf(out_dir / f"{fc['family']}-Regular.ttf", outlines, cfg)
    log.info(f"wrote {rel(ttf)}  ({ttf.stat().st_size / 1024:.0f} KB, {len(outlines)} glyphs)")

    # ---- 見本
    base = "".join(base_order)
    rows = ["#基本 46 文字"] + [base[i:i + 10] for i in range(0, len(base), 10)]
    rows += ["#濁点・半濁点（並走道路・ロータリー）", "がぎぐげござじずぜぞ", "だぢづでどばびぶべぼ", "ぱぴぷぺぽゔ゛゜",
             "#小書き・句読点", "ぁぃぅぇぉっゃゅょゎ、。",
             "#いろは歌", "いろはにほへと ちりぬるを", "わかよたれそ つねならむ", "ういのおくやま けふこえて",
             "あさきゆめみし えひもせす"]
    img = render_text_img(ttf, rows, size=96, width=1400)
    img.save(out_dir / "specimen.png")
    img.save(dbg / "specimen.png")

    # ---- 失敗例 C
    if args.broken_demo:
        demo = "あぬめねおむ"
        bad = {c: outline(all_lines[c], fc, broken=True) for c in all_lines}
        bttf = build_ttf(out_dir / "broken" / f"{fc['family']}-BrokenDemo.ttf", bad, cfg, suffix="BrokenDemo")
        a = render_text_img(bttf, ["#修正前：unary_union・orient なし（交差点が穴あき・反転）", demo], 200, width=1400)
        b = render_text_img(ttf, ["#修正後：統合して輪郭の向きをそろえた", demo], 200, width=1400)
        both = Image.new("RGB", (1400, a.height + b.height), (18, 20, 24))
        both.paste(a, (0, 0))
        both.paste(b, (0, a.height))
        p = dbg / "broken_before_after.png"
        both.save(p)
        archive_failure(cfg, p, "font_broken", "フォント化で交差点が穴あき・反転したグリフ（修正前／修正後）",
                        {"script": "07_build_font", "chars": demo})
        log.info("失敗例 C を failures/font_broken/ に退避")

    # ---- 配布物
    write_json(out_dir / "parts_selected.json", {
        "license": sel["license"], "attribution": sel["attribution"],
        "note": "濁点・半濁点・句読点に使った実在道路（lines は中心 cx,cy からの UTM メートル座標）",
        "parts": parts_sel})
    shutil.copy2(sel_path, out_dir / "selected_glyphs.json")
    write_readme(out_dir / "README.txt", cfg, sel, parts_sel)
    ofl = rpath(fc["ofl_source"]).read_text(encoding="utf-8")
    body = ofl[ofl.index("This Font Software"):]
    (out_dir / "OFL.txt").write_text(f"Copyright {time.strftime('%Y')} The {fc['family']} Font Project\n\n" + body,
                                     encoding="utf-8")
    if not args.no_zip:
        z = out_dir / f"{fc['family']}-Font-v{fc['version']}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in (ttf, out_dir / "OFL.txt", out_dir / "README.txt", out_dir / "selected_glyphs.json",
                      out_dir / "parts_selected.json", out_dir / "specimen.png"):
                zf.write(f, f.name)
            for f in sorted((ROOT / "src").glob("*.py")) + [ROOT / "src/review_template.html", ROOT / "config.yaml",
                                                            ROOT / "requirements.txt", ROOT / "docs/DATA_SETUP.md"] \
                    + sorted((ROOT / "scripts").glob("*.ps1")):
                if f.exists():
                    zf.write(f, "source/" + f.relative_to(ROOT).as_posix())
        log.info(f"wrote {rel(z)}  ({z.stat().st_size / 1e6:.1f} MB)")
    log.info(f"debug: {rel(dbg)}")


def write_readme(path: Path, cfg, sel, parts_sel):
    fc = cfg["font"]
    L = [
        f"{fc['family']} Font（{fc['family_ja']}フォント） v{fc['version']}",
        "=" * 60,
        "日本の実在する道路網から、ひらがなの形に見える場所をアルゴリズムで全国探索し、",
        "その道路の中心線をそのまま太らせて作ったフォントです。",
        "",
        "■ ライセンス",
        f"  フォント（{fc['family']}-Regular.ttf）: {fc['license']}（OFL.txt）",
        "  グリフの元データ（selected_glyphs.json, parts_selected.json）: ODbL 1.0",
        "    https://opendatacommons.org/licenses/odbl/1-0/",
        "  道路データ: Map data © OpenStreetMap contributors",
        "    https://www.openstreetmap.org/copyright",
        "  フォントは OSM データからの Produced Work です。ODbL 4.6 条に従い、元にした派生データ",
        "  （上記 JSON）と、抽出・探索・フォント化のスクリプト一式（source/）を同梱しています。",
        "  地名: 国土交通省 国土数値情報（行政区域データ）を加工して作成",
        "  照合用のお手本: BIZ UDGothic / Zen Maru Gothic（SIL OFL 1.1）。お手本の輪郭はフォントに含みません。",
        "",
        f"■ データの時点: OpenStreetMap {cfg['data'].get('osm_snapshot_date')}（Geofabrik 地方別抽出）",
        "",
        "■ 46 文字の場所（一致度 = 文字の中心線と道路の重なり）",
    ]
    for g in sel["glyphs"]:
        L.append(f"  {g['char']}  {g['prefecture']}{g['municipality']:<12}  "
                 f"{g['lat']:.5f},{g['lon']:.5f}  枠{g['frame_m']:.0f}m  一致{g['f1']:.0%}")
    L += ["", "■ 記号のパーツ"]
    names = {"dakuten": "濁点 ゛（並走する短い直線道路 2 本）", "handakuten": "半濁点 ゜（円形の道：ロータリー・転回路など）",
             "kuten": "句点 。（円形の道：ロータリー・転回路など）", "touten": "読点 、（短い弓なりの道）"}
    for k, r in parts_sel.items():
        L.append(f"  {names[k]}  {r.get('prefecture', '')}{r.get('municipality', '')}  {r['lat']:.5f},{r['lon']:.5f}")
    L += ["", "■ 合成した文字",
          "  小書き（ぁぃぅぇぉっゃゅょゎ）は大きい字の道路中心線を縮小したもの。",
          "  濁音・半濁音は清音の字を少し縮め、上記の濁点・半濁点パーツを重ねたもの。", ""]
    path.write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
