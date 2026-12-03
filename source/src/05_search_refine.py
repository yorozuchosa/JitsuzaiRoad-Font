"""Phase 1: 精密探索。粗探索の候補を道路ベクタから 64px で描き直し、姿勢を詰めて最終スコアを付ける。

各候補について（並列プロセス）:
  1. 候補周辺の道路だけを取り出し、「文字が正立する向き」に回した 64px 枠に描く
     （テンプレートではなく地図側を回すので、1°刻みでも補間による劣化がない）
  2. 角度 ±angle_range（1°刻み）× 縮尺 ±scale_range × 位置 ±shift_px を総当たりし、
     3値テンプレート相関が最大の姿勢を選ぶ
  3. 最良姿勢で次の指標を計算
       coverage  : 文字の中心線のうち、道路が match_tol_px 以内に沿っている割合
       precision : 枠内の道路のうち、文字の中心線から match_tol_px 以内にある割合
       f1        : 上の2つの調和平均（動画で見せる「一致度%」）
       final     : w_template×テンプレート相関 + (1−w_template)×F_β（β<1 で余計な道路を重く罰する）
  4. 枠内の実在道路の総延長 m、都道府県・市区町村名（国土数値情報）を付与
選定:
  final の高い順に、同じ文字は diversity_min_distance_m 以上、別の文字とは
  cross_char_dedup.radius_m 以上離れているものだけを採り、文字ごとに topn_per_char 件。
  別の文字と場所を取り合って落ちた候補は「重複事件」として failures/duplicate_chars に退避。

出力:
  output/candidates/refined_all.parquet   全候補の評価結果（選定フラグ付き）
  output/candidates/top_candidates.json   文字ごとの上位 N 件（06 の review.html の入力）
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
from concurrent.futures import ProcessPoolExecutor

import cv2
import geopandas as gpd
import numpy as np
import pandas as pd
import pyproj
import shapely
from tqdm import tqdm

from common import (ROOT, RUN_ID, Timer, add_region_arg, archive_failure, debug_run_dir, get_logger, imwrite,
                    load_config, rpath,
                    write_json)

log = get_logger("05_refine")
S = 64
G: dict = {}   # ワーカープロセス内の共有データ


# ---------------------------------------------------------------- データ読み込み（ワーカー・本体共通）
def load_shared(cfg: dict) -> dict:
    tcfg, rc = cfg["templates"], cfg["search_refine"]
    gdf = gpd.read_parquet(rpath(cfg["data"]["filtered_out"]))
    geoms = gdf.geometry.values
    tdir = rpath(tcfg["out_dir"])
    lam = float(tcfg["background_penalty"])
    weights, skel, cidx = {}, {}, None
    for fp in tcfg["fonts"]:
        stem = rpath(fp).stem
        d = np.load(tdir / f"{stem}.npz")
        z = d["fine_zone"]
        pos, neg = (z == 1), (z == -1)
        npos = pos.sum((-1, -2), keepdims=True).clip(min=1)
        if tcfg.get("negative_norm", "per_pixel") == "per_pixel":
            w = pos / npos - lam * neg / npos
        else:
            w = pos / npos - lam * neg / neg.sum((-1, -2), keepdims=True).clip(min=1)
        weights[stem] = w.astype(np.float32)
        cidx = {c: i for i, c in enumerate(d["chars"].tolist())}
        sk = json.load(open(tdir / f"{stem}_skeleton.json", encoding="utf-8"))["glyphs"]
        skel[stem] = {c: np.asarray(g["points"], np.float32) for c, g in sk.items()}
    a = rc["angle_range_deg"]
    return {
        "geoms": geoms, "tree": shapely.STRtree(geoms),
        "weights": weights, "skel": skel, "cidx": cidx,
        "dangles": np.arange(-a, a + 1e-6, rc["angle_step_deg"]),
        "scales": 1 + np.arange(-rc["scale_range"], rc["scale_range"] + 1e-6, rc["scale_step"]),
        "shift": int(rc["shift_px"]), "thick": int(rc["template_line_px"]), "tol": float(rc["match_tol_px"]),
        "w": rc["metrics"],
    }


def init_worker(cfg: dict):
    G.update(load_shared(cfg))


# ---------------------------------------------------------------- 幾何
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


# ---------------------------------------------------------------- 1 候補の評価
def evaluate(rec: dict) -> dict | None:
    sh = G
    m, thick = sh["shift"], sh["thick"]
    W = sh["weights"][rec["font"]][sh["cidx"][rec["char"]]]
    Fmax = rec["frame_m"] * sh["scales"].max()
    loc = local_coords(sh, rec["cx"], rec["cy"], Fmax * (0.75 + m / S))
    if loc is None:
        return None
    coords, splits = loc

    best = (-1e9, 0.0, 1.0, (m, m))
    for sc in sh["scales"]:
        Fk = rec["frame_m"] * sc
        for a in rec["angle_deg"] + sh["dangles"]:
            img = render(coords, splits, a, Fk, S, m, thick).astype(np.float32)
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
    pts = np.clip((sh["skel"][rec["font"]][rec["char"]] * S).astype(int), 0, S - 1)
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

    return {
        "char": rec["char"], "font": rec["font"], "coarse_rank": int(rec["rank"]),
        "coarse_score": float(rec["score"]), "coarse_frame_m": float(rec["frame_m"]),
        "angle_deg": round(((ang + 180) % 360) - 180, 1), "scale": round(sc, 3), "frame_m": round(Fk, 1),
        "cx": cx, "cy": cy, "template_score": float(tscore), "coverage": coverage, "precision": precision,
        "f1": f1, "density": float(rp.mean()), "road_length_m": road_len, "final": float(final),
    }


# ---------------------------------------------------------------- 選定
def select(df: pd.DataFrame, topn: int, same_r: float, cross: dict):
    """final の高い順に貪欲に採用。別文字との取り合いで落ちたものを conflicts として返す。"""
    df = df.sort_values("final", ascending=False).reset_index(drop=True)
    # 地方ごとに UTM ゾーンが違うので、距離は緯度経度から求めた地心直交座標（m）で測る
    lat, lon = np.radians(df["lat"].to_numpy()), np.radians(df["lon"].to_numpy())
    xyz = 6371008.8 * np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    kept_xy, kept_char, kept_idx = [], [], []
    count = {}
    sel_rank = np.zeros(len(df), int)
    conflicts = []
    cross_on, cross_r = cross.get("enabled", True), float(cross.get("radius_m", 1000))
    for i, r in enumerate(df.itertuples()):
        if count.get(r.char, 0) >= topn:
            continue
        if kept_xy:
            d = np.linalg.norm(np.asarray(kept_xy) - xyz[i], axis=1)
            ch = np.asarray(kept_char)
            if np.any((ch == r.char) & (d < same_r)):
                continue
            clash = (ch != r.char) & (d < cross_r)
            if np.any(clash):
                j = int(np.flatnonzero(clash)[np.argmin(d[clash])])
                conflicts.append((i, kept_idx[j]))
                if cross_on:
                    continue
        kept_xy.append(xyz[i])
        kept_char.append(r.char)
        kept_idx.append(i)
        count[r.char] = count.get(r.char, 0) + 1
        sel_rank[i] = count[r.char]
    df["selected_rank"] = sel_rank
    return df, conflicts


# ---------------------------------------------------------------- 可視化（本体プロセス）
def upright_view(sh, r, size=192, margin=32) -> np.ndarray:
    loc = local_coords(sh, r.cx, r.cy, r.frame_m * (0.75 + margin / size))
    img = np.full((size + 2 * margin, size + 2 * margin, 3), 22, np.uint8)
    if loc is not None:
        lines = render(loc[0], loc[1], r.angle_deg, r.frame_m, size, margin, 2)
        img[lines > 0] = (235, 235, 235)
    pts = (sh["skel"][r.font][r.char] * size + margin).astype(int)
    ov = img.copy()
    for x, y in pts[::2]:
        cv2.circle(ov, (int(x), int(y)), 2, (80, 200, 60), -1)
    img = cv2.addWeighted(ov, 0.55, img, 0.45, 0)
    cv2.rectangle(img, (margin, margin), (margin + size - 1, margin + size - 1), (0, 140, 255), 1)
    return img




def load_admin(cfg) -> gpd.GeoDataFrame:
    """国土数値情報 N03（全国 GeoJSON は大きいので、初回に必要列だけ GeoParquet にキャッシュ）。"""
    src = rpath(cfg["data"]["admin_boundaries"])
    cache = rpath("data/filtered") / f"admin_{src.stem}.parquet"
    if cache.exists() and cache.stat().st_mtime >= src.stat().st_mtime:
        return gpd.read_parquet(cache)
    with Timer(log, f"admin cache ({src.name})"):
        adm = gpd.read_file(src)[["N03_001", "N03_003", "N03_004", "geometry"]]
        cache.parent.mkdir(parents=True, exist_ok=True)
        adm.to_parquet(cache, index=False)
    return adm


def reverse_geocode(df: pd.DataFrame, adm: gpd.GeoDataFrame) -> pd.DataFrame:
    pts = gpd.GeoDataFrame(df[["lon", "lat"]].copy(), geometry=gpd.points_from_xy(df["lon"], df["lat"]),
                           crs="EPSG:4326").to_crs(adm.crs)
    j = gpd.sjoin(pts, adm, how="left", predicate="within")
    j = j[~j.index.duplicated()]
    df["prefecture"] = j["N03_001"].fillna("")
    df["municipality"] = (j["N03_003"].fillna("") + j["N03_004"].fillna("")).where(j["N03_004"].notna(), "")
    return df


def earth_xyz(lat, lon) -> np.ndarray:
    lat, lon = np.radians(lat), np.radians(lon)
    return 6371008.8 * np.stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)), -1)


# ---------------------------------------------------------------- 地方ごとの精密評価
def refine_region(args, cfg) -> pd.DataFrame:
    rc = cfg["search_refine"]
    region = cfg["project"]["region"]
    cand = pd.read_parquet(rpath(rc["input"]))
    if args.chars:
        cand = cand[cand["char"].isin(list(args.chars))]
    if args.limit_per_char:
        cand = cand[cand["rank"] <= args.limit_per_char]
    recs = cand[["char", "font", "angle_deg", "frame_m", "cx", "cy", "score", "rank"]].to_dict("records")
    nproc = args.workers or rc["workers"]
    log.info(f"[{region}] candidates={len(recs):,}  chars={cand['char'].nunique()}  workers={nproc}")

    with Timer(log, f"[{region}] refine"):
        with ProcessPoolExecutor(nproc, initializer=init_worker, initargs=(cfg,)) as ex:
            results = list(tqdm(ex.map(evaluate, recs, chunksize=16), total=len(recs), ncols=90, mininterval=5))
    df = pd.DataFrame([r for r in results if r])
    df["region"] = region
    df["crs"] = cfg["data"]["crs"]
    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)
    df["lon"], df["lat"] = inv.transform(df["cx"].to_numpy(), df["cy"].to_numpy())
    df["meridian_convergence_deg"] = pyproj.Proj(cfg["data"]["crs"]).get_factors(
        df["lon"].to_numpy(), df["lat"].to_numpy()).meridian_convergence
    df = reverse_geocode(df, load_admin(cfg))
    df["run_id"] = RUN_ID
    out = rpath(rc["refined_out"])
    df.to_parquet(out, index=False)
    log.info(f"wrote {out.relative_to(ROOT)}  ({len(df):,} rows)")
    return df


# ---------------------------------------------------------------- 全国選定・出力
class SharedCache:
    """一覧画像用に地方ごとの道路データを読み込む（メモリ節約のため直近2地方だけ保持）。"""

    def __init__(self, config_path):
        self.config_path, self.d = config_path, {}

    def get(self, region):
        if region not in self.d:
            if len(self.d) >= 2:
                self.d.pop(next(iter(self.d)))
            self.d[region] = load_shared(load_config(self.config_path, region))
        return self.d[region]


def select_and_report(args, cfg, dbg):
    from vis import caption, grid

    rc = cfg["search_refine"]
    out_dir = rpath(rc["out_dir"])
    known = set(cfg.get("regions") or {})
    files = [f for f in sorted(out_dir.glob("refined_*.parquet")) if f.stem.removeprefix("refined_") in known]
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    regions = sorted(df["region"].unique())
    log.info(f"select: {len(df):,} rows from {len(files)} region(s): {', '.join(regions)}")
    df, conflicts = select(df, rc["topn_per_char"], rc["diversity_min_distance_m"], rc["cross_char_dedup"])
    df.to_parquet(out_dir / "refined_all.parquet", index=False)

    chars_order = [c for c in cfg["chars"]["base"] if c in set(df["char"])]
    top = {}
    for ch in chars_order:
        g = df[(df["char"] == ch) & (df["selected_rank"] > 0)].sort_values("selected_rank")
        top[ch] = [{
            "rank": int(r.selected_rank), "lat": round(r.lat, 6), "lon": round(r.lon, 6),
            "angle_deg": r.angle_deg, "frame_m": r.frame_m, "font": r.font,
            "final": round(r.final, 4), "f1": round(r.f1, 4), "coverage": round(r.coverage, 4),
            "precision": round(r.precision, 4), "template_score": round(r.template_score, 4),
            "road_length_m": round(r.road_length_m, 1), "density": round(r.density, 4),
            "prefecture": r.prefecture, "municipality": r.municipality,
            "region": r.region, "crs": r.crs, "cx": round(r.cx, 2), "cy": round(r.cy, 2),
            "meridian_convergence_deg": round(float(r.meridian_convergence_deg), 3),
        } for r in g.itertuples()]
    write_json(out_dir / "top_candidates.json", {"run_id": RUN_ID, "regions": regions,
                                                 "cross_char_dedup": rc["cross_char_dedup"], "chars": top})
    log.info(f"wrote {(out_dir / 'top_candidates.json').relative_to(ROOT)}")

    cache = SharedCache(args.config)
    sel = df[df["selected_rank"] > 0]
    views = {}
    for region, g in sel.groupby("region"):
        sh = cache.get(region)
        for idx, r in zip(g.index, g.itertuples()):
            views[idx] = upright_view(sh, r)

    summary = {}
    for ch in chars_order:
        g = sel[sel["char"] == ch].sort_values("selected_rank")
        if g.empty:
            continue
        cells = [caption(views[idx], [f"#{r.selected_rank} 一致{r.f1:.0%} (線{r.coverage:.0%}/余{1 - r.precision:.0%})",
                                      f"{int(r.frame_m)}m {r.angle_deg:+.0f}° {r.prefecture}{r.municipality}"], 13)
                 for idx, r in zip(g.index, g.itertuples())]
        imwrite(dbg / f"top_{cfg['chars']['base'].index(ch):02d}_{ch}.png", grid(cells, 5))
        b = g.iloc[0]
        summary[ch] = {"f1": round(b.f1, 3), "final": round(b.final, 3), "frame_m": b.frame_m,
                       "place": f"{b.prefecture}{b.municipality}", "region": b.region}
    write_json(dbg / "summary.json", summary)

    # ---- 別文字との取り合い（重複事件）を退避
    if conflicts and cfg.get("failures", {}).get("auto_archive", True):
        seen, n = set(), 0
        for i, j in sorted(conflicts, key=lambda p: -df.loc[p[0], "final"]):
            a, b = df.loc[i], df.loc[j]
            key = tuple(sorted((a.char, b.char)))
            if key in seen or a.char == b.char:
                continue
            seen.add(key)
            cells = [caption(upright_view(cache.get(x.region), x),
                             [f"「{x.char}」 一致{x.f1:.0%}  {int(x.frame_m)}m", f"{x.prefecture}{x.municipality}"], 14)
                     for x in (b, a)]
            d = float(np.linalg.norm(earth_xyz(a.lat, a.lon) - earth_xyz(b.lat, b.lon)))
            p = dbg / f"conflict_{n:02d}_{b.char}_{a.char}.png"
            imwrite(p, grid(cells, 2))
            note = f"「{b.char}」と「{a.char}」が {d:.0f}m 以内の同じ場所に一致" + \
                   ("（除外済み）" if rc["cross_char_dedup"]["enabled"] else "（重複除外オフ）")
            archive_failure(cfg, p, "duplicate_chars", note,
                            {"script": "05_search_refine", "chars": b.char + a.char, "distance_m": round(d),
                             "lat": float(a.lat), "lon": float(a.lon), "place": f"{a.prefecture}{a.municipality}"})
            n += 1
            if n >= 8:
                break
        log.info(f"auto-archived {n} duplicate-char image(s) → failures/duplicate_chars/")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--chars", default=None, help="対象文字（省略時 粗探索の全文字）")
    ap.add_argument("--limit-per-char", type=int, default=None, help="粗探索上位 N 件だけ評価（試験用）")
    ap.add_argument("--no-cross-dedup", action="store_true", help="別文字の重複除外を切る（失敗例B 再現）")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--select-only", action="store_true",
                    help="評価はせず、保存済みの refined_<地方>.parquet を全部まとめて全国選定だけやり直す")
    ap.add_argument("--no-select", action="store_true", help="この地方の評価だけ行い、全国選定はしない")
    args = ap.parse_args()

    cfg = load_config(args.config, args.region)
    if args.no_cross_dedup:
        cfg["search_refine"]["cross_char_dedup"]["enabled"] = False
    dbg = debug_run_dir(cfg, "05_search_refine")
    shutil.copy2(rpath(args.config) if args.config else ROOT / "config.yaml", dbg / "config_used.yaml")

    if not args.select_only:
        refine_region(args, cfg)
    if not args.no_select:
        select_and_report(args, cfg, dbg)
    log.info(f"debug: {dbg.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
