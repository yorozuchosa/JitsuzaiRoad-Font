"""Phase 1b（v2）: 部品の組み合わせ探索（B 型＝離れた部品の字、C 型＝輪の字）。

04a（全面の相関）では、シ の点や ！ の点のような小さな部品がスコアにほとんど効かず、本体の画だけが
合った場所が上位に来る。ここでは 01b の道路の部品から字の位置の仮説を立て、字の**部品ごとに**
道路が沿っているかを確かめる（partmatch.py）。

  B 型  字の長い部品（シ の払い、！ の棒、ニ の 2 本の棒…）の両端 ↔ 鎖（交差点〜交差点の 1 本道）の両端
  C 型  字の穴（０ ６ ９ ８ ％ ＠ 。゜ の輪）↔ 道に囲まれた面（ラケット型・輪・ロータリー・丸い面）

道路は 04a と同じ read_roads(purpose="search")、部品は 01b の search 集合
（data/parts/*_search_<地方>）、交差点も同じ集合の nodes_search（03 の junctions.npz と一致）。
周辺の文脈（住宅街の減点）も同じ集合から context.context_at で 04a と同じ式で数える。

出力  output/candidates/coarse_04b_<地方>.parquet（common.CAND_COLS ＋ 部品ごとの値）
      score = shape − 減点。shape = F_β(被覆率, 字の外接枠の中の precision)
      確認画像 output/debug/04b_search_parts/<日時>/

使い方
  python src/04b_search_parts.py --region shikoku [--chars シツソン]
"""
from __future__ import annotations

import argparse
import math
import time

import geopandas as gpd
import numpy as np
import pandas as pd
import pyproj
import shapely

import context as ctx
import partmatch as pm
from common import (ROOT, Timer, add_region_arg, apply_overrides, char_types, chars_for_route, debug_run_dir, get_logger, load_config,
                    read_roads, rpath, write_candidates, write_json)

log = get_logger("04b_parts")
RUN_ID = time.strftime("%Y%m%d-%H%M%S")


def load_parts(cfg, purpose):
    region = cfg["project"]["region"]
    d = rpath((cfg.get("parts_extract") or {}).get("out_dir", "data/parts"))
    chains = gpd.read_parquet(d / f"chains_{purpose}_{region}.parquet")
    faces = gpd.read_parquet(d / f"faces_{purpose}_{region}.parquet")
    nodes = np.load(d / f"nodes_{purpose}_{region}.npz")
    return chains, faces, nodes


def face_pool(faces, fc):
    keep = ((faces["circularity"] >= fc["circ_min"]) | faces["kind"].isin(fc["kinds_always"]))
    keep &= faces["noise_frac"] <= fc["noise_frac_max"]
    return pm.face_shape(faces[keep].reset_index(drop=True))


def chain_pool(chains, cc):
    keep = (chains["noise_frac"] <= cc["noise_frac_max"]) & (chains["chord_m"] >= cc["min_chord_m"])
    return pm.chain_ends(chains[keep].reset_index(drop=True))


def search_char(ch, G, typ, RI, chains, faces, sc):
    t0 = time.time()
    Fmin, Fmax = sc["frame_range_by_type"][typ]
    if typ == "C":
        H = pm.face_hyps(G, faces, Fmin, Fmax, sc["face"]["elong_tol"], sc["n_round_angles"])
    else:
        H = pm.chain_hyps(G, chains, Fmin, Fmax, sc["anchor_min_arc"], sc["max_anchors"], sc["straight_tol"],
                          sc["straight_min"])
    n0 = len(H)
    H0 = H
    H = pm.stage1(RI, G, H0, sc["tol_rel"], sc["key_min"])
    n1 = len(H)
    H = pm.stage2(RI, G, H, sc["tol_rel"], sc["beta"], sc["bbox_margin"])
    ok = gates(H, sc)
    n2 = int(ok.sum())
    M = H[ok].assign(tier="main")
    # 準候補（fallback）：本来の門の合格が少ない字だけ、門を 1 段緩めた候補を別の印で残す（2026-12-09 の保険）
    fb = sc.get("fallback") or {}
    F = M.iloc[:0]
    if fb.get("enabled", True) and n2 < fb.get("if_below", 5):
        Hf = pm.stage1(RI, G, H0, sc["tol_rel"], fb.get("key_min", sc["key_min"]))
        Hf = pm.stage2(RI, G, Hf, sc["tol_rel"], sc["beta"], sc["bbox_margin"])
        okf = gates(Hf, sc, fb.get("relax", {})) & ~gates(Hf, sc)
        F = Hf[okf].assign(tier="fallback")
    H = pd.concat([M, F], ignore_index=True)
    # 画の端の外へ道が同じ向きに続いている分だけ shape を下げる（端が見えない）
    H["shape"] = H["shape"] * (1 - sc["end_weight"] * (1 - H["end_open"]))
    # 本来の候補を先に NMS し、準候補は本来の候補と重ならない所だけ残す
    Hm = pm.nms(H[H["tier"] == "main"], "shape", sc["nms_radius_frac"])
    Hf = pm.nms(pd.concat([Hm, H[H["tier"] == "fallback"]], ignore_index=True)
                .assign(_k=lambda d: d["shape"] + (d["tier"] == "main") * 10), "_k", sc["nms_radius_frac"])
    Hf = Hf[Hf["tier"] == "fallback"].drop(columns="_k").head(fb.get("topk", 50))
    H = pd.concat([Hm, Hf], ignore_index=True)
    st = {"hyps": n0, "stage1": n1, "pass": n2, "after_nms": len(Hm), "fallback": len(Hf),
          "sec": round(time.time() - t0, 1)}
    return H, st


def gates(H, sc, relax=None):
    """本来の門（relax で各下限を緩める）。dot_end は search_parts.dot_end_check で外せる（前後比較用）。"""
    r = relax or {}
    g = lambda k: sc[k] - r.get(k, 0.0)
    ok = ((H["part_cov_min"] >= g("part_cov_min")) & (H["coverage"] >= g("coverage_min"))
          & (H["precision"] >= g("precision_min")) & (H["gap_open"] >= g("gap_open_min"))
          & (H["short_end_open"] >= g("short_end_open_min")))
    if sc.get("dot_end_check", True):
        ok &= H["dot_end"] > 0
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--chars", default=None, help="探す字（省略時は config.routes で 04b に振り分けた字）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-debug", action="store_true")
    ap.add_argument("--set", action="append", default=[], help="設定の一時変更 a.b=値（前後比較の再現用）")
    args = ap.parse_args()

    cfg = apply_overrides(load_config(args.config, args.region), args.set)
    sc = cfg["search_parts"]
    region = cfg["project"]["region"]
    chars = chars_for_route(cfg, "04b", args.chars)
    types = char_types(cfg)
    log.info(f"[{region}] 04b chars: {chars}")

    with Timer(log, "load roads + parts + index"):
        g = read_roads(cfg, columns=["u", "v"], purpose=sc["roads"])
        chains, faces, nodes = load_parts(cfg, sc["roads"])
        chains = chain_pool(chains, sc["chain"])
        faces = face_pool(faces, sc["face"])
        RI = pm.RoadIndex(g, sc["spacings_m"], sc["spacing_frac"], sc["dir_tol_deg"])
        field = ctx.SegmentField(g)
        k3 = nodes["deg"] >= 3
        jxy = (nodes["x"][k3], nodes["y"][k3])
    log.info(f"roads {len(g):,}  chains {len(chains):,}  faces {len(faces):,}  "
             f"road points {[len(l[0]) for l in RI.levels]}")
    G = pm.load_glyphs(cfg, chars, sc["fonts"][0])
    rivals = pm.load_rivals(cfg, chars, sc["rival_top"])
    pm.prepare_rivals(cfg, rivals, sc["fonts"][0])

    res, stats = [], {}
    for ch in chars:
        typ = types[ch]["type"]
        H, st = search_char(ch, G[ch], typ, RI, chains, faces, sc)
        H = H.head(sc["context_topn"])
        cm = ctx.context_at(field, jxy, H["cx"], H["cy"], H["frame_m"], cfg["context"])
        for k, v in cm.items():
            H[k if k != "penalty" else "ctx_penalty"] = v
        # 紛らわしい字（シ↔ツ など）の形の方が合う地点は、その差だけ下げる
        rs, rw = pm.rival_check(RI, G[ch], rivals[ch], H, sc)
        H["rival"], H["rival_shape"] = rw, rs
        H["rival_margin"] = H["shape"] - rs
        H["score"] = H["shape"] - H["ctx_penalty"] - np.maximum(0.0, -H["rival_margin"])
        # 本来の候補を先に、準候補はその後ろ（順位も続き番号）
        H = (H.assign(_m=H["tier"] == "main").sort_values(["_m", "score"], ascending=False).drop(columns="_m")
             .head(sc["topk_per_char"] + (sc.get("fallback") or {}).get("topk", 50)).reset_index(drop=True))
        H["rank"] = np.arange(1, len(H) + 1)
        H["type"] = typ
        stats[ch] = st | {"kept": len(H), "top_score": round(float(H["score"].max()), 3) if len(H) else None}
        log.info(f"  {ch}({typ}) hyps {st['hyps']:,} → 段1 {st['stage1']:,} → 合格 {st['pass']:,} → "
                 f"NMS {st['after_nms']:,}  準候補 {st['fallback']}  {st['sec']}s  top {stats[ch]['top_score']}")
        res.append(H)
    df = pd.concat(res, ignore_index=True) if res else pd.DataFrame()

    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)
    df["lon"], df["lat"] = inv.transform(df["cx"].to_numpy(), df["cy"].to_numpy())
    df["angle_deg"] = ((np.degrees(df["angle"]) + 180) % 360) - 180
    df["font"] = rpath(cfg["templates"]["fonts"][sc["fonts"][0]]).stem   # 04a・05 と同じく書体名
    df["route"] = "04b"
    df["region"] = region
    df["run_id"] = RUN_ID
    df["mu"] = cfg["context"]["mu"]
    out = args.out or None
    p = write_candidates(cfg, df, "04b", path=rpath(out) if out else None)
    log.info(f"wrote {p.relative_to(ROOT)} ({len(df):,})")

    if not args.no_debug:
        dbg = debug_run_dir(cfg, "04b_search_parts")
        gallery(cfg, df, G, g, dbg, sc["gallery_topn"])
        write_json(dbg / "stats.json", {"region": region, "chars": stats, "config": sc})
        log.info(f"debug: {dbg.relative_to(ROOT)}")


def gallery(cfg, df, G, g, dbg, topn):
    geoms = g.geometry.values
    tree = shapely.STRtree(geoms)
    for ch in df["char"].unique():
        d = df[df["char"] == ch].head(topn)

        def lab(r):
            return [f"{'準' if r.tier == 'fallback' else '#'}{r.rank} {r.score:.2f} 形{r.shape:.2f} {r.rival}{r.rival_shape:.2f}", f"被{r.coverage:.2f} 最小{r.part_cov_min:.2f} 精{r.precision:.2f}",
                    f"{r.frame_m:.0f}m 周{r.ring_lines:.1f} 格{r.grid:.2f} 隙{r.gap_open:.1f} 端{r.end_open:.1f}"]

        cells = pm.gallery_cells(d, G, tree, geoms, 200, lab)
        pm.sheet(cells, 6, f"04b {ch}（{cfg['project']['region']}）上位 {len(d)}：灰＝道路、色点＝字の線（部品ごとに色）",
                 dbg / f"top_{ord(ch):05x}_{ch}.png")


if __name__ == "__main__":
    main()
