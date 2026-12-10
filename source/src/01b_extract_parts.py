"""Phase 0（v2）: 道路グラフから「部品」を取り出す（04b の部品組み合わせ探索・04c の面白枠・記号の入力）。

入力  data/filtered/roads_<地方>.parquet（01 の出力）
道路集合  config.parts_extract.purposes の各集合（search＝04a・04b と同じ、simple＝04c と同じ）ごとに作る。
      01 の次数・鎖は全部の辺で数えてあるので、集合ごとに topology.retopo で数え直してから部品にする
      （駐車場の通路を除いたら交差点でなくなった点、などで 03 の交差点や 04 の判定とずれないように）。
出力  data/parts/nodes_<集合>_<地方>.npz   ノード x, y, deg, osm_id（この集合で数えた次数）
      data/parts/chains_<集合>_<地方>.parquet   鎖（交差点〜交差点／行き止まりの、枝分かれの無い 1 本道）
        kind: stub（行き止まり枝）/ isolated（孤立した 1 本）/ loop（同じ交差点に戻る輪＝ラケット型の頭）/
              cycle（孤立した輪）/ through（交差点と交差点を結ぶ）
        形の値: length_m, chord_m, straightness（弦 ÷ 長さ）, dir_deg（stub は根元→先端、北=90° の数学角）,
               turn_deg（曲がった角度の合計・符号つき。＋＝左回り）, turn_abs_deg, sign_consistency（|turn| ÷ turn_abs）,
               sag（弦からの最大のふくらみ ÷ 弦）, tip_x/tip_y・root_x/root_y（stub のみ）
      data/parts/faces_<集合>_<地方>.parquet    道に囲まれた面（小さな輪の材料）
        航空写真で見える形に合わせ、立体交差も交点として切ってから面を作る（IC のループ橋はこれで初めて輪になる）
        kind: roundabout（ロータリー）/ lollipop（つながる交差点が 1 つ＝ラケット型）/ ring（どこにもつながらない輪）/ block
        値: perimeter_m, area_m2, circularity（4πA/P²）, elongation（外接長方形の短辺 ÷ 長辺）,
            n_attach_nodes（外とつながる交差点の数）, n_attach（外へ出る辺の数）, n_cross（輪郭上の立体交差の数）,
            link_frac（ランプの割合）, bridge_frac, noise_frac
      どちらにも cx, cy（UTM）, lon, lat, highway_main, noise_frac を付ける
      確認用画像：output/debug/01b_extract_parts/<実行日時>/ に種類ごとの見本

使い方
  python src/01b_extract_parts.py --region shikoku
"""
from __future__ import annotations

import argparse
import math

import cv2
import geopandas as gpd
import numpy as np
import pandas as pd
import pyproj
import shapely
from scipy.spatial import cKDTree

import topology
from common import (ROOT, Timer, add_region_arg, debug_run_dir, get_logger, imwrite, load_config, read_roads, rpath,
                    write_json)

log = get_logger("01b_parts")

COLS = ["u", "v", "highway", "junction", "oneway", "bridge", "noise", "length_m", "area_ctx"]
LINKS = {"motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}


def _main_value(keys: np.ndarray, vals: np.ndarray, w: np.ndarray) -> pd.Series:
    """keys ごとに、重み w が最大の vals を返す。"""
    df = pd.DataFrame({"k": keys, "v": vals, "w": w}).dropna(subset=["v"])
    s = df.groupby(["k", "v"], sort=False)["w"].sum().reset_index()
    s = s.sort_values("w", ascending=False).drop_duplicates("k")
    return s.set_index("k")["v"]


# ---------------------------------------------------------------- 鎖
def build_chains(g: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    g = g.sort_values("chain_id", kind="stable").reset_index(drop=True)
    cid_u, ci = np.unique(g["chain_id"].to_numpy(), return_inverse=True)
    n = len(cid_u)
    L = np.bincount(ci, weights=g["length_m"].to_numpy(), minlength=n)
    geom = shapely.line_merge(shapely.multilinestrings(g.geometry.values, indices=ci))
    # line_merge が空の形を返す鎖（中部で 1 本。長さ 0 の辺だけの鎖）は外す。残すと座標の行がずれる
    emp = shapely.is_empty(geom) | shapely.is_missing(geom)
    if emp.any():
        log.info(f"  空の鎖を外す: {int(emp.sum())} 本（辺 {int(emp[ci].sum())}）")
        g = g[~emp[ci]].reset_index(drop=True)
        cid_u, ci = np.unique(g["chain_id"].to_numpy(), return_inverse=True)
        n = len(cid_u)
        L = np.bincount(ci, weights=g["length_m"].to_numpy(), minlength=n)
        geom = shapely.line_merge(shapely.multilinestrings(g.geometry.values, indices=ci))
    # 枝分かれしていない鎖は 1 本になる。まれに複数片になるもの（自己交差など）は最長の片で形を測る
    multi = shapely.get_type_id(geom) == 5
    if multi.any():
        parts = [max(shapely.get_parts(m), key=lambda p: p.length) for m in geom[multi]]
        geom_shape = geom.copy()
        geom_shape[multi] = parts
    else:
        geom_shape = geom
    # 各鎖の始点・終点。中部で 1 本だけ line_merge が空の形を返し、座標の行が 1 つずれたので end_points を使う（空は nan）
    coords, gi = shapely.get_coordinates(geom_shape, return_index=True)
    a, b = topology.end_points(geom_shape)
    empty = np.isnan(a[:, 0]) | np.isnan(b[:, 0])
    a, b = np.nan_to_num(a, nan=1e12), np.nan_to_num(b, nan=1e12)   # 空の鎖はどの先端とも一致させない
    chord = np.where(empty, 0.0, np.linalg.norm(b - a, axis=1))

    # 行き止まりの先端（次数 1 のノード）の座標
    eg = g.geometry.values
    tips = []
    if (g["deg_u"] == 1).any():
        tips.append(shapely.get_coordinates(shapely.get_point(eg[(g["deg_u"] == 1).to_numpy()], 0)))
    if (g["deg_v"] == 1).any():
        tips.append(shapely.get_coordinates(shapely.get_point(eg[(g["deg_v"] == 1).to_numpy()], -1)))
    tip_tree = cKDTree(np.vstack(tips)) if tips else None
    a_tip = tip_tree.query(a, distance_upper_bound=0.05)[0] < 0.05 if tip_tree else np.zeros(n, bool)
    b_tip = tip_tree.query(b, distance_upper_bound=0.05)[0] < 0.05 if tip_tree else np.zeros(n, bool)

    kind = g.groupby(ci)["chain_kind"].first().to_numpy()
    stub = kind == "stub"
    flip = stub & a_tip & ~b_tip          # 根元 → 先端の向きにそろえる
    root = np.where(flip[:, None], b, a)
    tip = np.where(flip[:, None], a, b)
    v = tip - root
    dir_deg = np.degrees(np.arctan2(v[:, 1], v[:, 0]))

    # 曲がり具合（頂点ごとの向きの変化）
    seg = np.diff(coords, axis=0)
    same = gi[1:] == gi[:-1]
    head = np.arctan2(seg[:, 1], seg[:, 0])
    dh = (head[1:] - head[:-1] + np.pi) % (2 * np.pi) - np.pi
    ok = same[1:] & same[:-1]
    gidx = gi[2:][ok]
    turn = np.bincount(gidx, weights=dh[ok], minlength=n)
    turn_abs = np.bincount(gidx, weights=np.abs(dh[ok]), minlength=n)
    turn = np.where(flip, -turn, turn)
    # 弦からの最大のふくらみ
    ch = (b - a)[gi]
    rel = coords - a[gi]
    perp = np.abs(ch[:, 0] * rel[:, 1] - ch[:, 1] * rel[:, 0]) / np.maximum(chord[gi], 1e-9)
    sag = np.zeros(n)
    np.maximum.at(sag, gi, perp)

    mid = shapely.get_coordinates(shapely.line_interpolate_point(geom_shape, 0.5, normalized=True))
    w = g["length_m"].to_numpy()
    hw = g["highway"].to_numpy()
    out = gpd.GeoDataFrame({
        "chain_id": cid_u, "kind": kind, "length_m": L, "chord_m": chord,
        "straightness": np.where(L > 0, chord / np.maximum(L, 1e-9), 0),
        "dir_deg": dir_deg, "turn_deg": np.degrees(turn), "turn_abs_deg": np.degrees(turn_abs),
        "sign_consistency": np.where(turn_abs > 1e-9, np.abs(turn) / np.maximum(turn_abs, 1e-9), 1.0),
        "sag": np.where(chord > 0, sag / np.maximum(chord, 1e-9), np.inf),
        "cx": mid[:, 0], "cy": mid[:, 1],
        "root_x": np.where(stub, root[:, 0], np.nan), "root_y": np.where(stub, root[:, 1], np.nan),
        "tip_x": np.where(stub, tip[:, 0], np.nan), "tip_y": np.where(stub, tip[:, 1], np.nan),
        "n_edges": np.bincount(ci, minlength=n),
        "multipart": multi,
    }, geometry=geom, crs=g.crs)
    out["highway_main"] = _main_value(ci, hw, w).reindex(range(n)).to_numpy()
    out["link_frac"] = np.bincount(ci, weights=w * np.isin(hw, list(LINKS)), minlength=n) / np.maximum(L, 1e-9)
    out["roundabout_frac"] = np.bincount(ci, weights=w * g["junction"].isin(["roundabout", "circular"]).to_numpy(),
                                         minlength=n) / np.maximum(L, 1e-9)
    out["bridge"] = np.bincount(ci, weights=g["bridge"].fillna(False).astype(bool).to_numpy(), minlength=n) > 0
    out["noise_frac"] = np.bincount(ci, weights=w * g["noise"].notna().to_numpy(), minlength=n) / np.maximum(L, 1e-9)
    out["area_ctx"] = _main_value(ci, g["area_ctx"].to_numpy(), w).reindex(range(n)).to_numpy()
    return out


# ---------------------------------------------------------------- 面
def build_faces(g: gpd.GeoDataFrame, pmax: float, tile: float) -> gpd.GeoDataFrame:
    """道路に囲まれた面（周長 pmax 以下）を、タイルごとに集める。

    航空写真で見える形に合わせるため、OSM のノードの共有ではなく**見た目の交差**で線を切ってから面を作る。
    IC のループ橋は、ランプ同士が立体交差するところで初めて輪が閉じるので、ノードの共有だけでは面にならない。
    n_cross は、輪郭の上にある「ノードを共有しない交差（立体交差）」の数。"""
    eg = g.geometry.values
    tree = shapely.STRtree(eg)
    ends = np.vstack([shapely.get_coordinates(shapely.get_point(eg, 0)),
                      shapely.get_coordinates(shapely.get_point(eg, -1))])
    osm_nodes = cKDTree(np.unique(np.round(ends, 2), axis=0))
    x0, y0, x1, y1 = shapely.total_bounds(eg)
    margin = pmax / 2 + 100
    rows = []
    for tx in np.arange(x0, x1, tile):
        for ty in np.arange(y0, y1, tile):
            hit = tree.query(shapely.box(tx - margin, ty - margin, tx + tile + margin, ty + tile + margin))
            if len(hit) < 3:
                continue
            try:
                noded = shapely.get_parts(shapely.node(shapely.multilinestrings(eg[hit])))
            except shapely.errors.GEOSException:
                # 中部の 4 タイル（同じ場所のまわり）で「noding が収束しない」。座標を丸めてやり直し、
                # 1 cm → 10 cm → 1 m でもだめならそのタイルを飛ばす（1 cm では直らなかった。2026-12-09）
                noded = None
                for grid_m in (0.01, 0.1, 1.0):
                    try:
                        noded = shapely.get_parts(shapely.node(shapely.set_precision(
                            shapely.multilinestrings(eg[hit]), grid_m)))
                        log.info(f"  noding をやり直し（{grid_m} m に丸めた）: タイル ({tx:.0f}, {ty:.0f})")
                        break
                    except shapely.errors.GEOSException:
                        continue
                if noded is None:
                    log.warning(f"  noding できないタイルを飛ばす: ({tx:.0f}, {ty:.0f})")
                    continue
            fs = np.asarray(shapely.get_parts(shapely.polygonize(noded)))
            if len(fs) == 0:
                continue
            ext = shapely.get_exterior_ring(fs)
            per = shapely.length(ext)
            c = shapely.get_coordinates(shapely.centroid(fs))
            core = ((per <= pmax) & (c[:, 0] >= tx) & (c[:, 0] < tx + tile) & (c[:, 1] >= ty) & (c[:, 1] < ty + tile)
                    & shapely.is_valid(fs) & (shapely.area(fs) > 1.0))
            if not core.any():
                continue
            fs, ext, per, c = fs[core], ext[core], per[core], c[core]
            # 見た目の交差点（切った線の端が 3 本以上集まる点）
            pe = np.round(np.vstack([shapely.get_coordinates(shapely.get_point(noded, 0)),
                                     shapely.get_coordinates(shapely.get_point(noded, -1))]), 2)
            nodes, cnt = np.unique(pe, axis=0, return_counts=True)
            jn = nodes[cnt >= 3]
            jdeg = cnt[cnt >= 3]
            is_osm = osm_nodes.query(jn, distance_upper_bound=0.05)[0] < 0.05 if len(jn) else np.zeros(0, bool)
            vc, vi = shapely.get_coordinates(ext, return_index=True)
            n_nodes = np.zeros(len(fs), int)
            n_attach = np.zeros(len(fs), int)
            n_cross = np.zeros(len(fs), int)
            if len(jn):
                d, k = cKDTree(jn).query(vc, distance_upper_bound=0.05)
                ok = d < 0.05
                pr = pd.DataFrame({"f": vi[ok], "n": k[ok]}).drop_duplicates()
                f_, n_ = pr["f"].to_numpy(), pr["n"].to_numpy()
                n_nodes = np.bincount(f_, minlength=len(fs))
                n_attach = np.bincount(f_, weights=jdeg[n_] - 2, minlength=len(fs)).astype(int)
                n_cross = np.bincount(f_, weights=~is_osm[n_], minlength=len(fs)).astype(int)
            for k in range(len(fs)):
                rows.append((fs[k], per[k], c[k, 0], c[k, 1], n_nodes[k], n_attach[k], n_cross[k]))
    if not rows:
        return gpd.GeoDataFrame(geometry=[], crs=g.crs)
    P = np.asarray([r[0] for r in rows])
    per = np.array([r[1] for r in rows])
    area = shapely.area(P)
    out = gpd.GeoDataFrame({
        "cx": [r[2] for r in rows], "cy": [r[3] for r in rows], "perimeter_m": per, "area_m2": area,
        "circularity": 4 * math.pi * area / np.maximum(per, 1e-9) ** 2,
        "n_attach_nodes": [r[4] for r in rows], "n_attach": [r[5] for r in rows], "n_cross": [r[6] for r in rows],
        "n_holes": shapely.get_num_interior_rings(P),
    }, geometry=P, crs=g.crs)

    # 外接長方形の細長さ
    rr = shapely.get_coordinates(shapely.get_exterior_ring(shapely.oriented_envelope(P)), return_index=True)
    q, qi = rr
    first = np.r_[0, np.flatnonzero(np.diff(qi)) + 1]
    ok = (first + 2 < len(q))
    s1 = np.linalg.norm(q[np.minimum(first + 1, len(q) - 1)] - q[first], axis=1)
    s2 = np.linalg.norm(q[np.minimum(first + 2, len(q) - 1)] - q[np.minimum(first + 1, len(q) - 1)], axis=1)
    out["elongation"] = np.where(ok, np.minimum(s1, s2) / np.maximum(np.maximum(s1, s2), 1e-9), 0.0)

    # 輪郭の道の性質：輪郭を短い区間に分け、区間の中点に最も近い元の辺の属性を長さで重み付け
    ring = shapely.segmentize(shapely.get_exterior_ring(P), 10)
    rc, ri = shapely.get_coordinates(ring, return_index=True)
    same = ri[1:] == ri[:-1]
    a, b, fi = rc[:-1][same], rc[1:][same], ri[1:][same]
    w = np.linalg.norm(b - a, axis=1)
    pi, ei = tree.query_nearest(shapely.points((a + b) / 2), max_distance=1.0, all_matches=False)
    fi, w = fi[pi], w[pi]
    tot = np.bincount(fi, weights=w, minlength=len(P))
    hw = g["highway"].to_numpy()[ei]

    def frac(mask):
        return np.bincount(fi, weights=w * mask, minlength=len(P)) / np.maximum(tot, 1e-9)

    out["link_frac"] = frac(np.isin(hw, list(LINKS)))
    out["roundabout_frac"] = frac(g["junction"].isin(["roundabout", "circular"]).to_numpy()[ei])
    out["bridge_frac"] = frac(g["bridge"].fillna(False).astype(bool).to_numpy()[ei])
    out["noise_frac"] = frac(g["noise"].notna().to_numpy()[ei])
    out["oneway_frac"] = frac(g["oneway"].isin(["yes", "-1", "true", "1"]).to_numpy()[ei])
    out["highway_main"] = _main_value(fi, hw, w).reindex(range(len(P))).to_numpy()
    kind = np.full(len(P), "block", dtype=object)
    nn = out["n_attach_nodes"].to_numpy()
    kind[nn == 1] = "lollipop"
    kind[nn == 0] = "ring"
    kind[out["roundabout_frac"].to_numpy() >= 0.8] = "roundabout"
    out.insert(0, "kind", kind)
    out["geometry"] = shapely.simplify(P, 0.5)
    return out


# ---------------------------------------------------------------- 確認用画像
def gallery(items: gpd.GeoDataFrame, roads: gpd.GeoDataFrame, path, title: str, cell=220, cols=6):
    from vis import caption, grid
    if len(items) == 0:
        return None
    tree = shapely.STRtree(roads.geometry.values)
    cells = []
    for r in items.itertuples():
        x0, y0, x1, y1 = shapely.bounds(r.geometry)
        span = max(x1 - x0, y1 - y0, 60) * 1.6
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        s = cell / span
        img = np.full((cell, cell, 3), 20, np.uint8)

        def P(c):
            return (np.column_stack(((c[:, 0] - cx + span / 2) * s, (cy + span / 2 - c[:, 1]) * s)) * 16).astype(np.int32)

        hit = tree.query(shapely.box(cx - span / 2, cy - span / 2, cx + span / 2, cy + span / 2))
        for geom in roads.geometry.values[hit]:
            cv2.polylines(img, [P(shapely.get_coordinates(geom))], False, (120, 120, 120), 1, cv2.LINE_AA, 4)
        geom = r.geometry
        rings = [shapely.get_exterior_ring(geom)] if geom.geom_type == "Polygon" else list(shapely.get_parts(geom))
        for ln in rings:
            cv2.polylines(img, [P(shapely.get_coordinates(ln))], False, (60, 80, 240), 2, cv2.LINE_AA, 4)
        label = getattr(r, "label", "")
        cells.append(caption(img, [label], 12))
    sheet = grid(cells, cols)
    from PIL import Image, ImageDraw
    from vis import _font
    im = Image.new("RGB", (sheet.shape[1], sheet.shape[0] + 34), (255, 255, 255))
    im.paste(Image.fromarray(cv2.cvtColor(sheet, cv2.COLOR_BGR2RGB)), (0, 34))
    ImageDraw.Draw(im).text((8, 6), title, font=_font(20), fill=(20, 20, 20))
    imwrite(path, cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR))
    return path


def debug_galleries(chains, faces, roads, dbg, n=18):
    def pick(df, q, key, asc=False, label=None):
        d = df.query(q).sort_values(key, ascending=asc).head(n).copy()
        d["label"] = [label(r) for r in d.itertuples()] if label else ""
        return d

    sets = {
        "faces_lollipop": (pick(faces, "kind == 'lollipop' and perimeter_m >= 80 and perimeter_m <= 700 and noise_frac < 0.5",
                                "circularity", label=lambda r: f"周{r.perimeter_m:.0f}m 円{r.circularity:.2f}"),
                           "ラケット型の行き止まり（輪＋尾 1 本。6・9 の材料）：円形度の高い順"),
        "faces_roundabout": (pick(faces, "kind == 'roundabout'", "circularity",
                                  label=lambda r: f"周{r.perimeter_m:.0f}m 腕{r.n_attach}"),
                             "ロータリー（゜。・0 の材料）：円形度の高い順"),
        "faces_ic_loop": (pick(faces, "link_frac >= 0.5 and perimeter_m >= 300 and circularity >= 0.55", "perimeter_m",
                               label=lambda r: f"周{r.perimeter_m:.0f}m 円{r.circularity:.2f} 立体{r.n_cross}"),
                          "IC・JCT のランプの輪（大きい 0・6・9・＠ の材料）：大きい順"),
        "faces_ring": (pick(faces, "kind == 'ring' and perimeter_m >= 60", "circularity",
                            label=lambda r: f"周{r.perimeter_m:.0f}m 円{r.circularity:.2f}"),
                       "どこにもつながらない輪（・0 の材料）"),
        "chains_loop": (pick(chains, "kind == 'loop' and noise_frac < 0.5", "length_m",
                             label=lambda r: f"{r.length_m:.0f}m"),
                        "同じ交差点に戻る鎖（loop）：長い順"),
        "chains_stub_straight": (pick(chains, "kind == 'stub' and length_m >= 20 and length_m <= 120 and straightness >= 0.98 and noise_frac < 0.5",
                                      "length_m", label=lambda r: f"{r.length_m:.0f}m 向{r.dir_deg:+.0f}°"),
                                 "まっすぐな短い行き止まり枝（シ・ツ・ン の点、！の点の材料）"),
        "chains_isolated": (pick(chains, "kind == 'isolated' and noise_frac < 0.5", "length_m",
                                 label=lambda r: f"{r.length_m:.0f}m 直{r.straightness:.2f}"),
                            "どこにもつながらない 1 本道（・ー の材料）：長い順"),
        "chains_long_straight": (pick(chains, "straightness >= 0.995 and noise_frac < 0.5", "length_m",
                                      label=lambda r: f"{r.length_m / 1000:.2f}km {r.kind}"),
                                 "長い直線の鎖（ー 1 ニ の材料）：長い順"),
        "chains_arc": (pick(chains, "length_m >= 40 and length_m <= 400 and straightness >= 0.6 and straightness <= 0.93 "
                                    "and sign_consistency >= 0.9 and noise_frac < 0.5", "turn_abs_deg",
                            label=lambda r: f"{r.length_m:.0f}m {r.turn_deg:+.0f}°"),
                       "一方向に曲がる弧（（）ソ ン の払い・、の材料）：曲がりの大きい順"),
    }
    out = {}
    for name, (d, title) in sets.items():
        gallery(d, roads, dbg / f"{name}.png", f"{title}（{len(d)} 件）")
        out[name] = len(d)
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--no-debug", action="store_true")
    args = ap.parse_args()

    cfg = load_config(args.config, args.region)
    pc = cfg.get("parts_extract") or {}
    region = cfg["project"]["region"]
    out_dir = rpath(pc.get("out_dir", "data/parts"))
    out_dir.mkdir(parents=True, exist_ok=True)

    purposes = pc.get("purposes", ["search", "simple"])
    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)
    all_stats = {"region": region}
    dbg = None if args.no_debug else debug_run_dir(cfg, "01b_extract_parts")
    for purpose in purposes:
        with Timer(log, f"[{purpose}] load roads + retopo"):
            g = topology.retopo(read_roads(cfg, columns=COLS, purpose=purpose))
        log.info(f"[{region}/{purpose}] {len(g):,} edges")
        with Timer(log, f"[{purpose}] chains"):
            ch = build_chains(g)
        with Timer(log, f"[{purpose}] faces"):
            fc = build_faces(g, pc.get("face_max_perimeter_m", 2500), pc.get("face_tile_m", 3000))
        for d in (ch, fc):
            if len(d):
                d["lon"], d["lat"] = inv.transform(d["cx"].to_numpy(), d["cy"].to_numpy())
            d["region"] = region
            d["purpose"] = purpose
        nx, ny, nd, nid = topology.nodes(g)
        np.savez_compressed(out_dir / f"nodes_{purpose}_{region}.npz", x=nx, y=ny, deg=nd, osm_id=nid)
        ch.to_parquet(out_dir / f"chains_{purpose}_{region}.parquet", index=False)
        fc.to_parquet(out_dir / f"faces_{purpose}_{region}.parquet", index=False)

        stats = {
            "purpose": purpose, "edges": len(g), "junctions_deg3": int((nd >= 3).sum()),
            "chains": {k: {"n": int(v["n"]), "km": round(float(v["km"]) / 1000, 1)}
                       for k, v in ch.groupby("kind")["length_m"].agg(n="size", km="sum").iterrows()},
            "faces": {k: int(v) for k, v in fc["kind"].value_counts().items()},
            "faces_ic_loop": int(((fc["link_frac"] >= 0.5) & (fc["perimeter_m"] >= 300)
                                  & (fc["circularity"] >= 0.55)).sum()),
            "faces_with_crossing": int((fc["n_cross"] > 0).sum()),
            "chains_multipart": int(ch["multipart"].sum()),
        }
        all_stats[purpose] = stats
        log.info(f"[{purpose}] chains: " + ", ".join(f"{k}={v['n']:,}" for k, v in stats["chains"].items())
                 + "  faces: " + ", ".join(f"{k}={v:,}" for k, v in stats["faces"].items())
                 + f"  junctions={stats['junctions_deg3']:,}")
        if dbg is not None:
            with Timer(log, f"[{purpose}] debug galleries"):
                sub = dbg / purpose
                sub.mkdir(parents=True, exist_ok=True)
                stats["galleries"] = debug_galleries(ch, fc, g, sub)
    write_json(out_dir / f"parts_{region}.stats.json", all_stats)
    if dbg is not None:
        write_json(dbg / "stats.json", all_stats)
        log.info(f"debug: {dbg.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
