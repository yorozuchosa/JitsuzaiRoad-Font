"""Phase 0（v2）: OSM .pbf から道路を抽出し、交差点グラフ・ノイズの印・上下線をまとめた形つきの GeoParquet にする。

処理:
  1. pyosmium で highway=* の way を読む。v1 と同じタグ除外（駐車場の通路・私道・トンネルなど）だけはここで捨てる
  2. 面（駐車場・商業地・工業地・学校・ゴルフ場・公園）をもう 1 回の読み込みで集める
  3. UTM へ投影し、OSM のノード共有で way を「辺」に分割（交差点グラフ。立体交差はノードを共有しない限りつながない）
  4. 次数・連結成分・「鎖」（次数 2 のノードでつながる辺の並び）を求め、鎖の種類を付ける
       stub（行き止まり枝）/ isolated（孤立した 1 本）/ loop（同じ交差点に戻る輪＝ラケット型の頭）/ cycle（孤立した輪）/ through
  5. 道は消さずに noise 列へ印を付ける（どれを除外するかは config.road_use）
       parking_area・retail_service（面の中の service 道）、service_mesh（service 道だけの輪の多い網）、small_component
  6. 1 m で単純化し、上下線（oneway の並走 2 本線）を中心線へ寄せた形 geom_merged_wkb を作る
  7. GeoParquet（1 行 = 1 辺）＋ 統計 JSON ＋ 確認用 PNG

出力列: osm_id, highway, service, junction, oneway, ref, name, bridge, layer, u, v（ノード ID）, deg_u, deg_v,
        comp_id, comp_len_m, chain_id, chain_kind, chain_len_m, area_ctx, noise, length_m, geometry, geom_merged_wkb

使い方:
  python src/01_filter_osm.py --region shikoku
  python src/01_filter_osm.py --include-parking --out data/filtered/roads_with_parking.parquet   # 失敗例A 用
"""
from __future__ import annotations

import argparse
from array import array
from collections import Counter

import cv2
import geopandas as gpd
import numpy as np
import osmium
import pandas as pd
import pyproj
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from topology import chains
from common import (ROOT, Timer, add_region_arg, archive_failure, debug_run_dir, get_logger, imwrite, load_config,
                    native_path, rpath, write_json)

log = get_logger("01_filter")

MAJOR = {"motorway", "trunk", "primary", "secondary", "tertiary",
         "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}

# 確認用ズーム画像の中心（lon, lat, 窓の一辺 m）。地方の範囲内にあるものだけ描かれる
DEBUG_VIEWS = {
    "sapporo_center": (141.3508, 43.0618, 3000),
    "rural_tokachi": (143.1960, 42.9240, 12000),
    "sendai": (140.8819, 38.2601, 3000),
    "tokyo_center": (139.7671, 35.6812, 3000),
    "nagoya": (136.9066, 35.1709, 3000),
    "kyoto_center": (135.7588, 35.0116, 3000),
    "hiroshima": (132.4596, 34.3963, 3000),
    "matsuyama": (132.7657, 33.8392, 3000),
    "matsuyama_ic": (132.8006, 33.8106, 2500),       # 松山 IC（高速の上下線・ランプ）
    "takamatsu": (134.0465, 34.3428, 3000),
    "fukuoka": (130.4207, 33.5903, 3000),
    "naha": (127.6811, 26.2124, 3000),
}
TAG_COLS = ("highway", "service", "junction", "oneway", "ref", "name")


# ---------------------------------------------------------------- 1. way の読み込み
class TagRules:
    def __init__(self, f: dict, include_parking: bool | None):
        self.include = set(f["highway_include"])
        if f.get("include_optional"):
            self.include |= set(f.get("highway_optional", []))
        excl_parking = f.get("exclude_parking", True) if include_parking is None else not include_parking
        self.service_exclude = set(f.get("service_exclude", [])) if excl_parking else set()
        self.exclude = {k: set(v) for k, v in (f.get("exclude_tags") or {}).items()}

    def reject_reason(self, tags) -> str | None:
        hw = tags.get("highway")
        if hw not in self.include:
            return f"highway={hw}" if hw in self.exclude.get("highway", ()) else "highway_not_included"
        for k, vals in self.exclude.items():
            v = tags.get(k)
            if v is not None and v in vals:
                return f"{k}={v}"
        if hw == "service" and tags.get("service") in self.service_exclude:
            return f"service={tags.get('service')}"
        return None


def read_ways(pbf, rules: TagRules):
    lons, lats, refs = array("d"), array("d"), array("q")
    counts = array("i")
    cols = {k: [] for k in ("osm_id", "bridge", "layer", *TAG_COLS)}
    reasons = Counter()
    n_seen = 0
    fp = (osmium.FileProcessor(native_path(pbf))
          .with_locations()
          .with_filter(osmium.filter.KeyFilter("highway")))
    for o in fp:
        if not o.is_way():
            continue
        n_seen += 1
        t = o.tags
        r = rules.reject_reason(t)
        if r:
            reasons[r] += 1
            continue
        k = 0
        for n in o.nodes:
            loc = n.location
            if not loc.valid():
                continue
            lons.append(loc.lon)
            lats.append(loc.lat)
            refs.append(n.ref)
            k += 1
        if k < 2:
            for arr in (lons, lats, refs):
                del arr[len(arr) - k:]
            reasons["invalid_geometry"] += 1
            continue
        counts.append(k)
        cols["osm_id"].append(o.id)
        cols["bridge"].append(t.get("bridge") not in (None, "no"))
        cols["layer"].append(_int(t.get("layer")))
        for c in TAG_COLS:
            cols[c].append(t.get(c))
    return (np.frombuffer(lons, dtype=np.float64), np.frombuffer(lats, dtype=np.float64),
            np.frombuffer(refs, dtype=np.int64), np.frombuffer(counts, dtype=np.int32),
            cols, reasons, n_seen)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 2. 面（駐車場・商業地など）
def read_areas(pbf, areas_cfg: dict, crs: str) -> gpd.GeoDataFrame:
    """config.osm_filter.areas の面を集める（閉じた way とマルチポリゴンのリレーション）。"""
    pairs = [(k, v) for spec in areas_cfg.values() for k, vs in spec.items() for v in vs]
    lookup = {(k, v): cat for cat, spec in areas_cfg.items() for k, vs in spec.items() for v in vs}
    wkb = osmium.geom.WKBFactory()
    geoms, cats = [], []
    fp = (osmium.FileProcessor(native_path(pbf))
          .with_areas(osmium.filter.TagFilter(*pairs))
          .with_filter(osmium.filter.TagFilter(*pairs)))
    for o in fp:
        if not o.is_area():
            continue
        cat = next((lookup[(k, o.tags.get(k))] for k, _ in pairs if (k, o.tags.get(k)) in lookup), None)
        if cat is None:
            continue
        try:
            geoms.append(wkb.create_multipolygon(o))
            cats.append(cat)
        except RuntimeError:
            continue
    if not geoms:
        return gpd.GeoDataFrame({"cat": []}, geometry=[], crs=crs)
    g = gpd.GeoDataFrame({"cat": cats}, geometry=shapely.from_wkb(geoms), crs="EPSG:4326").to_crs(crs)
    g["geometry"] = shapely.make_valid(g.geometry.values)
    return g


def area_context(lines: np.ndarray, areas: gpd.GeoDataFrame, order: list[str]) -> np.ndarray:
    """各辺の中点が入っている面の種類（複数なら order の先のもの）。無ければ None。"""
    out = np.full(len(lines), None, dtype=object)
    if len(areas) == 0:
        return out
    mid = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    tree = shapely.STRtree(areas.geometry.values)
    li, ai = tree.query(mid, predicate="within")
    rank = {c: i for i, c in enumerate(order)}
    cat = areas["cat"].to_numpy()[ai]
    r = np.array([rank[c] for c in cat]) if len(cat) else np.array([], int)
    best = {}
    for l, c, rr in zip(li, cat, r):
        if l not in best or rr < best[l][0]:
            best[l] = (rr, c)
    for l, (_, c) in best.items():
        out[l] = c
    return out


# ---------------------------------------------------------------- 3〜4. 交差点グラフ
def split_into_edges(refs: np.ndarray, counts: np.ndarray):
    """way を、ほかの way と共有するノード（と way の両端）で辺に分ける。

    返り値: 辺ごとの (way 番号, 始点の点番号, 終点の点番号)。点番号は way の点を全部並べた配列での位置。"""
    n = len(refs)
    way_of_point = np.repeat(np.arange(len(counts)), counts)
    starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
    ends = starts + counts - 1
    _, inv, cnt = np.unique(refs, return_inverse=True, return_counts=True)
    split = cnt[inv] >= 2                     # 2 回以上出てくるノード（交差点・自分自身との交点）
    split[starts] = True
    split[ends] = True
    pos = np.flatnonzero(split)
    s, e = pos[:-1], pos[1:]
    same = way_of_point[s] == way_of_point[e]
    s, e = s[same], e[same]
    return way_of_point[s], s, e, inv, way_of_point, n


def edge_geometries(xy: np.ndarray, s: np.ndarray, e: np.ndarray) -> np.ndarray:
    n_e = e - s + 1
    first = np.concatenate(([0], np.cumsum(n_e)[:-1]))
    idx = np.repeat(s, n_e) + (np.arange(int(n_e.sum())) - np.repeat(first, n_e))
    return shapely.linestrings(xy[idx], indices=np.repeat(np.arange(len(s)), n_e))


# ---------------------------------------------------------------- 5. ノイズの印
def service_mesh(highway, ui, vi, keep_always):
    """service 道だけの部分グラフの連結成分。(辺の番号, 辺ごとの成分番号, 成分ごとの輪の数) を返す。"""
    idx = np.flatnonzero((highway == "service") & ~keep_always)
    if len(idx) == 0:
        return idx, idx, np.zeros(0, int)
    nodes, inv = np.unique(np.concatenate((ui[idx], vi[idx])), return_inverse=True)
    a, b = inv[:len(idx)], inv[len(idx):]
    N = len(nodes)
    nc, comp = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(N, N)), directed=False)
    ec = comp[a]
    cycles = np.bincount(ec, minlength=nc) - np.bincount(comp, minlength=nc) + 1
    return idx, ec, cycles


def mark_noise(df: pd.DataFrame, f: dict, include_parking: bool) -> np.ndarray:
    noise = np.full(len(df), None, dtype=object)
    ka = f.get("keep_always") or {}
    keep = np.zeros(len(df), bool)
    for k, vals in ka.items():
        keep |= df[k].isin(vals).to_numpy()

    # 面の中の service 道
    if not include_parking:
        for name, rule in (f.get("noise_rules") or {}).items():
            m = df["area_ctx"].to_numpy() == rule["area"]
            if "highway" in rule:
                m &= df["highway"].isin(rule["highway"]).to_numpy()
            if "service" in rule and rule["service"] is None:
                m &= df["service"].isna().to_numpy()
            m &= ~keep
            noise[m & (noise == None)] = name   # noqa: E711

    # service 道だけの輪の多い網
    mc = f.get("service_mesh") or {}
    if mc and not include_parking:
        hw = df["highway"].to_numpy()
        idx, ec, cycles = service_mesh(hw, df["u_i"].to_numpy(), df["v_i"].to_numpy(), keep)
        L = np.bincount(ec, weights=df["length_m"].to_numpy()[idx], minlength=len(cycles))
        n = np.bincount(ec, minlength=len(cycles))
        bad = ((cycles >= mc["min_cycles"]) & (L <= mc["max_length_m"]) & (n >= mc.get("min_edges", 0))
               & (L / np.maximum(n, 1) <= mc.get("max_mean_edge_m", np.inf)))
        sel = idx[bad[ec]]
        noise[sel[noise[sel] == None]] = "service_mesh"   # noqa: E711

    # 小さな孤立成分
    m = (df["comp_len_m"].to_numpy() < f.get("small_component_m", 0)) & ~keep
    noise[m & (noise == None)] = "small_component"   # noqa: E711
    return noise


# ---------------------------------------------------------------- 6. 上下線を中心線へ
def merge_dual(df: gpd.GeoDataFrame, dc: dict) -> np.ndarray:
    """oneway の並走 2 本線を、互いの中間（＝中心線）へ寄せた形（WKB）。対象外の辺は None。

    各頂点から、向きがほぼ逆の別の oneway 線の最も近い点を探し、間隔が min〜max_gap なら中点へ動かす。
    2 本とも同じ中心線へ寄るので、片方を消さなくても描けば 1 本になる。"""
    out = np.full(len(df), None, dtype=object)
    m = df["highway"].isin(dc["highway"]).to_numpy().copy()
    if dc.get("oneway_only", True):
        m &= df["oneway"].isin(["yes", "true", "1", "-1"]).to_numpy()
    idx = np.flatnonzero(m)
    if len(idx) < 2:
        return out
    geoms = shapely.segmentize(df.geometry.values[idx], dc["segmentize_m"])
    tree = shapely.STRtree(geoms)
    coords, gi = shapely.get_coordinates(geoms, return_index=True)
    # 各頂点の向き（前後の頂点から）
    nxt = np.roll(coords, -1, 0)
    prv = np.roll(coords, 1, 0)
    last = np.r_[gi[1:] != gi[:-1], True]
    first = np.r_[True, gi[1:] != gi[:-1]]
    d = np.where(last[:, None], coords - prv, nxt - coords)
    d[first & last] = 0
    d /= np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9)

    pts = shapely.points(coords)
    pi, tj = tree.query(pts, predicate="dwithin", distance=dc["max_gap_m"])
    ok = gi[pi] != tj
    pi, tj = pi[ok], tj[ok]
    if len(pi) == 0:
        return out
    near = shapely.get_coordinates(shapely.shortest_line(pts[pi], geoms[tj]))[1::2]
    dist = np.linalg.norm(near - coords[pi], axis=1)
    # 相手の線の、その点での向き
    s = shapely.line_locate_point(geoms[tj], shapely.points(near))
    L = shapely.length(geoms[tj])
    a = shapely.get_coordinates(shapely.line_interpolate_point(geoms[tj], np.clip(s - 2, 0, L)))
    b = shapely.get_coordinates(shapely.line_interpolate_point(geoms[tj], np.clip(s + 2, 0, L)))
    td = b - a
    td /= np.maximum(np.linalg.norm(td, axis=1, keepdims=True), 1e-9)
    cosang = np.sum(td * d[pi], axis=1)
    good = (dist >= dc["min_gap_m"]) & (cosang <= np.cos(np.radians(dc["min_opposite_deg"])))
    pi, near, dist = pi[good], near[good], dist[good]
    if len(pi) == 0:
        return out
    # 頂点ごとに最も近い相手だけ
    o = np.lexsort((dist, pi))
    pi, near = pi[o], near[o]
    firsts = np.r_[True, pi[1:] != pi[:-1]]
    pi, near = pi[firsts], near[firsts]
    newc = coords.copy()
    newc[pi] = (coords[pi] + near) / 2
    moved = np.zeros(len(geoms), bool)
    moved[np.unique(gi[pi])] = True
    newg = shapely.linestrings(newc, indices=gi)
    for k in np.flatnonzero(moved):
        out[idx[k]] = shapely.to_wkb(newg[k])
    return out


# ---------------------------------------------------------------- 7. 確認用画像
NOISE_BGR = {"parking_area": (60, 60, 230), "retail_service": (40, 160, 240), "service_mesh": (200, 80, 200),
             "small_component": (60, 200, 230)}


def render_debug(gdf: gpd.GeoDataFrame, crs: str, out_dir) -> list:
    written = []
    tf = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x0, y0, x1, y1 = gdf.total_bounds
    tree = shapely.STRtree(gdf.geometry.values)
    merged = gdf["geom_merged_wkb"].to_numpy()

    def lines_of(geoms):
        coords, idx = shapely.get_coordinates(geoms, return_index=True)
        return np.split(coords, np.flatnonzero(np.diff(idx)) + 1) if len(coords) else []

    def draw(bx0, by0, bx1, by1, width_px, path, thick=1, mode="noise"):
        s = width_px / (bx1 - bx0)
        h = int(round((by1 - by0) * s))
        img = np.full((h, width_px, 3), 18, np.uint8)
        hit = tree.query(shapely.box(bx0, by0, bx1, by1))
        sub = gdf.iloc[hit]

        def P(ln):
            return (np.column_stack(((ln[:, 0] - bx0) * s, (by1 - ln[:, 1]) * s)) * 16).astype(np.int32)

        if mode == "noise":
            nz = sub["noise"].to_numpy()
            mj = sub["highway"].isin(MAJOR).to_numpy()
            for sel, col in ((~mj & (nz == None), (150, 150, 150)), (mj & (nz == None), (60, 170, 255))):  # noqa
                cv2.polylines(img, [P(l) for l in lines_of(sub.geometry.values[sel])], False, col, thick,
                              cv2.LINE_AA, 4)
            for k, col in NOISE_BGR.items():
                cv2.polylines(img, [P(l) for l in lines_of(sub.geometry.values[nz == k])], False, col, thick + 1,
                              cv2.LINE_AA, 4)
        else:   # merged：元の線（灰）と、上下線をまとめた線（朱）
            cv2.polylines(img, [P(l) for l in lines_of(sub.geometry.values)], False, (110, 110, 110), thick,
                          cv2.LINE_AA, 4)
            mg = [shapely.from_wkb(w) for w in merged[hit] if w is not None]
            if mg:
                cv2.polylines(img, [P(l) for l in lines_of(np.asarray(mg))], False, (40, 80, 255), thick + 1,
                              cv2.LINE_AA, 4)
        imwrite(path, img)
        written.append(path)

    draw(x0, y0, x1, y1, 4000, out_dir / "01_overview.png")
    for name, (lon, lat, w) in DEBUG_VIEWS.items():
        cx, cy = tf.transform(lon, lat)
        if not (x0 <= cx <= x1 and y0 <= cy <= y1):
            continue
        draw(cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2, 2000, out_dir / f"01_view_{name}.png", 2)
        draw(cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2, 2000, out_dir / f"01_merged_{name}.png", 2, "merged")
    log.info(f"debug images: {len(written)}  （noise：赤=駐車場 橙=商業地 紫=構内の網 黄=小さな孤立成分／merged：朱=上下線の中心線）")
    return written


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--pbf", default=None, help="入力 .osm.pbf（省略時 config.data.osm_pbf）")
    ap.add_argument("--out", default=None, help="出力 .parquet（省略時 config.data.filtered_out）")
    ap.add_argument("--include-parking", action="store_true",
                    help="駐車場内通路も残し、面によるノイズの印も付けない（失敗例A 用）")
    ap.add_argument("--no-areas", action="store_true", help="面の読み込み（2 回目の pbf 読み込み）を省く")
    ap.add_argument("--no-debug", action="store_true")
    args = ap.parse_args()

    cfg = load_config(args.config, args.region)
    f = cfg["osm_filter"]
    crs = cfg["data"]["crs"]
    pbf = rpath(args.pbf or cfg["data"]["osm_pbf"])
    out = rpath(args.out or cfg["data"]["filtered_out"])
    rules = TagRules(f, True if args.include_parking else None)

    with Timer(log, "read pbf (ways)"):
        lons, lats, refs, counts, cols, reasons, n_seen = read_ways(pbf, rules)
    log.info(f"highway ways seen={n_seen:,}  kept={len(counts):,}  points={len(lons):,}")

    areas = None
    if not args.no_areas and f.get("areas"):
        with Timer(log, "read pbf (areas)"):
            areas = read_areas(pbf, f["areas"], crs)
        log.info(f"areas: " + ", ".join(f"{k}={v:,}" for k, v in areas["cat"].value_counts().items()))

    with Timer(log, "project + split into edges"):
        tf = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        xs, ys = tf.transform(lons, lats)
        xy = np.column_stack((xs, ys))
        way, s, e, inv, _, _ = split_into_edges(refs, counts)
        geoms = edge_geometries(xy, s, e)
        length = shapely.length(geoms)
        ui, vi = inv[s], inv[e]
        N = int(inv.max()) + 1
        deg = np.bincount(ui, minlength=N) + np.bincount(vi, minlength=N)
    log.info(f"edges={len(geoms):,}  nodes(used)={int((deg > 0).sum()):,}")

    with Timer(log, "components + chains"):
        _, comp = connected_components(coo_matrix((np.ones(len(ui), np.int8), (ui, vi)), shape=(N, N)),
                                       directed=False)
        ecomp = comp[ui]
        comp_len = np.bincount(ecomp, weights=length)
        cid, ckind = chains(ui, vi, deg)
        chain_len = np.bincount(cid, weights=length)

    with Timer(log, "attributes + noise"):
        df = pd.DataFrame({k: np.asarray(v, dtype=object if k in TAG_COLS else None)[way] for k, v in cols.items()})
        df["u"], df["v"] = refs[s], refs[e]
        df["u_i"], df["v_i"] = ui, vi
        df["deg_u"], df["deg_v"] = deg[ui], deg[vi]
        df["comp_id"], df["comp_len_m"] = ecomp, comp_len[ecomp]
        df["chain_id"], df["chain_kind"], df["chain_len_m"] = cid, ckind[cid], chain_len[cid]
        df["length_m"] = length
        order = list((f.get("areas") or {}).keys())
        df["area_ctx"] = area_context(geoms, areas, order) if areas is not None else None
        df["noise"] = mark_noise(df, f, args.include_parking)

    with Timer(log, "simplify + merge dual carriageways"):
        tol = f.get("simplify_tolerance_m", 0) or 0
        g = shapely.simplify(geoms, tol, preserve_topology=False) if tol > 0 else geoms
        gdf = gpd.GeoDataFrame(df.drop(columns=["u_i", "v_i"]), geometry=g, crs=crs)
        dc = f.get("dual_carriageway")
        gdf["geom_merged_wkb"] = merge_dual(gdf, dc) if dc else None
    n_merged = int(gdf["geom_merged_wkb"].notna().sum())
    log.info(f"dual carriageway: {n_merged:,} edges moved to the centerline")

    with Timer(log, "write"):
        out.parent.mkdir(parents=True, exist_ok=True)
        gdf.to_parquet(out, index=False)
    log.info(f"wrote {out.relative_to(ROOT)}  ({out.stat().st_size / 1e6:.1f} MB)")

    by_hw = gdf.groupby("highway")["length_m"].agg(["count", "sum"]).sort_values("sum", ascending=False)
    nz = gdf.groupby(gdf["noise"].fillna("ok"))["length_m"].agg(["count", "sum"])
    ck = gdf.drop_duplicates("chain_id").groupby("chain_kind")["chain_len_m"].agg(["count", "sum"])
    ac = gdf.groupby(gdf["area_ctx"].fillna("-"))["length_m"].sum()
    stats = {
        "input_pbf": str(pbf.relative_to(ROOT)) if pbf.is_relative_to(ROOT) else str(pbf),
        "crs": crs,
        "include_parking": bool(args.include_parking),
        "ways_seen": n_seen,
        "ways_kept": int(len(counts)),
        "edges": int(len(gdf)),
        "chains": int(cid.max()) + 1,
        "total_length_km": round(float(gdf["length_m"].sum()) / 1000, 1),
        "usable_length_km": round(float(gdf.loc[gdf["noise"].isna(), "length_m"].sum()) / 1000, 1),
        "noise": {k: {"edges": int(r["count"]), "km": round(float(r["sum"]) / 1000, 1)} for k, r in nz.iterrows()},
        "chain_kinds": {k: {"chains": int(r["count"]), "km": round(float(r["sum"]) / 1000, 1)} for k, r in ck.iterrows()},
        "area_ctx_km": {k: round(float(v) / 1000, 1) for k, v in ac.items()},
        "dual_carriageway_edges_merged": n_merged,
        "bounds": [round(float(v), 1) for v in gdf.total_bounds],
        "by_highway": {h: {"edges": int(r["count"]), "km": round(float(r["sum"]) / 1000, 1)}
                       for h, r in by_hw.iterrows()},
        "rejected_at_read": dict(reasons.most_common()),
    }
    write_json(out.with_suffix(".stats.json"), stats)
    log.info(f"total {stats['total_length_km']:,} km  usable {stats['usable_length_km']:,} km  noise "
             + ", ".join(f"{k}={v['km']}km" for k, v in stats["noise"].items() if k != "ok"))

    if not args.no_debug:
        with Timer(log, "debug images"):
            out_dir = debug_run_dir(cfg, "01_filter_osm")
            imgs = render_debug(gdf, crs, out_dir)
            write_json(out_dir / "run_stats.json", stats)
        if args.include_parking and cfg.get("failures", {}).get("auto_archive", True):
            for p in imgs:
                if "_view_" in p.name:
                    archive_failure(cfg, p, "parking_included", "駐車場内通路を残した道路網（フィルタ無効）",
                                    {"script": "01_filter_osm", "include_parking": True})


if __name__ == "__main__":
    main()
