"""v2 アルゴリズムによる「v1 弱点ひらがな 22 字」のリベンジ再探索（全国 8 地方）。

方針（2026-12-09 ユーザー指示）:
  - v1 フォルダ（E:\\YouTube制作\\road-font-project）は絶対に書き換えない。
  - 出力はカタカナ等の top_candidates.json / episodes とは完全別ファイルにする。
  - ひらがなの選定だけ、v1 の地点の 1 km 除外（used_m）は 0 にする。
    一方でカタカナ等（v2 の top_candidates.json）との「別の字は 1 km」は効かせる。
  - 較正の重みは v1 のひらがなで学習したものなので、v1 と比べるとき・並べるときは
    必ず 1 字抜きの重み・順位（cal_loco_rank）を使う。
  - review_hiragana.html はライトテーマで、各字の先頭に v1 採用地点を置き、既定を「v1 のまま」にする。
    新しい候補は並べて比較でき、v1 との形（shape）の差・1 字抜き機械順位（cal_loco_rank）の差を表示する。
  - 同じ字の v1 と v2 の比較素材は output/video_assets/hiragana_v1_vs_v2/ に残す（上書き・削除なし）。
  - PLAN.md の P9 はまだ変えない。

出力先:
  output/candidates/hiragana_revenge/coarse_04a_<地方>.parquet
  output/candidates/hiragana_revenge/coarse_04b_<地方>.parquet
  output/candidates/hiragana_revenge/refined_<地方>.parquet
  output/candidates/hiragana_revenge/refined_all.parquet
  output/candidates/hiragana_revenge/top_candidates_hiragana.json
  output/debug/hiragana_revenge/<実行日時>/top_NN_<字>.png & v1_vs_v2_compare.png
  output/video_assets/hiragana_v1_vs_v2/（v1 vs v2 比較表・比較画像・ひらがな候補エピソード）
  output/candidates/review_hiragana/review_hiragana.html
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pyproj
import torch
from tqdm import tqdm

import context as ctx
import partmatch as pm
import refine_metrics as rm
import refine_pose as rp
from common import (ROOT, RUN_ID, Timer, debug_run_dir, get_logger, imwrite, load_config, read_roads, rel, rpath,
                    video_asset, write_json)

log = get_logger("hira_revenge")

DEFAULT_CHARS = "あうおかきけそなぬねのはふほみむめやゆよらる"   # P6 較正で v2 門に引っかかった 22 字
REGIONS = ["hokkaido", "tohoku", "kanto", "chubu", "kansai", "chugoku", "shikoku", "kyushu"]
OUT_ROOT = ROOT / "output" / "candidates" / "hiragana_revenge"
REVIEW_ROOT = ROOT / "output" / "candidates" / "review_hiragana"


def all_char_types(cfg) -> dict:
    return json.loads((rpath(cfg["templates"]["out_dir"]) / "templates_meta.json").read_text(encoding="utf-8"))["chars"]


def _load_mod(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "src" / filename)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- 04a（_v1 テンプレート版）
def load_banks_v1(cfg, lam: float, chars_sel: str, font_idx, sym_skip: bool):
    tcfg = cfg["templates"]
    tdir = rpath(tcfg["out_dir"])
    suf = tcfg.get("v1_suffix", "_v1")
    zones, uniq, fonts = [], [], []
    chars = angles = None
    for fi in font_idx:
        stem = rpath(tcfg["fonts"][fi]).stem
        d = np.load(tdir / f"{stem}{suf}.npz")
        c, a = "".join(d["chars"].tolist()), d["angles"]
        if chars is None:
            chars, angles = c, a
        zones.append(d["coarse_zone"])
        uniq.append(d["angle_unique"] if sym_skip else np.ones(d["coarse_zone"].shape[:2], bool))
        fonts.append(stem)
    idx = [chars.index(ch) for ch in chars_sel]
    Z = np.stack(zones, 1)[idx]
    U = np.stack(uniq, 1)[idx]
    pos, neg = (Z == 1), (Z == -1)
    npos = pos.sum((-1, -2), keepdims=True).clip(min=1)
    if tcfg.get("negative_norm", "per_pixel") == "per_pixel":
        W = pos / npos - lam * neg / npos
    else:
        W = pos / npos - lam * neg / neg.sum((-1, -2), keepdims=True).clip(min=1)
    kernels = {}
    for ci, ch in enumerate(chars_sel):
        fa = [(f, a) for f in range(Z.shape[1]) for a in range(Z.shape[2]) if U[ci, f, a]]
        kernels[ch] = (np.stack([W[ci, f, a] for f, a in fa]).astype(np.float32), fa)
    return kernels, Z, fonts, angles


def run_04a(m04a, cfg, region: str, chars: str, out_dir: Path) -> Path:
    out = out_dir / f"coarse_04a_{region}.parquet"
    raw_out = out_dir / f"coarse_raw_04a_{region}.parquet"
    if out.exists():
        log.info(f"[{region}] 04a SKIP (exists)")
        return out
    scfg, rcfg, ccfg = cfg["search_coarse"], cfg["raster"], cfg["context"]
    lam = float(cfg["templates"]["background_penalty"])
    font_idx = list(scfg.get("fonts", [0]))
    sym_skip = bool(scfg.get("symmetry_skip", True))
    tiles_root = rpath(cfg["data"]["tiles_dir"]) / rpath(cfg["data"]["filtered_out"]).stem
    dev = torch.device(scfg.get("device", "cuda") if torch.cuda.is_available() else "cpu")
    kernels, Z, fonts, angles = load_banks_v1(cfg, lam, chars, font_idx, sym_skip)
    s = Z.shape[-1]
    nms_px = max(1, int(round(scfg["nms_radius_frac"] * s)))
    types = all_char_types(cfg)
    fbt = scfg["frames_by_type"]
    plan = {}
    for fm in rcfg["frame_widths_m"]:
        cs_ = "".join(ch for ch in chars if float(fm) in [float(x) for x in fbt[types[ch]["type"]]])
        if cs_:
            plan[float(fm)] = cs_

    log.info(f"[{region}] 04a START  device={dev}  chars={len(chars)} ({chars})  kernels={sum(len(v[1]) for v in kernels.values())}")
    with Timer(log, f"[{region}] 04a load roads"):
        field = ctx.SegmentField(read_roads(cfg, columns=[]))
        jz = np.load(tiles_root / "junctions.npz")
        jX, jY = jz["x"], jz["y"]

    raw_k = max(scfg["raw_topk_per_tile_per_char"], scfg["topk_per_tile_per_char"])
    rows, gcache = [], {}
    with Timer(log, f"[{region}] 04a total"):
        for fm, fchars in plan.items():
            label = f"{int(fm)}m"
            index = json.loads((tiles_root / label / "index.json").read_text(encoding="utf-8"))
            tiles = index["tiles"]
            have = {(t["row"], t["col"]) for t in tiles}
            mpp, T, ov = index["mpp"], index["tile_px"], index["overlap_px"]
            if fchars not in gcache:
                gcache.clear()
                gcache[fchars] = m04a.build_groups(kernels, fchars, chars, scfg["kernels_per_batch"], scfg["block_px"], dev)
            groups = gcache[fchars]
            for t in tqdm(tiles, desc=f"{region} {label}", ncols=88, mininterval=10):
                m = m04a.read_mask(tiles_root / label / t["file"])
                jx = (jX - index["origin_x"]) / mpp - t["x_px"]
                jy = (index["origin_y"] - jY) / mpp - t["y_px"]
                orient = field.rasters(index["origin_x"], index["origin_y"], mpp, t["x_px"], t["y_px"], *m.shape)
                cm = ctx.context_maps(m, ctx.junction_raster(jx, jy, m.shape), orient, s, mpp, ccfg)
                h = s // 2
                Hv, Wv = m.shape[0] - s + 1, m.shape[1] - s + 1
                pen = cm["penalty"][h:h + Hv, h:h + Wv] if ccfg["mu"] > 0 else None
                core = m04a.tile_core(t, have, T, ov, s)
                hits = m04a.search_tile(m, m04a.soften(m, rcfg["coarse_blur_sigma_px"]), groups, s,
                                        scfg["peak_threshold"], nms_px, raw_k, scfg["min_block_road_px"], dev,
                                        pen=pen, core=core)
                for ci, score, corr, y, x, k, gi in hits:
                    f, a = groups[gi][2][k]
                    cy_, cx_ = y + h, x + h
                    ch = chars[ci]
                    rows.append((ch, types[ch]["type"], fonts[f], float(angles[a]), fm, mpp, t["file"], x, y,
                                 index["origin_x"] + (t["x_px"] + x + s / 2) * mpp,
                                 index["origin_y"] - (t["y_px"] + y + s / 2) * mpp, score, corr,
                                 *(float(ctx.at(cm, kk, cy_, cx_)) for kk in
                                   ("penalty", "dens_in", "dens_ring", "ring_lines", "grid", "junc_km2"))))
    gcache.clear()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    df = pd.DataFrame(rows, columns=["char", "type", "font", "angle_deg", "frame_m", "mpp", "tile", "tx", "ty",
                                     "cx", "cy", "score", "corr", "ctx_penalty", "density", "dens_ring", "ring_lines",
                                     "grid", "junc_km2"])
    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)
    common_cols = {"route": "04a", "background_penalty": lam, "mu": float(ccfg["mu"]), "region": region, "run_id": RUN_ID}
    raw = df.assign(**common_cols, rank=0)
    raw["lon"], raw["lat"] = inv.transform(raw["cx"].to_numpy(), raw["cy"].to_numpy())
    raw.to_parquet(raw_out, index=False)

    df = m04a.global_nms(df, scfg["nms_radius_frac"], scfg["topk_per_char"])
    df["lon"], df["lat"] = inv.transform(df["cx"].to_numpy(), df["cy"].to_numpy())
    df = df.assign(**common_cols)
    df.to_parquet(out, index=False)
    log.info(f"[{region}] 04a DONE  raw={len(raw):,}  kept={len(df):,}")
    return out


# ---------------------------------------------------------------- 04b（部品・輪）
def run_04b(m04b, cfg, region: str, chars: str, out_dir: Path) -> Path:
    out = out_dir / f"coarse_04b_{region}.parquet"
    if out.exists():
        log.info(f"[{region}] 04b SKIP (exists)")
        return out
    types = all_char_types(cfg)
    bc_chars = "".join(c for c in chars if types[c]["type"] in ("B", "C"))
    if not bc_chars:
        return out
    sc = cfg["search_parts"]
    log.info(f"[{region}] 04b START  chars={len(bc_chars)} ({bc_chars})")
    with Timer(log, f"[{region}] 04b load roads+parts"):
        g = read_roads(cfg, columns=["u", "v"], purpose=sc["roads"])
        chains, faces, nodes = m04b.load_parts(cfg, sc["roads"])
        chains = m04b.chain_pool(chains, sc["chain"])
        faces = m04b.face_pool(faces, sc["face"])
        RI = pm.RoadIndex(g, sc["spacings_m"], sc["spacing_frac"], sc["dir_tol_deg"])
        field = ctx.SegmentField(g)
        k3 = nodes["deg"] >= 3
        jxy = (nodes["x"][k3], nodes["y"][k3])
    G = pm.load_glyphs(cfg, bc_chars, sc["fonts"][0])
    rivals = pm.load_rivals(cfg, bc_chars, sc["rival_top"])
    pm.prepare_rivals(cfg, rivals, sc["fonts"][0])
    font0 = rpath(cfg["templates"]["fonts"][sc["fonts"][0]]).stem
    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)

    res = []
    with Timer(log, f"[{region}] 04b total"):
        for ch in bc_chars:
            typ = types[ch]["type"]
            H, st = m04b.search_char(ch, G[ch], typ, RI, chains, faces, sc)
            H = H.head(sc["context_topn"])
            cm = ctx.context_at(field, jxy, H["cx"], H["cy"], H["frame_m"], cfg["context"])
            for k, v in cm.items():
                H[k if k != "penalty" else "ctx_penalty"] = v
            rs, rw = pm.rival_check(RI, G[ch], rivals[ch], H, sc)
            H["rival"], H["rival_shape"] = rw, rs
            H["rival_margin"] = H["shape"] - rs
            H["score"] = H["shape"] - H["ctx_penalty"] - np.maximum(0.0, -H["rival_margin"])
            H = (H.assign(_m=H["tier"] == "main").sort_values(["_m", "score"], ascending=False).drop(columns="_m")
                 .head(sc["topk_per_char"] + (sc.get("fallback") or {}).get("topk", 50)).reset_index(drop=True))
            H["rank"] = np.arange(1, len(H) + 1)
            H["type"], H["route"], H["font"], H["region"], H["run_id"] = typ, "04b", font0, region, RUN_ID
            H["angle_deg"] = np.degrees(H["angle"])
            if len(H):
                H["lon"], H["lat"] = inv.transform(H["cx"].to_numpy(), H["cy"].to_numpy())
            else:
                H["lon"], H["lat"] = np.zeros(0), np.zeros(0)
            log.info(f"  [{region}] {ch}({typ}) hyps={st['hyps']:,} → pass={st['pass']} nms={st['after_nms']} fb={st['fallback']} ({st['sec']}s)")
            res.append(H)
    df = pd.concat(res, ignore_index=True) if res else pd.DataFrame()
    df.to_parquet(out, index=False)
    log.info(f"[{region}] 04b DONE  kept={len(df):,}")
    return out


# ---------------------------------------------------------------- 05（精密評価）
def run_05(m05, cfg, region: str, out_dir: Path, workers: int) -> Path:
    out = out_dir / f"refined_{region}.parquet"
    if out.exists():
        log.info(f"[{region}] 05 SKIP (exists)")
        return out
    rc = cfg["search_refine"]
    frames = []
    for rt in ("04a", "04b"):
        p = out_dir / f"coarse_{rt}_{region}.parquet"
        if p.exists():
            d = pd.read_parquet(p)
            if len(d):
                frames.append(d)
    cand = pd.concat(frames, ignore_index=True)
    cand["coarse_tier"] = cand["tier"].fillna("main") if "tier" in cand else "main"
    log.info(f"[{region}] 05 START  candidates={len(cand):,}  routes={cand['route'].value_counts().to_dict()}  workers={workers}")

    recs = [{
        "char": r["char"], "font": r["font"], "cx": r["cx"], "cy": r["cy"],
        "frame_m": r["frame_m"], "angle_deg": r["angle_deg"],
        "_keep": {
            "route": r["route"], "type": r["type"], "coarse_rank": int(r["rank"]),
            "coarse_score": float(r["score"]), "coarse_tier": r["coarse_tier"],
            "coarse_frame_m": float(r["frame_m"]), "coarse_angle_deg": float(r["angle_deg"]),
        }
    } for r in cand.to_dict("records")]

    with Timer(log, f"[{region}] 05 pose ({len(recs):,})"):
        dfa = pd.DataFrame(rp.run_pool(cfg, recs, workers, "search", region))
    with Timer(log, f"[{region}] 05 metrics"):
        RC = rm.RoadContext(cfg, "search")
        df = rm.measure(cfg, RC, dfa, dfa[["char", "cx", "cy"]], {}, log)
        del RC
    df["region"] = region
    df = m05.add_lonlat(df, cfg["data"]["crs"])
    df = m05.reverse_geocode(df, m05.load_admin(cfg))
    df = m05.assign_tier(df, rc)
    df = m05.add_scores(cfg, df)
    df["run_id"] = RUN_ID
    df.to_parquet(out, index=False)
    log.info(f"[{region}] 05 DONE  rows={len(df):,}  tiers={df['tier'].value_counts().to_dict()}")
    return out


# ---------------------------------------------------------------- 1 字抜き（LOCO）較正スコア計算
def compute_loco_weights(m05b, base_cfg, target_chars: list[str]) -> tuple[dict, pd.DataFrame]:
    """各対象ひらがな ch について、ch 自身を除いた残り 45 字で学習した 1 字抜き重み w_loco(ch) を求める。"""
    cc = base_cfg["calibration"]
    v1m = pd.read_parquet(rpath(cc["measured"]))
    W_full = json.loads(rpath(cc["weights"]).read_text(encoding="utf-8"))
    feats = list(W_full["features"])
    lam = float(W_full["lambda"])
    Z_v1, mu, sd = m05b.standardize(v1m, feats)
    all_v1_chars = sorted(v1m["char"].unique())

    loco_info = {}
    for ch in target_chars:
        others = [c for c in all_v1_chars if c != ch]
        w = m05b.fit(m05b.pairs(v1m, Z_v1, others), lam)
        # v1 の 15 候補の中での 1 字抜き順位（05b の cal_loco_rank と完全一致）
        idx = np.flatnonzero((v1m["char"] == ch).to_numpy())
        s_v1 = Z_v1[idx] @ w
        c_idx = idx[v1m["chosen"].to_numpy()[idx]]
        v1_chosen_score = float((Z_v1[c_idx[0]] @ w)) if len(c_idx) == 1 else float("nan")
        v1_rank_in15 = int(np.sum(s_v1 > v1_chosen_score) + 1) if len(c_idx) == 1 else None
        loco_info[ch] = {
            "w": w, "mu": mu, "sd": sd, "feats": feats,
            "v1_loco_score": v1_chosen_score,
            "v1_cal_loco_rank_in15": v1_rank_in15,
        }
    return loco_info, v1m


def score_with_loco(df: pd.DataFrame, loco_info: dict) -> pd.DataFrame:
    """df の各行に、その字専用の 1 字抜き重みで計算した score_loco と cal_loco_rank を付与する。"""
    df = df.copy()
    scores = np.zeros(len(df), float)
    for ch, idx in df.groupby("char").indices.items():
        info = loco_info[ch]
        feats, mu, sd, w = info["feats"], info["mu"], info["sd"], info["w"]
        X = np.column_stack([df.iloc[idx][f].to_numpy(float) if f in df else np.full(len(idx), mu[j])
                             for j, f in enumerate(feats)])
        X = np.where(np.isnan(X), mu, X)
        scores[idx] = ((X - mu) / sd) @ w
    df["score_loco"] = scores
    df["score"] = scores   # 選定もバイアスの無い 1 字抜きスコアで行う
    # 合同プール（v2 全候補＋v1 採用地点 1 件）での 1 字抜き順位 cal_loco_rank を字ごとに算出
    cal_rank = np.zeros(len(df), int)
    v1_comb_rank = {}
    for ch, idx in df.groupby("char").indices.items():
        v1_s = loco_info[ch]["v1_loco_score"]
        s_arr = scores[idx]
        # 自分より score_loco が高い v2 候補の数 + (v1 の方が高ければ +1) + 1
        r_v2 = np.array([int(np.sum(s_arr > sv) + (1 if (not math.isnan(v1_s) and v1_s > sv) else 0) + 1) for sv in s_arr])
        cal_rank[idx] = r_v2
        v1_comb_rank[ch] = int(np.sum(s_arr > v1_s) + 1) if not math.isnan(v1_s) else None
    df["cal_loco_rank"] = cal_rank
    df["machine_rank"] = cal_rank
    return df, v1_comb_rank


def v2_katakana_used_sites(base_cfg) -> pd.DataFrame:
    """カタカナ等（v2 の top_candidates.json）の選定地点を読み込む（別の字 1 km 除外用）。
    v1 のひらがな・部品地点は含めない（used_m = 0 ルール）。"""
    p = rpath(base_cfg["search_refine"]["out_dir"]) / "top_candidates.json"
    if not p.exists():
        return pd.DataFrame(columns=["what", "lat", "lon"])
    top = json.loads(p.read_text(encoding="utf-8"))
    rows = []
    for ch, lst in top.get("chars", {}).items():
        for c in lst:
            rows.append({"what": f"v2:{ch}#{c['rank']}", "lat": float(c["lat"]), "lon": float(c["lon"])})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- review_hiragana.html（ライトテーマ・v1 先頭＆既定）
def build_review_hiragana_html(path: Path, data: dict):
    """ライトテーマの review_template.html をベースに、v1 先頭・既定 v1・v1 比差分表示に対応した HTML を出力する。"""
    tpl = (ROOT / "src" / "review_template.html").read_text(encoding="utf-8")
    tpl = tpl.replace("実在道路フォント v2.0 — 候補目視選定", "実在道路フォント v2.0 — ひらがな 22 字 再探索（v1 比較）")
    # 差し替え専用のバッジ・差分スタイルを追加
    extra_css = """
.card.v1card { background: #f8f6f0; border: 1.5px solid #9d9483; }
.card.v1card.sel { border: 2px solid #1f567d; background: #eef4f9; }
.card.v1card.sel .picked-stamp { background: #1f567d; }
.bdg.v1b { background: rgba(31, 86, 125, .92); color: #fff; }
.m-diff { font-size: 11px; color: var(--ink-2); background: #f3f1ea; padding: 2px 5px; border-radius: 2px; margin-top: 2px; }
.m-diff .up { color: var(--ok); font-weight: 700; }
.m-diff .dn { color: var(--none); font-weight: 700; }
.card.sel .m-diff { background: rgba(255,255,255,.72); }
"""
    tpl = tpl.replace("</style>", extra_css + "\n</style>")
    # JS のキー・既定 v1 選択・差分表示を差し替える
    tpl = tpl.replace('const KEY = "jrf-v2-review:" + DATA.run_id;',
                      'const KEY = "jrf-v2-hira-review:" + DATA.run_id;')
    # 初期状態：未設定の文字はすべて先頭（v1 のまま）を既定選択にする
    init_v1_js = """
for (const g of DATA.chars) {
  if (!S.chars[g.char] && g.cands.length && g.cands[0].is_v1) {
    S.chars[g.char] = { id: g.cands[0].id, status: "", note: "" };
  }
}
"""
    tpl = tpl.replace('let activeTab = "all";', init_v1_js + '\nlet activeTab = "all";')
    # バッジと v1 比較差分・v1 カード用スタンプ
    tpl = tpl.replace(
        '    `<span class="bdg">#${c.rank}</span>`,',
        '    c.is_v1 ? `<span class="bdg v1b">v1 採用（現在）</span>` : `<span class="bdg">#${c.rank}</span>`,',
    )
    tpl = tpl.replace(
        '    card.className = "card" + (c.tier === "fallback" ? " fb" : "");',
        '    card.className = "card" + (c.is_v1 ? " v1card" : "") + (c.tier === "fallback" ? " fb" : "");',
    )
    tpl = tpl.replace(
        '      <span class="picked-stamp">採用</span>',
        '      <span class="picked-stamp">${c.is_v1 ? "v1 のまま" : "差替候補"}</span>',
    )
    diff_snippet = """  const diffHtml = c.is_v1
    ? `<div class="m-diff">v1 基準（v1内 1字抜き <b>${c.v1_loco_in15 != null ? c.v1_loco_in15 + "位" : "—"}</b> ／ 合同 <b>${c.cal_loco_rank}位</b>）</div>`
    : (() => {
        const ds = c.delta_shape_vs_v1;
        const dr = c.delta_loco_rank_vs_v1;
        const sCls = ds != null ? (ds >= 0 ? "up" : "dn") : "";
        const rCls = dr != null ? (dr > 0 ? "up" : (dr < 0 ? "dn" : "")) : "";
        const sTxt = ds != null ? `<span class="${sCls}">形${ds >= 0 ? "+" : ""}${Math.round(ds * 100)}pt</span>` : "形—";
        const rTxt = dr != null ? `<span class="${rCls}">1字抜き ${c.cal_loco_rank}位 (${dr >= 0 ? "+" : ""}${dr})</span>` : `1字抜き ${c.cal_loco_rank}位`;
        return `<div class="m-diff">v1比：${sTxt} ・ ${rTxt}</div>`;
      })();
"""
    tpl = tpl.replace(
        '  const placeTxt = `${c.prefecture || ""}${c.municipality || "（行政界外）"}`;',
        diff_snippet + '  const placeTxt = `${c.prefecture || ""}${c.municipality || "（行政界外）"}`;',
    )
    tpl = tpl.replace(
        '      <div class="m-ctx">${ctxParts}</div>',
        '      ${diffHtml}\n      <div class="m-ctx">${ctxParts}</div>',
    )
    tpl = tpl.replace(
        '<span>機械${c.machine_rank}位</span>',
        '<span>1字抜き${c.cal_loco_rank}位</span>',
    )
    tpl = tpl.replace(
        'picked = `採用：<b>#${c.rank}${c.tier === "fallback" ? "準" : ""} ${c.prefecture || ""}${c.municipality || ""}（枠 ${fmtDist(c.frame_m)}）</b>`;',
        'picked = c.is_v1 ? `現在：<b>v1 のまま（${c.prefecture || ""}${c.municipality || ""}・枠 ${fmtDist(c.frame_m)}）</b>` : `差替選択：<b>#${c.rank}${c.tier === "fallback" ? "準" : ""} ${c.prefecture || ""}${c.municipality || ""}（枠 ${fmtDist(c.frame_m)}）</b>`;',
    )
    tpl = tpl.replace(
        'a.download = "review_selection.json";',
        'a.download = "review_hiragana_selection.json";',
    )
    tpl = tpl.replace(
        'toast("review_selection.json を書き出しました");',
        'toast("review_hiragana_selection.json を書き出しました");',
    )
    # タブのラベルをひらがな用に整理
    tpl = tpl.replace(
        '<button class="tab" data-tab="katakana">カタカナ</button>\n      <button class="tab" data-tab="digits">数字</button>\n      <button class="tab" data-tab="symbols">記号・゛゜</button>\n      <button class="tab" data-tab="fun">面白枠</button>',
        '<button class="tab" data-tab="katakana">部品欠け/輪抜け</button>',
    )
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    path.write_text(tpl.replace("/*__DATA__*/null", js), encoding="utf-8")


# ---------------------------------------------------------------- 全国選定＋前後比較＋review_hiragana.html
def select_and_build_review(m05, m05b, m06, base_cfg, chars: str, out_dir: Path, review_dir: Path):
    from vis import caption, grid

    rc = base_cfg["search_refine"]
    sel = dict(rc["selection"])
    dbg = debug_run_dir(base_cfg, "hiragana_revenge")

    files = [out_dir / f"refined_{r}.parquet" for r in REGIONS if (out_dir / f"refined_{r}.parquet").exists()]
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    regions = sorted(df["region"].unique())
    chars_order = [c for c in chars if c in set(df["char"])]
    log.info(f"select: {len(df):,} rows from {len(files)} region(s), {len(chars_order)} hiragana")

    # 1 字抜き（LOCO）較正スコアと cal_loco_rank を付与（v1 での過学習バイアスを完全に除去）
    loco_info, v1m = compute_loco_weights(m05b, base_cfg, chars_order)
    df, v1_comb_rank = score_with_loco(df, loco_info)

    # 除外ルール:
    #   - v1 の地点の 1 km 除外（used_m）は 0（v1 地点を除外しない）
    #   - カタカナ等（v2 の top_candidates.json）との「別の字 1 km」は効かせる（used_m = 1000 として渡す）
    used_v2 = v2_katakana_used_sites(base_cfg)
    sel_hira = dict(sel)
    sel_hira["used_m"] = float(sel["cross_char_m"])   # カタカナ等との 1 km 除外のみ適用（v1 地点は used_v2 に入れない＝0 m）
    log.info(f"exclusion: v1 sites=0m (disabled), v2 katakana/etc sites={len(used_v2):,} (1,000m)")
    df, conflicts, n_main, weak = m05.select(df, sel_hira, used_v2)
    df.to_parquet(out_dir / "refined_all.parquet", index=False)
    log.info(f"excluded near v2 sites={int(df['near_used'].sum()):,} / fallback used={''.join(sorted(weak)) or 'なし'}")

    S = df[df["selected_rank"] > 0].sort_values(["char", "selected_rank"])
    v1_chosen = v1m[v1m["chosen"]].set_index("char")
    v1_sel_json = {g["char"]: g for g in json.loads(rpath(sel["v1_selected"]).read_text(encoding="utf-8"))["glyphs"]}

    top = {}
    for ch in chars_order:
        v1r = v1_chosen.loc[ch] if ch in v1_chosen.index else None
        vg = v1_sel_json.get(ch)
        v1_shape = float(v1r["shape"]) if v1r is not None else None
        v1_rank_comb = v1_comb_rank.get(ch)
        v1_rank_in15 = loco_info[ch]["v1_cal_loco_rank_in15"]
        v1_score = loco_info[ch]["v1_loco_score"]

        entries = []
        # 先頭（#0）に v1 採用地点を置く
        if vg is not None and v1r is not None:
            entries.append({
                "rank": 0, "is_v1": True, "tier": "v1",
                "band": "小" if vg["frame_m"] < 400 else ("中" if vg["frame_m"] < 1200 else "大"),
                "pass": "v1", "route": "v1",
                "lat": round(float(vg["lat"]), 6), "lon": round(float(vg["lon"]), 6),
                "angle_deg": float(vg["angle_deg"]), "frame_m": float(vg["frame_m"]),
                "font": str(vg["font"]),
                "score": round(float(v1_score), 4), "score_loco": round(float(v1_score), 4),
                "cal_loco_rank": int(v1_rank_comb) if v1_rank_comb is not None else None,
                "v1_loco_in15": int(v1_rank_in15) if v1_rank_in15 is not None else None,
                "machine_rank": int(v1_rank_comb) if v1_rank_comb is not None else None,
                "shape": round(v1_shape, 4),
                "coverage": round(float(v1r["coverage"]), 4),
                "part_cov_min": round(float(v1r["part_cov_min"]), 4),
                "comp_cov_min": round(float(v1r["comp_cov_min"]), 4),
                "hole_closed": round(float(v1r["hole_closed"]), 4),
                "gap_open": round(float(v1r["gap_open"]), 4),
                "precision": round(float(v1r["precision"]), 4),
                "f1": round(float(v1r["f1"]), 4) if pd.notna(v1r.get("f1")) else None,
                "rival": str(v1r["rival"]) if pd.notna(v1r.get("rival")) else "",
                "rival_margin": round(float(v1r["rival_margin"]), 4) if pd.notna(v1r.get("rival_margin")) else None,
                "grid": round(float(v1r["grid"]), 3) if pd.notna(v1r.get("grid")) else None,
                "ring_lines": round(float(v1r["ring_lines"]), 3) if pd.notna(v1r.get("ring_lines")) else None,
                "uniqueness": round(float(v1r["uniqueness"]), 3) if pd.notna(v1r.get("uniqueness")) else None,
                "road_types": str(v1r["road_types"]) if pd.notna(v1r.get("road_types")) else "",
                "road_length_m": round(float(vg["road_length_m"]), 1) if vg.get("road_length_m") is not None else None,
                "prefecture": str(vg.get("prefecture", "")), "municipality": str(vg.get("municipality", "")),
                "region": str(vg["region"]), "crs": str(vg["crs"]),
                "cx": round(float(vg["cx"]), 2), "cy": round(float(vg["cy"]), 2),
                "meridian_convergence_deg": round(float(vg.get("meridian_convergence_deg", 0.0)), 3),
                "delta_shape_vs_v1": 0.0, "delta_loco_rank_vs_v1": 0,
            })

        g = S[S["char"] == ch]
        for r in g.itertuples():
            d_shape = round(float(r.shape) - v1_shape, 4) if v1_shape is not None else None
            # 順位の改善幅（正なら v2 の方が上位：例 v1 42位・v2 1位 → +41）
            d_rank = int(v1_rank_comb - int(r.cal_loco_rank)) if v1_rank_comb is not None else None
            entries.append({
                "rank": int(r.selected_rank), "is_v1": False,
                "tier": str(r.tier), "band": str(r.band), "pass": str(r.sel_pass), "route": str(r.route),
                "lat": round(float(r.lat), 6), "lon": round(float(r.lon), 6),
                "angle_deg": float(r.angle_deg), "frame_m": float(r.frame_m), "font": str(r.font),
                "score": round(float(r.score_loco), 4), "score_loco": round(float(r.score_loco), 4),
                "cal_loco_rank": int(r.cal_loco_rank), "machine_rank": int(r.cal_loco_rank),
                "v1_loco_in15": int(v1_rank_in15) if v1_rank_in15 is not None else None,
                "shape": round(float(r.shape), 4),
                "coverage": round(float(r.coverage), 4),
                "part_cov_min": round(float(r.part_cov_min), 4),
                "comp_cov_min": round(float(r.comp_cov_min), 4),
                "hole_closed": round(float(r.hole_closed), 4),
                "gap_open": round(float(r.gap_open), 4),
                "precision": round(float(r.precision), 4),
                "f1": round(float(r.f1), 4) if pd.notna(r.f1) else None,
                "rival": str(r.rival) if pd.notna(r.rival) else "",
                "rival_margin": round(float(r.rival_margin), 4),
                "grid": round(float(r.grid), 3),
                "ring_lines": round(float(r.ring_lines), 3) if pd.notna(r.ring_lines) else None,
                "crossings_excess": round(float(r.crossings_excess), 3) if pd.notna(r.crossings_excess) else None,
                "uniqueness": round(float(r.uniqueness), 3),
                "road_types": str(r.road_types) if pd.notna(r.road_types) else "",
                "road_length_m": round(float(r.road_length_m), 1) if pd.notna(r.road_length_m) else None,
                "prefecture": str(r.prefecture), "municipality": str(r.municipality),
                "region": str(r.region), "crs": str(r.crs),
                "cx": round(float(r.cx), 2), "cy": round(float(r.cy), 2),
                "meridian_convergence_deg": round(float(r.meridian_convergence_deg), 3),
                "delta_shape_vs_v1": d_shape, "delta_loco_rank_vs_v1": d_rank,
            })
        top[ch] = entries

    # 別ファイルに保存（カタカナの top_candidates.json とは完全に独立）
    write_json(out_dir / "top_candidates_hiragana.json", {
        "run_id": RUN_ID, "regions": regions, "scoring": "cal_loco (leave-one-char-out)",
        "exclusion": {"v1_used_m": 0, "v2_cross_char_m": float(sel["cross_char_m"]), "same_char_m": float(sel["same_char_m"])},
        "fallback_chars": "".join(sorted(weak)), "chars": top,
    })

    # ---- v1 採用地点 vs v2 #1 比較画像 & 動画素材（output/video_assets/hiragana_v1_vs_v2/）
    cache = m05.SharedCache(None)
    views = {}
    for region, g in S.groupby("region"):
        sh = cache.get(region, "search")
        for idx, r in zip(g.index, g.itertuples()):
            views[idx] = rp.upright_view(sh, r)

    v1_views = {}
    for ch in chars_order:
        if ch in v1_sel_json:
            vg = v1_sel_json[ch]
            sh = cache.get(vg["region"], "search")
            v1_views[ch] = rp.upright_view(sh, pd.Series({
                "char": ch, "font": vg["font"], "cx": vg["cx"], "cy": vg["cy"],
                "frame_m": vg["frame_m"], "angle_deg": vg["angle_deg"],
            }))

    summary, cmp_rows, cmp_cells = {}, [], []
    for i_ch, ch in enumerate(chars_order):
        g = S[S["char"] == ch]
        if g.empty:
            continue
        cells = [caption(views[idx], [
            f"#{r.selected_rank}{'準' if r.tier == 'fallback' else ''} [{r.band}] 1字抜{r.cal_loco_rank}位 形{r.shape:.2f}",
            f"{int(r.frame_m)}m {r.prefecture}{r.municipality}"], 13)
            for idx, r in zip(g.index, g.itertuples())]
        imwrite(dbg / f"top_{i_ch:02d}_{ch}.png", grid(cells, 6))
        summary[ch] = {"n": len(g), "bands": g["band"].value_counts().to_dict(),
                       "fallback": int((g["tier"] == "fallback").sum()), "n_main_nationwide": n_main.get(ch, 0)}

        best = g.iloc[0]
        v1r = v1_chosen.loc[ch] if ch in v1_chosen.index else None
        v1_s_loco = loco_info[ch]["v1_loco_score"]
        v1_rk_15 = loco_info[ch]["v1_cal_loco_rank_in15"]
        v1_rk_comb = v1_comb_rank.get(ch)
        d_shape = round(float(best["shape"]) - float(v1r["shape"]), 3) if v1r is not None else None
        d_rank = int(v1_rk_comb - int(best["cal_loco_rank"])) if v1_rk_comb is not None else None

        cmp_rows.append({
            "char": ch,
            "v1_place": f"{v1r['prefecture']}{v1r['municipality']}" if v1r is not None else "",
            "v1_frame_m": int(round(v1r["frame_m"])) if v1r is not None else None,
            "v1_shape": round(float(v1r["shape"]), 3) if v1r is not None else None,
            "v1_comp_cov_min": round(float(v1r["comp_cov_min"]), 3) if v1r is not None else None,
            "v1_hole_closed": round(float(v1r["hole_closed"]), 3) if v1r is not None else None,
            "v1_coverage": round(float(v1r["coverage"]), 3) if v1r is not None else None,
            "v1_gap_open": round(float(v1r["gap_open"]), 3) if v1r is not None else None,
            "v1_cal_loco_score": round(float(v1_s_loco), 4),
            "v1_cal_loco_rank_in15": v1_rk_15,
            "v1_cal_loco_rank_combined": v1_rk_comb,
            "v2_n_selected": int(len(g)),
            "v2_n_main": int(n_main.get(ch, 0)),
            "v2_top1_tier": str(best["tier"]),
            "v2_top1_place": f"{best['prefecture']}{best['municipality']}",
            "v2_top1_frame_m": int(round(best["frame_m"])),
            "v2_top1_shape": round(float(best["shape"]), 3),
            "v2_top1_comp_cov_min": round(float(best["comp_cov_min"]), 3),
            "v2_top1_hole_closed": round(float(best["hole_closed"]), 3),
            "v2_top1_coverage": round(float(best["coverage"]), 3),
            "v2_top1_gap_open": round(float(best["gap_open"]), 3),
            "v2_top1_cal_loco_score": round(float(best["score_loco"]), 4),
            "v2_top1_cal_loco_rank": int(best["cal_loco_rank"]),
            "delta_shape": d_shape,
            "delta_cal_loco_rank": d_rank,
            "v2_top1_route": str(best["route"]),
        })
        if ch in v1_views:
            left = caption(v1_views[ch], [
                f"v1「{ch}」 1字抜{v1_rk_comb}位(v1内{v1_rk_15}位) 形{v1r['shape']:.2f}",
                f"{int(v1r['frame_m'])}m 部品{v1r['comp_cov_min']:.2f} 輪{v1r['hole_closed']:.1f} {v1r['prefecture']}{v1r['municipality']}"], 11)
            right = caption(views[g.index[0]], [
                f"v2「{ch}」#1{'準' if best['tier']=='fallback' else ''} 1字抜{int(best['cal_loco_rank'])}位({d_rank:+d}) 形{best['shape']:.2f}({d_shape:+.2f})",
                f"{int(best['frame_m'])}m 部品{best['comp_cov_min']:.2f} 輪{best['hole_closed']:.1f} {best['prefecture']}{best['municipality']}"], 11)
            pair = np.hstack([left, np.full((left.shape[0], 4, 3), 180, np.uint8), right])
            cmp_cells.append(pair)

    write_json(dbg / "summary.json", summary)
    cmp_df = pd.DataFrame(cmp_rows)
    cmp_df.to_csv(dbg / "v1_vs_v2_compare.csv", index=False, encoding="utf-8-sig")
    if cmp_cells:
        imwrite(dbg / "v1_vs_v2_compare.png", grid(cmp_cells, 2))

    # 動画素材：output/video_assets/hiragana_v1_vs_v2/（上書き・削除なし）
    meta_va = {"chars": chars, "n_chars": len(chars_order), "total_selected": int(len(S)),
               "fallback_chars": "".join(sorted(weak)), "scoring": "cal_loco (leave-one-char-out)"}
    video_asset(base_cfg, "hiragana_v1_vs_v2", data=cmp_df, name=f"v1_vs_v2_hiragana_{RUN_ID}.csv",
                note="v1 で弱点があったひらがな 22 字の v1 採用 vs v2 再探索 #1 の比較表（1 字抜き cal_loco_rank 基準）",
                meta=meta_va)
    video_asset(base_cfg, "hiragana_v1_vs_v2", data=cmp_rows, name=f"v1_vs_v2_hiragana_{RUN_ID}.json",
                note="同じ比較表の JSON", meta=meta_va)
    if cmp_cells:
        video_asset(base_cfg, "hiragana_v1_vs_v2", src=dbg / "v1_vs_v2_compare.png",
                    name=f"v1_vs_v2_hiragana_{RUN_ID}.png",
                    note="v1 採用地点（左）vs v2 再探索 #1（右）の 22 字比較一覧画像（1 字抜き順位・形差分つき）",
                    meta=meta_va)

    # ひらがな専用エピソード一覧（カタカナの episodes とは別ファイル）
    ep_cols = [c for c in ("char", "selected_rank", "tier", "sel_pass", "band", "route", "prefecture", "municipality",
                           "lat", "lon", "frame_m", "angle_deg", "road_types", "score_loco", "cal_loco_rank", "shape",
                           "coverage", "comp_cov_min", "hole_closed", "precision", "gap_open", "rival", "rival_margin",
                           "grid", "ring_lines", "uniqueness", "region") if c in S]
    ep = S[ep_cols].copy()
    ep["tier"] = ep["tier"].map({"main": "本採用候補", "fallback": "準候補"}).fillna(ep["tier"])
    ep.to_csv(out_dir / f"episodes_hiragana_{RUN_ID}.csv", index=False, encoding="utf-8-sig")
    video_asset(base_cfg, "hiragana_v1_vs_v2", data=ep, name=f"episodes_hiragana_{RUN_ID}.csv",
                note="ひらがな 22 字リベンジ再探索の選定候補一覧（カタカナの episodes とは別ファイル）", meta=meta_va)

    # ---- 専用 review_hiragana.html 生成（ライトテーマ・各字の先頭に v1 採用・既定は v1 のまま）
    review_dir.mkdir(parents=True, exist_ok=True)
    img_dir = review_dir / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    N, scale = int(base_cfg["review"]["view_px"]), float(base_cfg["review"]["view_scale"])
    skels = m06.load_skeletons_with_comp(base_cfg)
    types = all_char_types(base_cfg)

    items = []
    for ci, ch in enumerate(chars_order):
        for c in top[ch]:
            c["id"] = ("v1_" if c.get("is_v1") else "") + m06.cand_id(ch, c)
            rtag = "v1" if c.get("is_v1") else f"{c['rank']:02d}"
            c["stem"] = f"{ci:02d}_{rtag}_{c['id']}"
            items.append((ci, ch, c))

    by_reg = {}
    for it in items:
        by_reg.setdefault(it[2]["region"], []).append(it)

    with Timer(log, "review_hiragana road/glyph layers"):
        for region in sorted(by_reg):
            sh = rp.load_shared(load_config(region=region), "search")
            for _, ch, c in by_reg[region]:
                v = m06.View(c, N, scale)
                cv2.imencode(".png", m06.road_layer(sh, v))[1].tofile(str(img_dir / f"{c['stem']}_road.png"))
                pts, comp = skels[(c["font"], ch)]
                cv2.imencode(".png", m06.glyph_layer(pts, comp, v))[1].tofile(str(img_dir / f"{c['stem']}_glyph.png"))
            del sh

    f0 = Path(base_cfg["templates"]["fonts"][0]).stem
    char_entries = []
    for ci, ch in enumerate(chars_order):
        n_comp = int(len(np.unique(skels[(f0, ch)][1]))) if (f0, ch) in skels else 1
        char_entries.append({
            "char": ch, "index": ci, "group": "katakana", "type": types[ch]["type"],
            "n_comp": n_comp,
            "has_fallback": any(c.get("tier") == "fallback" for c in top[ch]),
            "rivals": [],   # 先頭カード自体が v1 採用地点なので重複サムネイル不要
            "cands": [{**c, "photo": (img_dir / f"{c['stem']}_photo.jpg").exists(),
                       "gsi": m06.gsi_link(c["lat"], c["lon"])} for c in top[ch]],
        })
    data = {
        "version": "2.0-hiragana-revenge",
        "run_id": RUN_ID, "built": RUN_ID, "regions": regions,
        "fallback_chars": "".join(sorted(weak)),
        "footer": base_cfg["video"]["dashboard_footer"],
        "comp_colors": m06.COMP_COLORS_CSS,
        "chars": char_entries,
    }
    build_review_hiragana_html(review_dir / "review_hiragana.html", data)
    log.info(f"wrote {rel(review_dir / 'review_hiragana.html')}  debug={rel(dbg)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chars", default=DEFAULT_CHARS)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--select-only", action="store_true")
    args = ap.parse_args()

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    m04a = _load_mod("m04a", "04_search_coarse.py")
    m04b = _load_mod("m04b", "04b_search_parts.py")
    m05 = _load_mod("m05", "05_search_refine.py")
    m05b = _load_mod("m05b", "05b_calibrate.py")
    m06 = _load_mod("m06", "06_export_review.py")

    if not args.select_only:
        for region in REGIONS:
            cfg = load_config(region=region)
            run_04a(m04a, cfg, region, args.chars, OUT_ROOT)
            run_04b(m04b, cfg, region, args.chars, OUT_ROOT)
            run_05(m05, cfg, region, OUT_ROOT, args.workers)

    base_cfg = load_config()
    select_and_build_review(m05, m05b, m06, base_cfg, args.chars, OUT_ROOT, REVIEW_ROOT)
    log.info("=== HIRAGANA REVENGE ALL DONE ===")


if __name__ == "__main__":
    main()
