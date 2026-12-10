"""Phase 1c（v2）: 面白枠の探索（D 型：１ ー ・ 、 「 」 ＋）。

D 型は形が単純なので「形が合うか」は合格・不合格だけにし、順位は**孤立度 × 大きさのインパクト**で付ける
（PLAN の決定：面白枠は孤立度×スケールのインパクト重視）。

道路集合は read_roads(purpose="simple")（駐車場だけ除く。構内の網・切れ端など珍しい道を落とさないため）。
部品（鎖・面・交差点の次数）も 01b の simple 集合（data/parts/*_simple_<地方>）を使い、周辺の文脈
（周辺の本数・格子らしさ・交差点密度）も同じ simple 集合の道路・交差点から数える。03 の探索タイル・
交差点（search 集合）は使わないので、04c の中では「字の形を当てる道路」と「孤立度を測る道路」が一致する。

仮説（partmatch.py）
  ー １ 「 」 、  字の線の両端 ↔ 鎖の両端（chain）
  ・             字の輪 ↔ 小さな面（face）
  ＋             次数 4 の交差点（腕の向きの 4θ 平均で向き）× 枠幅の段（node）

値
  shape_ok    被覆率・最小の画の被覆率・字の外接枠の precision・短い画の端 が下限以上
  iso_frame   枠全体の道路のうち字の線の上にある割合（枠の中が字だけなら 1）
  iso_ring    1 / (1 + 周辺の本数 ring_lines)（枠の外に道が無いほど 1）
  isolation   iso_frame × iso_ring
  impact      1 + log10(枠幅 / 100 m)（100 m で 1、1 km で 2、10 km で 3）
  score       isolation × impact
  分類の順位   rank_longest（isolation ≥ iso_min の中で枠幅の大きい順。「最長のー」）、
              rank_isolated（枠幅 ≥ frame_min_isolated の中で isolation の高い順。「いちばん孤立した＋」）

出力  output/candidates/coarse_04c_<地方>.parquet（common.CAND_COLS ＋ 上の値）
      確認画像 output/debug/04c_search_fun/<日時>/

使い方
  python src/04c_search_fun.py --region hokkaido [--chars ー＋]
"""
from __future__ import annotations

import argparse
import time

import geopandas as gpd
import numpy as np
import pandas as pd
import pyproj
import shapely

import context as ctx
import partmatch as pm
import topology
from common import (ROOT, Timer, add_region_arg, apply_overrides, char_types, chars_for_route, debug_run_dir, get_logger, load_config,
                    read_roads, rpath, write_candidates, write_json)

log = get_logger("04c_fun")
RUN_ID = time.strftime("%Y%m%d-%H%M%S")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--chars", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-debug", action="store_true")
    ap.add_argument("--set", action="append", default=[], help="設定の一時変更 a.b=値（前後比較の再現用）")
    args = ap.parse_args()

    cfg = apply_overrides(load_config(args.config, args.region), args.set)
    fc = cfg["search_fun"]
    region = cfg["project"]["region"]
    chars = chars_for_route(cfg, "04c", args.chars)
    types = char_types(cfg)
    log.info(f"[{region}] 04c chars: {chars}  roads={fc['roads']}")

    pdir = rpath((cfg.get("parts_extract") or {}).get("out_dir", "data/parts"))
    with Timer(log, "load roads + parts + index"):
        g = topology.retopo(read_roads(cfg, columns=["u", "v", "length_m"], purpose=fc["roads"]))
        chains = gpd.read_parquet(pdir / f"chains_{fc['roads']}_{region}.parquet")
        faces = gpd.read_parquet(pdir / f"faces_{fc['roads']}_{region}.parquet")
        nz = np.load(pdir / f"nodes_{fc['roads']}_{region}.npz")
        # 01b の nodes と、ここで数え直した次数が同じ集合のものか確かめる
        x, y, deg, ids = topology.nodes(g)
        if len(ids) != len(nz["osm_id"]) or not np.array_equal(ids, nz["osm_id"]) or not np.array_equal(deg, nz["deg"]):
            raise SystemExit("01b の nodes と道路集合が一致しません。01b_extract_parts.py を実行し直してください")
        chains = pm.chain_ends(chains[chains["chord_m"] >= fc["min_chord_m"]].reset_index(drop=True))
        faces = pm.face_shape(faces[(faces["circularity"] >= fc["face_circ_min"])
                                    | faces["kind"].isin(["lollipop", "ring", "roundabout"])].reset_index(drop=True))
        plus_nodes = pm.node_arms(g, (x, y, deg, ids), 4, 4)
        plus_nodes = plus_nodes[plus_nodes["r4"] >= fc["plus_r4_min"]].reset_index(drop=True)
        RI = pm.RoadIndex(g, fc["spacings_m"], fc["spacing_frac"], fc["dir_tol_deg"])
        field = ctx.SegmentField(g)
        k3 = deg >= 3
        jxy = (x[k3], y[k3])
    log.info(f"roads {len(g):,}  chains {len(chains):,}  faces {len(faces):,}  ＋ nodes {len(plus_nodes):,}")
    G = pm.load_glyphs(cfg, chars, fc["fonts"][0])
    Fmin, Fmax = fc["frame_range"]
    plus_frames = np.geomspace(Fmin, fc["plus_frame_max"], fc["plus_n_frames"])

    res, stats = [], {}
    for ch in chars:
        t0 = time.time()
        Gc = G[ch]
        if ch == "＋":
            H = pm.node_hyps(Gc, plus_nodes, plus_frames)
        elif Gc.holes and ch == "・":
            H = pm.face_hyps(Gc, faces, Fmin, Fmax, 0.3, 1)
        else:
            smin = (fc.get("straight_min_by_char") or {}).get(ch, fc["straight_min"])
            H = pm.chain_hyps(Gc, chains, Fmin, Fmax, 0.0, 1, fc["straight_tol"], smin)
        n0 = len(H)
        H = pm.stage1(RI, Gc, H, fc["tol_rel"], fc["key_min"])
        n1 = len(H)
        H = pm.stage2(RI, Gc, H, fc["tol_rel"], fc["beta"], fc["bbox_margin"])
        ok = ((H["coverage"] >= fc["coverage_min"]) & (H["part_cov_min"] >= fc["part_cov_min"])
              & (H["precision"] >= fc["precision_min"]) & (H["short_end_open"] >= fc["short_end_open_min"]))
        H = H[ok].reset_index(drop=True)
        n2 = len(H)
        if len(H):
            H["iso_frame"], _ = pm.precision(RI, Gc, H, fc["tol_rel"], whole_frame=True)
            H = pm.nms(H, "iso_frame", fc["nms_radius_frac"], fc["nms_frame_ratio"])
            H = H.sort_values("iso_frame", ascending=False).head(fc["context_topn"]).reset_index(drop=True)
            cm = ctx.context_at(field, jxy, H["cx"], H["cy"], H["frame_m"], cfg["context"])
            for k, v in cm.items():
                H[k if k != "penalty" else "ctx_penalty"] = v
            H["iso_ring"] = 1.0 / (1.0 + H["ring_lines"])
            H["isolation"] = H["iso_frame"] * H["iso_ring"]
            H["impact"] = 1.0 + np.log10(np.maximum(H["frame_m"], 1.0) / 100.0)
            H["score"] = H["isolation"] * H["impact"]
            L = H[H["isolation"] >= fc["iso_min_longest"]].sort_values("frame_m", ascending=False)
            H["rank_longest"] = H.index.map(pd.Series(np.arange(1, len(L) + 1), index=L.index)).astype("Int64")
            I = H[H["frame_m"] >= fc["frame_min_isolated"]].sort_values("isolation", ascending=False)
            H["rank_isolated"] = H.index.map(pd.Series(np.arange(1, len(I) + 1), index=I.index)).astype("Int64")
            keep = ((H["score"].rank(ascending=False) <= fc["topk_per_char"])
                    | (H["rank_longest"] <= fc["topk_per_category"]) | (H["rank_isolated"] <= fc["topk_per_category"]))
            H = H[keep.fillna(False)].sort_values("score", ascending=False).reset_index(drop=True)
            H["rank"] = np.arange(1, len(H) + 1)
        H["type"] = types[ch]["type"]
        st = {"hyps": n0, "stage1": n1, "shape_ok": n2, "kept": len(H), "sec": round(time.time() - t0, 1),
              "top_score": round(float(H["score"].max()), 3) if len(H) else None,
              "max_frame_iso": round(float(H.loc[H["rank_longest"] == 1, "frame_m"].max()), 0)
              if len(H) and (H["rank_longest"] == 1).any() else None}
        stats[ch] = st
        log.info(f"  {ch} hyps {n0:,} → 段1 {n1:,} → 形合格 {n2:,} → 残す {len(H):,}  {st['sec']}s  "
                 f"top {st['top_score']}  最長(孤立≥{fc['iso_min_longest']}) {st['max_frame_iso']} m")
        res.append(H)
    df = pd.concat([r for r in res if len(r)], ignore_index=True)

    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)
    df["lon"], df["lat"] = inv.transform(df["cx"].to_numpy(), df["cy"].to_numpy())
    df["angle_deg"] = ((np.degrees(df["angle"]) + 180) % 360) - 180
    df["font"] = rpath(cfg["templates"]["fonts"][fc["fonts"][0]]).stem   # 04a・05 と同じく書体名
    df["route"] = "04c"
    df["region"] = region
    df["run_id"] = RUN_ID
    df["roads"] = fc["roads"]
    p = write_candidates(cfg, df, "04c", path=rpath(args.out) if args.out else None)
    log.info(f"wrote {p.relative_to(ROOT)} ({len(df):,})")

    if not args.no_debug:
        dbg = debug_run_dir(cfg, "04c_search_fun")
        gallery(cfg, df, G, g, dbg, fc["gallery_topn"])
        write_json(dbg / "stats.json", {"region": region, "chars": stats, "config": fc})
        log.info(f"debug: {dbg.relative_to(ROOT)}")


def gallery(cfg, df, G, g, dbg, topn):
    geoms = g.geometry.values
    tree = shapely.STRtree(geoms)
    region = cfg["project"]["region"]

    def lab(r):
        return [f"#{r.rank} 面白{r.score:.2f} 孤立{r.isolation:.2f}",
                f"枠内{r.iso_frame:.2f} 周{r.ring_lines:.1f} 形{r.shape:.2f}",
                f"{r.frame_m:,.0f}m 長{'' if pd.isna(r.rank_longest) else int(r.rank_longest)} "
                f"孤{'' if pd.isna(r.rank_isolated) else int(r.rank_isolated)}"]

    for ch in df["char"].unique():
        d = df[df["char"] == ch]
        for name, sub, title in (
                ("score", d.sort_values("score", ascending=False).head(topn), "孤立度×大きさ の順"),
                ("longest", d.dropna(subset=["rank_longest"]).sort_values("rank_longest").head(12), "大きい順（孤立度が下限以上）"),
                ("isolated", d.dropna(subset=["rank_isolated"]).sort_values("rank_isolated").head(12), "孤立度の順（枠幅が下限以上）")):
            cells = pm.gallery_cells(sub, G, tree, geoms, 200, lab)
            pm.sheet(cells, 6, f"04c {ch}（{region}）{title}：白＝道路（駐車場だけ除外）、色＝字の線",
                     dbg / f"{name}_{ord(ch):05x}_{ch}.png")


if __name__ == "__main__":
    main()
