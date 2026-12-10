"""P6: 機械スコアの較正。v1 で人が選んだ 46 字を正解にして、05 の指標の重みを決める。

1. v1 の候補（reference/v1/top_candidates.json：46 字 × 15 件。8 地方）を、v2 の道路と v2 の 05 で測り直す
   （refine_pose で姿勢を詰め、refine_metrics の指標を測る。ひらがなは v1 のテンプレート・骨格・紛らわしい字）
2. 字ごとに「人が選んだ候補 − ほかの 14 件」の指標の差を作り、ペアごとのロジスティック回帰
   P(選ばれた方が上) = σ(w·(z_選 − z_他)) + L2 で w を決める（sklearn は使わず scipy.optimize）
3. L2 の強さは 1 字抜きの交差検証（その字を除いた 45 字で学習して、その字の順位を当てる）で選ぶ
4. 較正の前後で、人が選んだ候補が 15 件中何位になるかの表を出す
   - v1 の機械順位（v1 の final の順）
   - v2 の較正前のスコア（shape − 住宅街の減点 − 紛らわしい字に負けている分）の順位
   - 較正後（1 字抜き。その字は学習に使っていない＝正直な値）
   - 較正後（46 字全部で学習した最終の重み。参考）

出力:
  data/calibration/v1_measured.parquet   測り直した v1 の候補（--reuse で再利用）
  data/calibration/weights.json          05 が使う重み（特徴・平均・標準偏差・重み）
  output/video_assets/calibration/       較正の前後の表（CSV）・図・重み・要約（動画素材）
  output/debug/05b_calibrate/<日時>/
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd
from scipy.optimize import minimize

import refine_metrics as rm
import refine_pose as rp
from common import (RUN_ID, Timer, apply_overrides, debug_run_dir, get_logger, load_config, rel, rpath,
                    video_asset, write_json)

log = get_logger("05b_calib")


# ---------------------------------------------------------------- 1. 測り直す
def load_v1(cc) -> tuple[pd.DataFrame, dict]:
    top = json.loads(rpath(cc["v1_top"]).read_text(encoding="utf-8"))["chars"]
    sel = json.loads(rpath(cc["v1_selected"]).read_text(encoding="utf-8"))["glyphs"]
    chosen = {g["char"]: int(g["rank"]) for g in sel if g.get("rank")}
    rows = []
    for ch, lst in top.items():
        for e in lst:
            rows.append({"char": ch, "v1_rank": int(e["rank"]), "v1_final": e["final"], "v1_f1": e["f1"],
                         "font": e["font"], "region": e["region"], "cx": e["cx"], "cy": e["cy"],
                         "frame_m": e["frame_m"], "angle_deg": e["angle_deg"], "prefecture": e["prefecture"],
                         "municipality": e["municipality"], "lat": e["lat"], "lon": e["lon"]})
    df = pd.DataFrame(rows)
    df["chosen"] = df.apply(lambda r: chosen.get(r["char"]) == r["v1_rank"], axis=1)
    return df, chosen


def measure_v1(args, base_cfg, v1: pd.DataFrame) -> pd.DataFrame:
    cc = base_cfg["calibration"]
    pool_all = pd.read_parquet(rpath(cc["v1_refined"]), columns=["char", "cx", "cy", "region"])
    out = []
    for region, g in v1.groupby("region"):
        cfg = apply_overrides(load_config(args.config, region), args.set)
        recs = [{"char": r["char"], "font": r["font"], "cx": r["cx"], "cy": r["cy"], "frame_m": r["frame_m"],
                 "angle_deg": r["angle_deg"],
                 "_keep": {k: r[k] for k in ("v1_rank", "v1_final", "v1_f1", "chosen", "prefecture", "municipality",
                                             "lat", "lon")}}
                for r in g.to_dict("records")]
        with Timer(log, f"[{region}] pose ({len(recs)})"):
            d = pd.DataFrame(rp.run_pool(cfg, recs, args.workers or cfg["search_refine"]["workers"], "search",
                                         region))
        with Timer(log, f"[{region}] metrics"):
            RC = rm.RoadContext(cfg, "search")
            pool = pool_all[pool_all["region"] == region]
            m = rm.measure(cfg, RC, d, pool, {ch: ("v1",) for ch in d["char"].unique()})
            del RC
        m["region"] = region
        out.append(m)
        log.info(f"[{region}] {len(m)}/{len(g)} 件測れた")
    return pd.concat(out, ignore_index=True)


# ---------------------------------------------------------------- 2. ペアごとのロジスティック回帰
def standardize(df, feats):
    X = df[feats].to_numpy(float)
    med = np.nanmedian(X, 0)
    X = np.where(np.isnan(X), med, X)
    mu, sd = X.mean(0), X.std(0)
    sd = np.where(sd < 1e-6, 1.0, sd)
    return (X - mu) / sd, mu, sd


def pairs(df, Z, chars):
    D = []
    for ch in chars:
        idx = np.flatnonzero((df["char"] == ch).to_numpy())
        c = idx[df["chosen"].to_numpy()[idx]]
        if len(c) != 1:
            continue
        o = idx[idx != c[0]]
        D.append(Z[c[0]] - Z[o])
    return np.vstack(D) if D else np.zeros((0, Z.shape[1]))


def fit(D, lam):
    if len(D) == 0:
        return np.zeros(D.shape[1])

    def f(w):
        m = D @ w
        loss = np.logaddexp(0, -m).mean() + 0.5 * lam * (w @ w)
        s = -1 / (1 + np.exp(m))            # d/dm log(1+e^-m)
        g = D.T @ s / len(D) + lam * w
        return loss, g
    r = minimize(f, np.zeros(D.shape[1]), jac=True, method="L-BFGS-B")
    return r.x


def rank_of_chosen(df, score):
    out = {}
    for ch, idx in df.groupby("char").indices.items():
        s = score[idx]
        c = idx[df["chosen"].to_numpy()[idx]]
        if len(c) != 1:
            continue
        sc = score[c[0]]
        out[ch] = int(1 + np.sum(s > sc))
    return out


def loco(df, Z, lam):
    chars = sorted(df["char"].unique())
    score = np.zeros(len(df))
    for ch in chars:
        w = fit(pairs(df, Z, [c for c in chars if c != ch]), lam)
        idx = np.flatnonzero((df["char"] == ch).to_numpy())
        score[idx] = Z[idx] @ w
    return rank_of_chosen(df, score)


def stats(ranks: dict) -> dict:
    r = np.array(list(ranks.values()))
    return {"n": int(len(r)), "mean_rank": round(float(r.mean()), 2), "median_rank": float(np.median(r)),
            "top1": int((r == 1).sum()), "top3": int((r <= 3).sum()), "rank5_or_lower": int((r >= 5).sum())}


# ---------------------------------------------------------------- 欠けた部品のある人の選択（動画素材）
def missing_parts_sheet(args, df, gate_v, dbg):
    """人が選んだ候補のうち、離れた部品（点・はらい）がまるごと道に乗っていないもの。v1 の「開発の壁」の素材。"""
    from vis import caption, grid
    from common import imwrite
    bad = df[df["chosen"] & (df["comp_cov_min"] < gate_v)].sort_values("comp_cov_min")
    if bad.empty:
        return None, bad
    cells = []
    for region, g in bad.groupby("region"):
        sh = rp.load_shared(load_config(args.config, region), "search")
        for r in g.itertuples():
            cells.append(caption(rp.upright_view(sh, r), [
                f"「{r.char}」 v1 で採用（機械 {r.v1_rank} 位）",
                f"欠けた部品あり：部品の被覆 最小 {r.comp_cov_min:.0%}",
                f"{r.prefecture}{r.municipality} {int(r.frame_m)}m"], 13))
        del sh
    p = dbg / "v1_chosen_missing_parts.png"
    imwrite(p, grid(cells, min(5, len(cells))))
    return p, bad


# ---------------------------------------------------------------- 4. 図
def chart(table: pd.DataFrame, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    for f in ("BIZ UDGothic", "Yu Gothic", "Meiryo", "MS Gothic"):
        if any(f == x.name for x in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = f
            break
    t = table.sort_values(["v1_rank", "char"]).reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(13, 5.2), dpi=150)
    x = np.arange(len(t))
    ax.vlines(x, t["cal_loco_rank"], t["v1_rank"], color="#d6d6d6", lw=2, zorder=1)
    ax.scatter(x, t["v1_rank"], s=34, color="#9c9c9c", label="較正前（v1 の機械順位）", zorder=2)
    ax.scatter(x, t["cal_loco_rank"], s=40, color="#257de0", label="較正後（その字を除いて学習）", zorder=3)
    ax.set_xticks(x, t["char"], fontsize=11)
    ax.set_ylim(15.6, 0.4)
    ax.set_yticks([1, 3, 5, 10, 15])
    ax.set_ylabel("人が選んだ候補の機械順位（15 件中）")
    ax.grid(axis="y", color="#eeeeee", lw=0.8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_title(title, loc="left", fontsize=12, color="#191919")
    ax.tick_params(colors="#666666")
    ax.yaxis.label.set_color("#666666")
    ax.legend(frameon=False, loc="lower right", fontsize=10)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--reuse", action="store_true", help="測り直し済みの v1_measured.parquet を使う")
    ap.add_argument("--regions", default=None, help="測り直す地方（カンマ区切り。試験用）")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--no-write", action="store_true", help="weights.json を書かない（試験用）")
    ap.add_argument("--measure-only", action="store_true", help="測り直してキャッシュするだけ")
    ap.add_argument("--set", action="append", default=[])
    args = ap.parse_args()

    cfg = apply_overrides(load_config(args.config), args.set)
    cc = cfg["calibration"]
    dbg = debug_run_dir(cfg, "05b_calibrate")
    mpath = rpath(cc["measured"])
    v1, chosen = load_v1(cc)
    log.info(f"v1 候補 {len(v1)} 件・{v1['char'].nunique()} 字・人の選択 {len(chosen)} 字 / 地方 {sorted(v1['region'].unique())}")

    # 地方ごとに測ってキャッシュ（data/calibration/v1_measured_<地方>.parquet）。--reuse で測り済みの地方は飛ばす
    regions = args.regions.split(",") if args.regions else sorted(v1["region"].unique())
    parts = []
    for region in regions:
        rp_ = mpath.with_name(f"{mpath.stem}_{region}.parquet")
        if args.reuse and rp_.exists():
            parts.append(pd.read_parquet(rp_))
            continue
        m = measure_v1(args, cfg, v1[v1["region"] == region])
        rp_.parent.mkdir(parents=True, exist_ok=True)
        m.to_parquet(rp_, index=False)
        log.info(f"wrote {rel(rp_)}  ({len(m)} rows)")
        parts.append(m)
    if args.measure_only:
        return
    df = pd.concat(parts, ignore_index=True)
    missing = sorted(set(v1["region"]) - set(df["region"]))
    if missing:
        log.warning(f"まだ測っていない地方: {missing}（その地方の候補は較正に入らない）")
    else:
        df.to_parquet(mpath, index=False)
        log.info(f"wrote {rel(mpath)}  ({len(df)} rows)")

    # 選ばれた候補が測れなかった字は外す
    ok = df.groupby("char")["chosen"].sum() == 1
    lost = sorted(set(chosen) - set(ok[ok].index))
    df = df[df["char"].isin(ok[ok].index)].reset_index(drop=True)
    log.info(f"較正に使う字 {df['char'].nunique()}（測れなかった字: {''.join(lost) or 'なし'}）")

    feats = rm.FEATURES
    Z, mu, sd = standardize(df, feats)
    df["score_default"] = rm.default_score(df)

    # 本来の門を人の選択が通るか
    g = cfg["search_refine"]["gate"]
    ch_rows = df[df["chosen"]]
    gate_cols = {"hole_closed": "hole_closed_min", "comp_cov_min": "comp_cov_min", "part_cov_min": "part_cov_min", "coverage": "coverage_min", "precision": "precision_min",
                 "gap_open": "gap_open_min"}
    gate_report = {c: {"min": round(float(ch_rows[c].min()), 3), "p10": round(float(ch_rows[c].quantile(0.1)), 3),
                       "gate": g[k], "fail_chars": "".join(ch_rows.loc[ch_rows[c] < g[k], "char"])}
                   for c, k in gate_cols.items()}
    log.info("人の選択と門: " + json.dumps(gate_report, ensure_ascii=False))

    # L2 の強さを 1 字抜きで選ぶ
    cv = {}
    for lam in cc["lambdas"]:
        cv[lam] = stats(loco(df, Z, lam))
        log.info(f"λ={lam:<5} 1 字抜き {cv[lam]}")
    best = min(cv, key=lambda l: (cv[l]["mean_rank"], -l))
    w = fit(pairs(df, Z, sorted(df["char"].unique())), best)
    r_v1 = {ch: int(df[(df["char"] == ch) & df["chosen"]]["v1_rank"].iloc[0]) for ch in df["char"].unique()}
    r_def = rank_of_chosen(df, df["score_default"].to_numpy())
    r_loco = loco(df, Z, best)
    r_fit = rank_of_chosen(df, Z @ w)
    r_v2f = rank_of_chosen(df, df["final64"].to_numpy())   # v1 と同じ式を v2 の道路で

    order = cfg["chars"]["v1_base"]
    table = pd.DataFrame([{
        "char": ch, "v1_rank": r_v1[ch], "v2_final64_rank": r_v2f.get(ch), "v2_default_rank": r_def.get(ch),
        "cal_loco_rank": r_loco.get(ch), "cal_fit_rank": r_fit.get(ch),
        "place": "".join(df[(df["char"] == ch) & df["chosen"]][["prefecture", "municipality"]].iloc[0]),
        "frame_m": float(df[(df["char"] == ch) & df["chosen"]]["frame_m"].iloc[0]),
    } for ch in sorted(r_v1, key=order.index)])
    table["change"] = table["v1_rank"] - table["cal_loco_rank"]
    summ = {"run_id": RUN_ID, "lambda": best, "n_chars": int(len(table)), "lost_chars": "".join(lost),
            "v1_machine": stats(r_v1), "v2_final64": stats(r_v2f), "v2_default": stats(r_def),
            "calibrated_loco": stats(r_loco), "calibrated_fit": stats(r_fit), "cv": {str(k): v for k, v in cv.items()},
            "gate_vs_human": gate_report}
    wt = pd.DataFrame({"feature": feats, "weight": np.round(w, 4), "mean": np.round(mu, 4), "std": np.round(sd, 4)})
    wt = wt.reindex(wt["weight"].abs().sort_values(ascending=False).index)
    log.info("\n" + table.to_string(index=False))
    log.info("\n" + wt.to_string(index=False))
    log.info(json.dumps({k: summ[k] for k in ("v1_machine", "v2_default", "calibrated_loco", "calibrated_fit")},
                        ensure_ascii=False))

    # 例：v1 で 14 位だった「ふ」
    ex = table[table["v1_rank"] == table["v1_rank"].max()].iloc[0]
    title = (f"人が選んだ候補の機械順位：較正前 平均 {summ['v1_machine']['mean_rank']} 位 → 較正後 平均 "
             f"{summ['calibrated_loco']['mean_rank']} 位（例：「{ex['char']}」 {ex['v1_rank']} 位 → {ex['cal_loco_rank']} 位）")
    table.to_csv(dbg / "rank_table.csv", index=False, encoding="utf-8-sig")
    wt.to_csv(dbg / "weights.csv", index=False, encoding="utf-8-sig")
    write_json(dbg / "summary.json", summ)
    chart(table, dbg / "rank_before_after.png", title)

    mp, bad = missing_parts_sheet(args, df, g["comp_cov_min"], dbg)

    if not args.no_write:
        if mp is not None:
            video_asset(cfg, "calibration", src=mp,
                        note="v1 で人が採用した字のうち、点・はらいなどの部品がまるごと道に乗っていないもの"
                             "（v1 の精密評価は線全体の平均だったので、点が 1 つ欠けても数 % しか下がらなかった）",
                        meta={"chars": "".join(bad["char"]), "gate_comp_cov_min": g["comp_cov_min"]})
        W = {"run_id": RUN_ID, "features": feats, "mean": mu.tolist(), "std": sd.tolist(), "w": w.tolist(),
             "lambda": best, "summary": {k: summ[k] for k in ("v1_machine", "v2_default", "calibrated_loco")}}
        p = rpath(cc["weights"])
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():   # 前の重みは日時つきで残す
            p.rename(p.with_name(f"weights_{json.loads(p.read_text(encoding='utf-8')).get('run_id', 'old')}.json"))
        write_json(p, W)
        log.info(f"wrote {rel(p)}")
        meta = {k: summ[k] for k in ("lambda", "v1_machine", "v2_default", "calibrated_loco", "calibrated_fit")}
        video_asset(cfg, "calibration", data=table, name="rank_before_after.csv",
                    note="v1 で人が選んだ 46 字の候補が、15 件中の機械順位で何位だったか（較正前＝v1、較正後＝1 字抜き）",
                    meta=meta)
        video_asset(cfg, "calibration", src=dbg / "rank_before_after.png", note=title, meta=meta)
        video_asset(cfg, "calibration", data=wt, name="weights.csv",
                    note="較正で決まった指標の重み（標準化した値に掛ける。符号が＋なら高いほど人が選ぶ）")
        video_asset(cfg, "calibration", data=summ, name="summary.json", note="較正の要約（λ の交差検証つき）")
    log.info(f"debug: {rel(dbg)}")


if __name__ == "__main__":
    main()
