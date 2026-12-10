"""P6: 精密評価の指標（05 と 05b で共通）。

05 の姿勢探索（64px のテンプレート相関）で決めた姿勢ごとに、P5 の部品の照合（partmatch）と
文脈・道路の属性から、次の指標を測る。どれも「1 候補 = 1 行」の列になる。

  部品        coverage, part_cov_min（交点で切った画ごとの被覆率の最小）, comp_cov_min（離れた部品＝点・はらい
              ごとの最小。05 の門はこちら）, precision, shape（F_β）,
              gap_open（＝gap_clear。部品のすき間が道でつながっていない割合）, end_open, short_end_open, dot_end
  双方向 Chamfer  chamfer_g2r（字の線 → 最寄りの道）, chamfer_r2g（字の外接枠の中の道 → 字の線）。枠＝1、0.1 で頭打ち
  向き        dir_err（沿っている点の、道と字の線の向きの差の平均 度）, tick_dir_err（短い画＝シツソン の点・はらい だけ）
  文脈        grid（grid_order）, ring_lines（ring_ratio：枠のまわりを通る道の本数）, ctx_penalty（04a と同じ式）
  交差        crossings_excess：字の線の上にある交差点（3 本以上）の数 − 字の本来の交差点の数（0 未満は 0）。
              IC・ループ橋に配慮して、*_link・motorway に接する交差点は 0.5 個と数える。frame_nodes は枠内の全交差点
  紛らわしさ  rival, rival_shape, rival_margin（= shape − いちばん合う紛らわしい字の shape）
  一意さ      uniqueness = 1 / (1 + 同じ字の候補が 0.75F〜10F の輪の中にある数)。格子の街では同じ形が繰り返し出る
  道路の種類  road_major（字の線に沿う道のうち 国道・県道級 の割合）, road_link（*_link・motorway）,
              road_roundabout, road_bridge, road_types（多い順の内訳。エピソード用）
  輪          hole_closed：字の穴ごとに、それを囲む道路の面（01b）があり面積が合う割合（S 字カーブの ８ を落とす）
  加点        ring_bonus：輪のある字で、字の線の半分以上が環状交差点（junction=roundabout）か、3 割以上が橋（ループ橋）
"""
from __future__ import annotations

import json
import math
import warnings

import numpy as np
import shapely
import pandas as pd
from scipy.spatial import cKDTree

import context as ctx
import partmatch as pm
from common import read_roads, rpath

MAJOR = {"motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link", "primary_link",
         "secondary_link"}

# 05b の較正で使う特徴（向きはそろえない。ロジスティック回帰が符号を決める）
FEATURES = ["shape", "coverage", "part_cov_min", "comp_cov_min", "hole_closed", "precision", "gap_open", "end_open", "chamfer_g2r", "chamfer_r2g",
            "template_score", "dir_err", "grid", "ring_lines", "ctx_penalty", "crossings_excess", "rival_margin",
            "uniqueness", "road_major", "ring_bonus",
            # v1 と同じ 64px の一致度（refine_pose）。v1 の人はこの順に並んだ候補を見て選んだので、較正に入れると
            # 1 字抜きの平均順位が 4.20 → 4.00、1 位が 12 → 15 字に上がった（2026-12-09）
            "final64", "f1", "cov64", "prec64"]


def meta_chars(cfg) -> dict:
    return json.loads((rpath(cfg["templates"]["out_dir"]) / "templates_meta.json").read_text(encoding="utf-8"))["chars"]


# ---------------------------------------------------------------- 地方の道路（本体プロセスで 1 回）
class RoadContext:
    def __init__(self, cfg, purpose="search"):
        sc = cfg["search_parts"]
        region = cfg["project"]["region"]
        self.purpose = purpose
        g = read_roads(cfg, columns=["u", "v", "highway", "junction", "bridge"], purpose=purpose)
        self.RI = pm.RoadIndex(g, sc["spacings_m"], sc["spacing_frac"], sc["dir_tol_deg"])
        self.field = ctx.SegmentField(g)
        hw = g["highway"].fillna("").astype(str).to_numpy() if "highway" in g else np.full(len(g), "")
        self.highway = hw
        self.major = np.isin(hw, list(MAJOR))
        self.link = np.char.endswith(hw.astype(str), "_link") | (hw == "motorway")
        self.roundabout = g["junction"].isin(["roundabout", "circular"]).to_numpy() if "junction" in g \
            else np.zeros(len(g), bool)
        # bridge は 01 で bool 列（文字列にすると "False" も「橋」になってしまう。2026-12-09 に直した）
        if "bridge" not in g:
            self.bridge = np.zeros(len(g), bool)
        elif g["bridge"].dtype == bool:
            self.bridge = g["bridge"].to_numpy()
        else:
            br = g["bridge"].fillna("").astype(str).str.lower().to_numpy()
            self.bridge = ~np.isin(br, ["", "no", "false", "0", "none", "nan"])
        d = rpath((cfg.get("parts_extract") or {}).get("out_dir", "data/parts"))
        nz = np.load(d / f"nodes_{purpose}_{region}.npz")
        k3 = nz["deg"] >= 3
        self.jxy = (nz["x"][k3], nz["y"][k3])
        self.jtree = cKDTree(np.column_stack(self.jxy)) if k3.any() else None
        # 交差点の重み：*_link・motorway に接していれば 0.5
        link_ids = np.unique(np.r_[g["u"].to_numpy()[self.link], g["v"].to_numpy()[self.link]]) \
            if "u" in g else np.array([])
        self.jw = np.where(np.isin(nz["osm_id"][k3], link_ids), 0.5, 1.0)
        self.ftree = cKDTree(np.column_stack((self.field.x, self.field.y)))
        self.n_roads = len(g)
        # 道路に囲まれた面（01b。周 face_max_perimeter_m 以下だけ保存されている）
        import geopandas as gpd
        fc = gpd.read_parquet(d / f"faces_{purpose}_{region}.parquet", columns=["area_m2", "geometry"])
        self.faces = fc.geometry.values
        self.face_area = fc["area_m2"].to_numpy()
        self.face_tree = shapely.STRtree(self.faces)
        self.face_pmax = float((cfg.get("parts_extract") or {}).get("face_max_perimeter_m", 2500))
        self.geoms = g.geometry.values
        self.gtree = shapely.STRtree(self.geoms)


# ---------------------------------------------------------------- 字の点ごとの最寄りの道（向きつき）
def matched_detail(RC: RoadContext, G: pm.Glyph, H: pd.DataFrame, tol_rel):
    """字の段 2 の点ごとに、tol 以内で向きの合う道があるか・その道の番号・向きの差（度）・最寄りの道までの距離。
    返り値 hit (H,M) bool, line (H,M) int（無ければ −1）, aerr (H,M) 度（無ければ nan）, dist (H,M) 枠＝1（0.1 頭打ち）。"""
    RI = RC.RI
    P, Pdir = G.full, G.extra["full_dir"]
    Ptol = pm.short_tol(G.extra["full_arc"], tol_rel)
    cx, cy, F, a = (H[c].to_numpy() for c in ("cx", "cy", "frame_m", "angle"))
    n, M = len(H), len(P)
    hit = np.zeros((n, M), bool)
    line = np.full((n, M), -1, np.int32)
    aerr = np.full((n, M), np.nan, np.float32)
    dist = np.full((n, M), 0.1, np.float32)
    lv = RI.level_of(F)
    k = RI.k
    for L in np.unique(lv):
        hi = np.flatnonzero(lv == L)
        xy, tree, th = RI.levels[L]
        li = RI.line[L]
        for s0 in range(0, len(hi), 4000):
            h = hi[s0:s0 + 4000]
            W = world_points(P, cx[h], cy[h], F[h], a[h])
            tol = (tol_rel * F[h])[:, None] * Ptol[None, :]
            d, j = tree.query(W.reshape(-1, 2), k=k, distance_upper_bound=float((0.1 * F[h]).max()), workers=-1)
            d = d.reshape(len(h), M, k)
            j = np.minimum(j.reshape(len(h), M, k), len(th) - 1)
            dist[h] = np.minimum(d[:, :, 0] / F[h][:, None], 0.1)
            gdir = Pdir[None, :, None] + a[h][:, None, None]
            c = np.abs(np.cos(th[j] - gdir))
            c = np.where(np.isnan(gdir), 1.0, c)
            near = d <= tol[:, :, None]
            ok = near & (c >= RI.cos_tol)
            # 合う点のうち向きのいちばん近いもの
            score = np.where(ok, c, -1.0)
            b = score.argmax(2)
            any_ok = ok.any(2)
            hit[h] = any_ok
            jj = np.take_along_axis(j, b[:, :, None], 2)[:, :, 0]
            cb = np.take_along_axis(c, b[:, :, None], 2)[:, :, 0]
            line[h] = np.where(any_ok, li[jj], -1)
            aerr[h] = np.where(any_ok & ~np.isnan(gdir[:, :, 0]), np.degrees(np.arccos(np.clip(cb, 0, 1))), np.nan)
    return hit, line, aerr, dist


def world_points(P, cx, cy, F, a):
    return pm.world_points(P, cx, cy, F, a)


# ---------------------------------------------------------------- 輪が閉じているか
def holes_closed(RC: RoadContext, G: pm.Glyph, H: pd.DataFrame, lo=0.4, hi=2.5):
    """字の穴（０ の中、８ の上下の輪）ごとに、その中心を囲む「道路に囲まれた面」があり、面積が 穴 × F² の
    lo〜hi 倍か。閉じている穴の割合を返す（穴の無い字は 1）。04a の候補には、輪の一部しかない山道の S 字
    カーブが ８ として入るので、線の被覆率とは別に見る。面は周 face_max_perimeter_m までしか無いので、
    それより大きい穴（unknown に数える）は、その場で枠のまわりの道路を polygonize して調べる。"""
    n = len(H)
    if not G.holes or n == 0:
        return np.ones(n), np.zeros(n, int)
    cx, cy, F, a = (H[c].to_numpy() for c in ("cx", "cy", "frame_m", "angle"))
    closed = np.zeros(n)
    unknown = np.zeros(n, int)
    for h in G.holes:
        P = pm.world_points(np.asarray([h.centroid]), cx, cy, F, a)[:, 0, :]
        ip, jf = RC.face_tree.query(shapely.points(P), predicate="within")
        ratio = RC.face_area[jf] / (h.area * F[ip] ** 2)
        ok = np.zeros(n, bool)
        ok[ip[(ratio >= lo) & (ratio <= hi)]] = True
        per = math.sqrt(4 * math.pi * h.area / max(h.circ, 0.05)) * F   # 穴の周の見込み（m）
        unk = per > 0.9 * RC.face_pmax
        # 01b の面が無い大きさの穴は、その場で枠のまわりの道路から面を作って調べる
        for i in np.flatnonzero(unk & ~ok):
            r = 0.75 * F[i]
            idx = RC.gtree.query(shapely.box(cx[i] - r, cy[i] - r, cx[i] + r, cy[i] + r))
            if len(idx) < 2:
                continue
            fs = shapely.get_parts(shapely.polygonize(shapely.get_parts(shapely.node(shapely.multilinestrings(
                RC.geoms[idx])))))
            pt = shapely.points(P[i])
            inside = [f for f in fs if f.contains(pt)]
            if inside:
                ratio = min(inside, key=lambda f: f.area).area / (h.area * F[i] ** 2)
                ok[i] = lo <= ratio <= hi
        unknown += unk
        closed += ok
    return closed / len(G.holes), unknown


# ---------------------------------------------------------------- 交差点
def crossings(RC: RoadContext, G: pm.Glyph, H: pd.DataFrame, tol_rel, n_expected):
    cx, cy, F, a = (H[c].to_numpy() for c in ("cx", "cy", "frame_m", "angle"))
    on = np.zeros(len(H))
    allf = np.zeros(len(H))
    if RC.jtree is None:
        return on, allf
    res = RC.jtree.query_ball_point(np.column_stack((cx, cy)), F * 0.7072, workers=-1)
    jx, jy = RC.jxy
    for i, idx in enumerate(res):
        if not idx:
            continue
        idx = np.asarray(idx, int)
        fp = pm.frame_points(np.column_stack((jx[idx], jy[idx])), cx[i], cy[i], F[i], a[i])
        inside = (fp[:, 0] >= 0) & (fp[:, 0] <= 1) & (fp[:, 1] >= 0) & (fp[:, 1] <= 1)
        if not inside.any():
            continue
        fp, w = fp[inside], RC.jw[idx][inside]
        q = np.clip((fp * G.res).astype(int), 0, G.res - 1)
        near = G.dt[q[:, 1], q[:, 0]] <= 2 * tol_rel
        on[i] = float(w[near].sum())
        allf[i] = float(w.sum())
    return np.maximum(0.0, on - n_expected), allf


# ---------------------------------------------------------------- 一意さ
def uniqueness(H: pd.DataFrame, pool: pd.DataFrame, r_in=0.75, r_out=10.0):
    """同じ字の候補（pool: char, cx, cy）が、0.75F〜10F の輪の中にいくつあるか → 1/(1+n)。
    粗探索の候補は字・地方ごとに上位数百件なので、3F ではほぼ 0 件（v1 の候補で 5%）。10F で 28% が 1 件以上。"""
    out = np.ones(len(H))
    for ch, idx in H.groupby("char").indices.items():
        p = pool[pool["char"] == ch]
        if len(p) == 0:
            continue
        t = cKDTree(p[["cx", "cy"]].to_numpy())
        h = H.iloc[idx]
        xy = h[["cx", "cy"]].to_numpy()
        F = h["frame_m"].to_numpy()
        n_out = t.query_ball_point(xy, r_out * F, return_length=True)
        n_in = t.query_ball_point(xy, r_in * F, return_length=True)
        out[idx] = 1.0 / (1.0 + np.maximum(n_out - n_in, 0))
    return out


# ---------------------------------------------------------------- まとめて測る
def measure(cfg, RC: RoadContext, df: pd.DataFrame, pool: pd.DataFrame, rival_sets_by_char: dict,
            log=None) -> pd.DataFrame:
    """df: 05 の姿勢探索の結果（char, font, cx, cy, frame_m, angle_deg）。字・書体ごとにまとめて測る。"""
    sc = cfg["search_parts"]
    tol = float(sc["tol_rel"])
    meta = meta_chars(cfg)
    df = df.reset_index(drop=True).copy()
    df["angle"] = np.radians(df["angle_deg"].to_numpy())
    cols = {}
    for (ch, font), idx in df.groupby(["char", "font"]).indices.items():
        H = df.loc[idx, ["cx", "cy", "frame_m", "angle"]].reset_index(drop=True)
        G = pm.load_glyphs(cfg, ch, font)[ch]
        S = pm.stage2(RC.RI, G, H, tol, sc["beta"], sc["bbox_margin"])
        _, _, r2g = pm.precision(RC.RI, G, H, tol, sc["bbox_margin"], return_dt=True)
        hit, line, aerr, dist = matched_detail(RC, G, H, tol)
        # 離れた部品（点・はらい など、字の骨格のつながった成分）ごとの被覆率。part_cov_min は交点で切った画ごと
        fcomp = G.comp[cKDTree(G.pts).query(G.full)[1]]
        cc, _ = pm.part_cov(hit, fcomp)
        short = G.extra["full_arc"] < 0.3
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            dir_err = np.nanmean(np.where(hit, aerr, np.nan), 1)
            tick = np.nanmean(np.where(hit[:, short], aerr[:, short], np.nan), 1) if short.any() \
                else np.full(len(H), np.nan)
        # 字の線に沿う道の種類（沿っている点の数で重み付け）
        lm = np.where(line >= 0, line, 0)
        nh = np.maximum(hit.sum(1), 1)
        share = lambda flag: (flag[lm] & hit).sum(1) / nh
        r_major, r_link = share(RC.major), share(RC.link)
        r_rb, r_br = share(RC.roundabout), share(RC.bridge)
        types = []
        for i in range(len(H)):
            ls = line[i][hit[i]]
            if len(ls) == 0:
                types.append("")
                continue
            v, c = np.unique(RC.highway[ls], return_counts=True)
            o = np.argsort(-c)[:3]
            types.append(" / ".join(f"{v[k] or '?'} {c[k] / len(ls):.0%}" for k in o))
        fm = meta[ch].get("features", {}).get(font, {})
        has_ring = meta[ch]["type"] == "C" or fm.get("n_holes", 0) > 0
        ring_bonus = (has_ring & ((r_rb >= 0.5) | (r_br >= 0.3))).astype(float)
        cx_, allf = crossings(RC, G, H, tol, float(fm.get("n_junctions", 0)))
        hc, hunk = holes_closed(RC, G, H)
        # 紛らわしい字
        rivals = pm.load_rivals(cfg, ch, sc["rival_top"], sets=rival_sets_by_char.get(ch, ("v2",)))
        pm.prepare_rivals(cfg, rivals, font)
        rv_shape, rv_who = pm.rival_check(RC.RI, G, rivals[ch], H, sc, font=font)
        cm = ctx.context_at(RC.field, RC.jxy, H["cx"], H["cy"], H["frame_m"], cfg["context"], tree=RC.ftree,
                            jtree=RC.jtree)
        part = pd.DataFrame({
            "shape": S["shape"], "coverage": S["coverage"], "part_cov_min": S["part_cov_min"],
            "comp_cov_min": cc.min(1), "hole_closed": hc, "hole_unknown": hunk, "n_holes": len(G.holes),
            "precision": S["precision"], "gap_open": S["gap_open"], "end_open": S["end_open"],
            "short_end_open": S["short_end_open"], "dot_end": S["dot_end"], "n_road_pts": S["n_road_pts"],
            "chamfer_g2r": dist.mean(1), "chamfer_r2g": r2g, "dir_err": np.nan_to_num(dir_err, nan=30.0),
            "tick_dir_err": tick, "grid": cm["grid"], "ring_lines": cm["ring_lines"], "dens_in": cm["dens_in"],
            "junc_km2": cm["junc_km2"], "ctx_penalty": cm["penalty"], "crossings_excess": cx_,
            "frame_nodes": allf, "rival": rv_who, "rival_shape": rv_shape, "rival_margin": S["shape"] - rv_shape,
            "road_major": r_major, "road_link": r_link, "road_roundabout": r_rb, "road_bridge": r_br,
            "road_types": types, "ring_bonus": ring_bonus,
        })
        part.index = idx
        cols[(ch, font)] = part
        if log:
            log.info(f"  {ch} {font[:3]} n={len(H):,}  shape 中央値 {np.median(S['shape']):.2f}")
    m = pd.concat(cols.values()).sort_index()
    out = pd.concat([df.drop(columns=[c for c in m.columns if c in df.columns]), m], axis=1)
    out["uniqueness"] = uniqueness(out, pool)
    out["crossings_excess"] = np.log1p(out["crossings_excess"])   # 個数は対数で（0, 1, 2… の差を詰める）
    return out


# ---------------------------------------------------------------- スコア
def default_score(df: pd.DataFrame) -> np.ndarray:
    """較正前の機械スコア（04b と同じ形）：shape − 住宅街の減点 − 紛らわしい字に負けている分。"""
    return (df["shape"] - df["ctx_penalty"] - np.maximum(0.0, -df["rival_margin"])).to_numpy()


def load_weights(cfg):
    p = rpath((cfg.get("calibration") or {}).get("weights", "data/calibration/weights.json"))
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def calibrated_score(df: pd.DataFrame, W: dict) -> np.ndarray:
    X = df[W["features"]].to_numpy(float)
    X = np.nan_to_num((X - np.asarray(W["mean"])) / np.asarray(W["std"]))
    return X @ np.asarray(W["w"])
