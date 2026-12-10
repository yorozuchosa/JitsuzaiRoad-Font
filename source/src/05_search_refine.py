"""P6: 精密評価・選定。粗探索（04a/04b/04c）の候補の姿勢を詰め、P6 の指標を測り、全国で選ぶ。

地方ごと（--region。並列プロセス）:
  1. 姿勢を詰める（refine_pose：64px テンプレート相関で 角度 ±10° × 縮尺 ±25% × 位置 ±4px）。
     面白枠（04c）の候補は 04c の姿勢のまま（字が単純すぎて姿勢探索が意味を持たない）
  2. 指標（refine_metrics）：部品ごとの被覆率・gap_clear・双方向 Chamfer・文脈・交差点・紛らわしさ・一意さ・道路の種類
     04c の候補は 04c と同じ「駐車場だけ除いた」道路で測る
  3. 門と段（tier）：本来の門（search_refine.gate）を通れば main。04b の準候補・門を 1 段緩めて通るものは fallback
  4. 機械スコア：05b の較正の重み（data/calibration/weights.json）があればそれ、無ければ較正前の式
     面白枠の字（D 型）は 04c のスコア（孤立 × 迫力）
選定（--select-only、または地方の評価のあと）:
  - v1 の 46 地点と部品（゛゜ など）の地点を「使用済み」とし、その 1 km 以内は使わない
  - 同じ字どうしは 3 km、別の字とは 1 km 以上離す（スコアの高い順に貪欲に）
  - 1 字 18 件。枠幅の帯（小 <400 m・中 400〜1,200 m・大 ≥1,200 m）ごとに最低 4 件をまず取り、残りを帯を問わず埋める
  - main の選定が全国で 5 件未満の字にだけ、fallback を足す（一覧に「準」と明記）
  - 面白枠の字は、最長・最も孤立 のそれぞれ上位を先に入れる

出力:
  output/candidates/refined_<地方>.parquet   地方の全候補の評価
  output/candidates/refined_all.parquet       全国（選定の印つき）
  output/candidates/top_candidates.json       字ごとの選定（06 の review の入力）
  output/video_assets/episodes/               選定候補のエピソード用の一覧（CSV・JSON）
"""
from __future__ import annotations

import argparse
import json
import shutil

import geopandas as gpd
import numpy as np
import pandas as pd
import pyproj

import refine_metrics as rm
import refine_pose as rp
from common import (ROOT, RUN_ID, Timer, add_region_arg, apply_overrides, archive_failure, debug_run_dir,
                    get_logger, imwrite, load_config, read_candidates, rel, rpath, video_asset, write_json)

log = get_logger("05_refine")


# ---------------------------------------------------------------- 住所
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


def add_lonlat(df, crs):
    inv = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    df["lon"], df["lat"] = inv.transform(df["cx"].to_numpy(), df["cy"].to_numpy())
    df["crs"] = crs
    df["meridian_convergence_deg"] = pyproj.Proj(crs).get_factors(
        df["lon"].to_numpy(), df["lat"].to_numpy()).meridian_convergence
    return df


# ---------------------------------------------------------------- 門・段・スコア
def gate(df, g, relax=None):
    r = relax or {}
    v = lambda k: g[k] - r.get(k, 0.0)
    return ((df["comp_cov_min"] >= v("comp_cov_min")) & (df["part_cov_min"] >= v("part_cov_min"))
            & (df["hole_closed"] >= v("hole_closed_min"))
            & (df["coverage"] >= v("coverage_min"))
            & (df["precision"] >= v("precision_min")) & (df["gap_open"] >= v("gap_open_min")))


def assign_tier(df, rc):
    g = rc["gate"]
    strict = gate(df, g)
    loose = gate(df, g, g.get("fallback_relax"))
    coarse_fb = df["coarse_tier"].eq("fallback")
    fun = df["route"].eq("04c")   # 面白枠は 04c の門で選び済み
    df["tier"] = np.where(fun | (strict & ~coarse_fb), "main", np.where(loose, "fallback", "out"))
    return df


def add_scores(cfg, df):
    df["score_default"] = rm.default_score(df)
    W = rm.load_weights(cfg)
    if W is not None and (cfg.get("calibration") or {}).get("use", True):
        df["score_cal"] = rm.calibrated_score(df, W)
        base = df["score_cal"]
        df["score_kind"] = f"calibrated:{W.get('run_id', '')}"
    else:
        base = df["score_default"]
        df["score_kind"] = "default"
    fun = df["route"].eq("04c")
    df["score"] = np.where(fun, df["coarse_score"], base)
    df["machine_rank"] = df.groupby("char")["score"].rank(ascending=False, method="first").astype(int)
    return df


# ---------------------------------------------------------------- 地方ごとの評価
def refine_region(args, cfg) -> pd.DataFrame:
    rc = cfg["search_refine"]
    region = cfg["project"]["region"]
    cand = read_candidates(cfg)
    if args.chars:
        cand = cand[cand["char"].isin(list(args.chars))]
    if args.limit_per_char:
        cand = cand[cand["rank"] <= args.limit_per_char]
    cand = cand.reset_index(drop=True)
    cand["coarse_tier"] = cand["tier"].fillna("main") if "tier" in cand else "main"
    fun_cols = ["iso_frame", "iso_ring", "isolation", "impact", "rank_longest", "rank_isolated"]
    nproc = args.workers or rc["workers"]
    log.info(f"[{region}] candidates={len(cand):,}  chars={cand['char'].nunique()}  "
             f"routes={cand['route'].value_counts().to_dict()}  workers={nproc}")

    def keep(r):
        return {"route": r["route"], "type": r["type"], "coarse_rank": int(r["rank"]),
                "coarse_score": float(r["score"]), "coarse_tier": r["coarse_tier"],
                "coarse_frame_m": float(r["frame_m"]), "coarse_angle_deg": float(r["angle_deg"])}

    pose = cand[cand["route"] != "04c"]
    recs = [{"char": r["char"], "font": r["font"], "cx": r["cx"], "cy": r["cy"], "frame_m": r["frame_m"],
             "angle_deg": r["angle_deg"], "_keep": keep(r)} for r in pose.to_dict("records")]
    parts = []
    if recs:
        with Timer(log, f"[{region}] pose ({len(recs):,})"):
            dfa = pd.DataFrame(rp.run_pool(cfg, recs, nproc, "search", region))
        with Timer(log, f"[{region}] metrics (search roads)"):
            RC = rm.RoadContext(cfg, "search")
            parts.append(rm.measure(cfg, RC, dfa, dfa[["char", "cx", "cy"]], {}, log))
            del RC
    fun = cand[cand["route"] == "04c"]
    if len(fun):
        d = fun[["char", "font", "cx", "cy", "frame_m", "angle_deg"] + [c for c in fun_cols if c in fun]].copy()
        for k, v in pd.DataFrame([keep(r) for r in fun.to_dict("records")], index=fun.index).items():
            d[k] = v
        with Timer(log, f"[{region}] metrics (simple roads, 04c)"):
            RC = rm.RoadContext(cfg, cfg["search_fun"]["roads"])
            parts.append(rm.measure(cfg, RC, d, d[["char", "cx", "cy"]], {}, log))
            del RC
    df = pd.concat(parts, ignore_index=True)
    df["region"] = region
    df = add_lonlat(df, cfg["data"]["crs"])
    df = reverse_geocode(df, load_admin(cfg))
    df = assign_tier(df, rc)
    df = add_scores(cfg, df)
    df["run_id"] = RUN_ID
    out = rpath(args.out or rc["refined_out"])
    df.to_parquet(out, index=False)
    log.info(f"wrote {rel(out)}  ({len(df):,} rows)  tier {df['tier'].value_counts().to_dict()}")
    return df


def rescore(args, cfg):
    rc = cfg["search_refine"]
    p = rpath(args.out or rc["refined_out"])
    df = pd.read_parquet(p)
    df["uniqueness"] = rm.uniqueness(df, df[["char", "cx", "cy"]])
    df = add_scores(cfg, assign_tier(df, rc))
    df.to_parquet(p, index=False)
    log.info(f"rescored {rel(p)}  ({len(df):,} rows)  {df['score_kind'].iloc[0]}  tier {df['tier'].value_counts().to_dict()}")


# ---------------------------------------------------------------- 使用済みの地点
def used_sites(cfg) -> pd.DataFrame:
    """v1 で採用した 46 字の地点と、部品（゛゜ など）の地点。"""
    sel = cfg["search_refine"]["selection"]
    rows = []
    v1 = json.loads(rpath(sel["v1_selected"]).read_text(encoding="utf-8"))
    for g in v1["glyphs"]:
        if g.get("lat") is not None:
            rows.append({"what": f"v1:{g['char']}", "lat": g["lat"], "lon": g["lon"]})
    p = rpath(sel["v1_parts"])
    if p.exists():
        for k, v in json.loads(p.read_text(encoding="utf-8"))["parts"].items():
            rows.append({"what": f"v1部品:{k}", "lat": v["lat"], "lon": v["lon"]})
    return pd.DataFrame(rows)


def band_of(F, bands):
    return np.where(F < bands[0], "小", np.where(F < bands[1], "中", "大"))


# ---------------------------------------------------------------- 全国選定
def select(df: pd.DataFrame, sel: dict, used: pd.DataFrame):
    """返り値 (df に selected_rank・band・sel_pass・near_used を足したもの, 取り合いの組, 字ごとの main の数, 準候補を使った字)。"""
    from scipy.spatial import cKDTree

    df = df.sort_values("score", ascending=False).reset_index(drop=True)
    xyz = earth_xyz(df["lat"].to_numpy(), df["lon"].to_numpy())
    df["band"] = band_of(df["frame_m"].to_numpy(), sel["bands_m"])
    topn, bmin = int(sel["topn_per_char"]), int(sel["band_min"])
    same_r, cross_r, used_r = float(sel["same_char_m"]), float(sel["cross_char_m"]), float(sel["used_m"])

    near_used = np.zeros(len(df), bool)
    if len(used):
        t = cKDTree(earth_xyz(used["lat"].to_numpy(), used["lon"].to_numpy()))
        near_used = t.query_ball_point(xyz, used_r, return_length=True) > 0
    df["near_used"] = near_used

    kept_xyz, kept_char, kept_i = [], [], []
    count, bcount, pcount = {}, {}, {}
    taken = np.zeros(len(df), bool)
    sel_pass = np.full(len(df), "", object)
    conflicts = []
    ok_main = (df["tier"] == "main").to_numpy() & ~near_used
    ok_fb = (df["tier"] == "fallback").to_numpy() & ~near_used
    chars = df["char"].to_numpy()
    bands = df["band"].to_numpy()

    def try_take(i, tag):
        ch = chars[i]
        if kept_xyz:
            d = np.linalg.norm(np.asarray(kept_xyz) - xyz[i], axis=1)
            kc = np.asarray(kept_char)
            if np.any((kc == ch) & (d < same_r)):
                return False
            clash = (kc != ch) & (d < cross_r)
            if np.any(clash):
                j = int(np.flatnonzero(clash)[np.argmin(d[clash])])
                conflicts.append((i, kept_i[j]))
                return False
        kept_xyz.append(xyz[i])
        kept_char.append(ch)
        kept_i.append(i)
        count[ch] = count.get(ch, 0) + 1
        bcount[(ch, bands[i])] = bcount.get((ch, bands[i]), 0) + 1
        pcount[(ch, tag)] = pcount.get((ch, tag), 0) + 1
        taken[i] = True
        sel_pass[i] = tag
        return True

    # 0: 面白枠の字は 最長・最も孤立 の上位を先に
    fun = (df["route"] == "04c").to_numpy()
    if fun.any():
        f = df[fun & ok_main]
        for ch, g in f.groupby("char"):
            for col, n in (("frame_m", int(sel["fun_longest"])), ("isolation", int(sel["fun_isolated"]))):
                if col not in g:
                    continue
                for i in g.sort_values(col, ascending=False).index:
                    if pcount.get((ch, f"fun_{col}"), 0) >= n:
                        break
                    if not taken[i]:
                        try_take(i, f"fun_{col}")
    # 1: 帯ごとに最低 bmin 件
    for i in np.flatnonzero(ok_main):
        if not taken[i] and count.get(chars[i], 0) < topn and bcount.get((chars[i], bands[i]), 0) < bmin:
            try_take(i, "band")
    # 2: 残りを帯を問わず
    for i in np.flatnonzero(ok_main):
        if not taken[i] and count.get(chars[i], 0) < topn:
            try_take(i, "fill")
    # 3: main の選定が全国で fallback_if_below 件未満の字だけ、準候補で埋める
    n_main = {ch: count.get(ch, 0) for ch in np.unique(chars)}
    weak = {ch for ch, n in n_main.items() if n < int(sel["fallback_if_below"])}
    for i in np.flatnonzero(ok_fb):
        if chars[i] in weak and not taken[i] and count.get(chars[i], 0) < topn:
            try_take(i, "fallback")
    df["sel_pass"] = sel_pass
    df["selected_rank"] = 0
    df.loc[taken, "selected_rank"] = (df[taken].groupby("char")["score"]
                                      .rank(ascending=False, method="first").astype(int))
    return df, conflicts, n_main, weak


# ---------------------------------------------------------------- 一覧画像など
class SharedCache:
    """一覧画像用に地方ごとの道路データを読み込む（メモリ節約のため直近 1 つだけ保持）。"""

    def __init__(self, config_path):
        self.config_path, self.d = config_path, {}

    def get(self, region, purpose="search"):
        k = (region, purpose)
        if k not in self.d:
            self.d.clear()
            self.d[k] = rp.load_shared(load_config(self.config_path, region), purpose)
        return self.d[k]


EPISODE_COLS = ["char", "selected_rank", "tier", "sel_pass", "band", "route", "prefecture", "municipality",
                "lat", "lon", "frame_m", "angle_deg", "road_types", "road_major", "road_link", "road_roundabout",
                "road_bridge", "road_length_m", "score", "score_kind", "machine_rank", "coarse_rank", "shape",
                "coverage", "part_cov_min", "precision", "f1", "gap_open", "chamfer_g2r", "chamfer_r2g", "rival",
                "rival_margin", "uniqueness", "grid", "ring_lines", "crossings_excess", "ring_bonus", "region"]


def select_and_report(args, cfg, dbg):
    from vis import caption, grid

    rc = cfg["search_refine"]
    sel = rc["selection"]
    out_dir = rpath(rc["out_dir"])
    known = set(cfg.get("regions") or {})
    files = [f for f in sorted(out_dir.glob("refined_*.parquet")) if f.stem.removeprefix("refined_") in known]
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    regions = sorted(df["region"].unique())
    log.info(f"select: {len(df):,} rows from {len(files)} region(s): {', '.join(regions)}")
    # 機械順位は全国で付け直す（地方ごとの評価では地方の中の順位）
    df["machine_rank"] = df.groupby("char")["score"].rank(ascending=False, method="first").astype(int)
    used = used_sites(cfg)
    df, conflicts, n_main, weak = select(df, sel, used)
    df.to_parquet(out_dir / "refined_all.parquet", index=False)
    log.info(f"使用済みの地点の近くで除外 {int(df['near_used'].sum()):,} 件 / main の選定が "
             f"{sel['fallback_if_below']} 件未満で準候補を使った字: {''.join(sorted(weak)) or 'なし'}")

    order = cfg["chars"]["base"]
    chars_order = [c for c in order if c in set(df["char"])]
    S = df[df["selected_rank"] > 0].sort_values(["char", "selected_rank"])
    top = {}
    for ch in chars_order:
        g = S[S["char"] == ch]
        top[ch] = [{
            "rank": int(r.selected_rank), "tier": r.tier, "band": r.band, "pass": r.sel_pass, "route": r.route,
            "lat": round(r.lat, 6), "lon": round(r.lon, 6), "angle_deg": r.angle_deg, "frame_m": r.frame_m,
            "font": r.font, "score": round(float(r.score), 4), "machine_rank": int(r.machine_rank),
            "shape": round(r.shape, 4), "coverage": round(r.coverage, 4), "part_cov_min": round(r.part_cov_min, 4),
            "precision": round(r.precision, 4), "f1": round(float(r.f1), 4) if pd.notna(r.f1) else None,
            "rival": r.rival, "rival_margin": round(r.rival_margin, 4), "grid": round(float(r.grid), 3),
            "uniqueness": round(r.uniqueness, 3), "road_types": r.road_types,
            "road_length_m": round(float(r.road_length_m), 1) if pd.notna(r.road_length_m) else None,
            "prefecture": r.prefecture, "municipality": r.municipality,
            "region": r.region, "crs": r.crs, "cx": round(r.cx, 2), "cy": round(r.cy, 2),
            "meridian_convergence_deg": round(float(r.meridian_convergence_deg), 3),
        } for r in g.itertuples()]
    write_json(out_dir / "top_candidates.json", {"run_id": RUN_ID, "regions": regions, "selection": sel,
                                                 "fallback_chars": "".join(sorted(weak)), "chars": top})
    log.info(f"wrote {(out_dir / 'top_candidates.json').relative_to(ROOT)}")

    # ---- エピソード用の一覧（動画素材）
    ep = S[[c for c in EPISODE_COLS if c in S]].copy()
    ep["tier"] = ep["tier"].map({"main": "本採用候補", "fallback": "準候補"}).fillna(ep["tier"])
    ep["n_main_nationwide"] = ep["char"].map(n_main)
    for c in ("road_major", "road_link", "road_roundabout", "road_bridge", "shape", "coverage", "part_cov_min",
              "precision", "f1", "gap_open", "rival_margin", "uniqueness", "grid", "ring_lines", "score",
              "chamfer_g2r", "chamfer_r2g", "crossings_excess"):
        if c in ep:
            ep[c] = ep[c].astype(float).round(4)
    ep["frame_m"] = ep["frame_m"].round(0)
    meta = {"regions": regions, "rows": len(ep), "fallback_chars": "".join(sorted(weak))}
    ep.to_csv(dbg / "episodes.csv", index=False, encoding="utf-8-sig")
    if not args.no_assets:
        video_asset(cfg, "episodes", data=ep, name=f"episodes_{RUN_ID}.csv",
                    note="05 の選定候補（字ごと最大 18 件）の場所・実寸・道路の種類・機械スコアと順位", meta=meta)
        video_asset(cfg, "episodes", data=json.loads(ep.to_json(orient="records", force_ascii=False)),
                    name=f"episodes_{RUN_ID}.json", note="同じ内容の JSON", meta=meta)

    # ---- 確認画像
    cache = SharedCache(args.config)
    fun_roads = cfg["search_fun"]["roads"]
    views = {}
    for (region, route), g in S.groupby(["region", "route"]):
        sh = cache.get(region, fun_roads if route == "04c" else "search")
        for idx, r in zip(g.index, g.itertuples()):
            views[idx] = rp.upright_view(sh, r)
    summary = {}
    for ch in chars_order:
        g = S[S["char"] == ch]
        if g.empty:
            continue
        cells = [caption(views[idx], [
            f"#{r.selected_rank}{'準' if r.tier == 'fallback' else ''} [{r.band}] 機械{r.machine_rank}位 形{r.shape:.2f}",
            f"{int(r.frame_m)}m {r.prefecture}{r.municipality}"], 13)
            for idx, r in zip(g.index, g.itertuples())]
        imwrite(dbg / f"top_{order.index(ch):02d}_{ch}.png", grid(cells, 6))
        summary[ch] = {"n": len(g), "bands": g["band"].value_counts().to_dict(),
                       "fallback": int((g["tier"] == "fallback").sum()), "n_main_nationwide": n_main.get(ch, 0)}
    write_json(dbg / "summary.json", summary)

    # ---- 別文字との取り合い（重複事件）を退避
    if conflicts and cfg.get("failures", {}).get("auto_archive", True) and not args.no_assets:
        seen, n = set(), 0
        for i, j in sorted(conflicts, key=lambda p: -df.loc[p[0], "score"]):
            a, b = df.loc[i], df.loc[j]
            key = tuple(sorted((a.char, b.char)))
            if key in seen or a.char == b.char:
                continue
            seen.add(key)
            cells = []
            for x in (b, a):
                sh = cache.get(x.region, fun_roads if x.route == "04c" else "search")
                cells.append(caption(rp.upright_view(sh, x), [f"「{x.char}」 形{x['shape']:.2f}  {int(x.frame_m)}m",
                                                            f"{x.prefecture}{x.municipality}"], 14))
            d = float(np.linalg.norm(earth_xyz(a.lat, a.lon) - earth_xyz(b.lat, b.lon)))
            p = dbg / f"conflict_{n:02d}_{b.char}_{a.char}.png"
            imwrite(p, grid(cells, 2))
            archive_failure(cfg, p, "duplicate_chars",
                            f"「{b.char}」と「{a.char}」が {d:.0f}m 以内の同じ場所に一致（除外済み）",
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
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--out", default=None, help="地方の評価の出力先（試験用）")
    ap.add_argument("--select-only", action="store_true",
                    help="評価はせず、保存済みの refined_<地方>.parquet を全部まとめて全国選定だけやり直す")
    ap.add_argument("--no-select", action="store_true", help="この地方の評価だけ行い、全国選定はしない")
    ap.add_argument("--no-assets", action="store_true", help="動画素材（episodes）に書かない（試験用）")
    ap.add_argument("--rescore", action="store_true",
                    help="測り直さず、保存済みの refined_<地方>.parquet の門・スコアだけ付け直す（較正のあと）")
    ap.add_argument("--set", action="append", default=[], help="設定の一時変更 a.b=値")
    args = ap.parse_args()

    cfg = apply_overrides(load_config(args.config, args.region), args.set)
    dbg = debug_run_dir(cfg, "05_search_refine")
    shutil.copy2(rpath(args.config) if args.config else ROOT / "config.yaml", dbg / "config_used.yaml")

    if args.rescore:
        rescore(args, cfg)
    elif not args.select_only:
        refine_region(args, cfg)
    if not args.no_select:
        select_and_report(args, cfg, dbg)
    log.info(f"debug: {dbg.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
