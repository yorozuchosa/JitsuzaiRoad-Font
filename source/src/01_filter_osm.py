"""Phase 0: OSM .pbf から「航空写真で道に見える」道路だけを抽出し、投影済み GeoParquet にする。

処理:
  1. pyosmium で highway=* の way を走査（ノード座標付き）
  2. タグで採否判定（config.osm_filter）
  3. UTM（config.data.crs）へ一括投影 → LineString 化
  4. ノード共有で連結成分を求め、総延長が短い孤立成分を除去
  5. 単純化して GeoParquet 保存 ＋ 統計 JSON ＋ 確認用 PNG

使い方:
  python src/01_filter_osm.py                 # config.yaml の設定で実行
  python src/01_filter_osm.py --include-parking --out data/filtered/roads_with_parking.parquet
"""
from __future__ import annotations

import argparse
from array import array
from collections import Counter

import cv2
import geopandas as gpd
import numpy as np
import osmium
import pyproj
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from common import (ROOT, Timer, add_region_arg, archive_failure, debug_run_dir, get_logger, imwrite, load_config,
                    native_path, rpath, write_json)

log = get_logger("01_filter")

MAJOR = {"motorway", "trunk", "primary", "secondary", "tertiary",
         "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}

# 確認用ズーム画像の中心（lon, lat, 窓の一辺 m）
DEBUG_VIEWS = {   # 地方の範囲内にあるものだけ描かれる
    "sapporo_center": (141.3508, 43.0618, 6000),
    "rural_tokachi": (143.1960, 42.9240, 12000),
    "sendai": (140.8819, 38.2601, 6000),
    "tokyo_center": (139.7671, 35.6812, 6000),
    "nagoya": (136.9066, 35.1709, 6000),
    "kyoto_center": (135.7588, 35.0116, 6000),
    "hiroshima": (132.4596, 34.3963, 6000),
    "matsuyama": (132.7657, 33.8392, 6000),
    "fukuoka": (130.4207, 33.5903, 6000),
    "naha": (127.6811, 26.2124, 6000),
}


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
    cols = {k: [] for k in ("osm_id", "highway", "service", "bridge", "layer", "name")}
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
            # 不正 way: 追加した点を巻き戻す
            for arr in (lons, lats, refs):
                del arr[len(arr) - k:]
            reasons["invalid_geometry"] += 1
            continue
        counts.append(k)
        cols["osm_id"].append(o.id)
        cols["highway"].append(t.get("highway"))
        cols["service"].append(t.get("service"))
        cols["bridge"].append(t.get("bridge") not in (None, "no"))
        cols["layer"].append(_int(t.get("layer")))
        cols["name"].append(t.get("name"))

    return (np.frombuffer(lons, dtype=np.float64), np.frombuffer(lats, dtype=np.float64),
            np.frombuffer(refs, dtype=np.int64), np.frombuffer(counts, dtype=np.int32),
            cols, reasons, n_seen)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def components(refs: np.ndarray, way_of_point: np.ndarray, n_ways: int) -> np.ndarray:
    """way とノードの二部グラフで連結成分を求め、way ごとの成分 ID を返す。"""
    _, node_idx = np.unique(refs, return_inverse=True)
    n_nodes = int(node_idx.max()) + 1
    size = n_ways + n_nodes
    m = coo_matrix((np.ones(len(refs), dtype=np.int8), (way_of_point, n_ways + node_idx)),
                   shape=(size, size))
    _, labels = connected_components(m, directed=False)
    return labels[:n_ways]


def render_debug(gdf: gpd.GeoDataFrame, crs: str, out_dir) -> list:
    written = []
    coords, idx = shapely.get_coordinates(gdf.geometry.values, return_index=True)
    splits = np.flatnonzero(np.diff(idx)) + 1
    lines = np.split(coords, splits)
    major = gdf["highway"].isin(MAJOR).to_numpy()

    def draw(x0, y0, x1, y1, width_px, path, thick=1):
        s = width_px / (x1 - x0)
        h = int(round((y1 - y0) * s))
        img = np.full((h, width_px, 3), 18, np.uint8)
        for is_major, color in ((False, (150, 150, 150)), (True, (60, 170, 255))):
            pts = [np.column_stack(((ln[:, 0] - x0) * s, (y1 - ln[:, 1]) * s)).astype(np.int32)
                   for ln, mj in zip(lines, major) if mj == is_major
                   and ln[:, 0].max() >= x0 and ln[:, 0].min() <= x1
                   and ln[:, 1].max() >= y0 and ln[:, 1].min() <= y1]
            cv2.polylines(img, pts, False, color, thick, cv2.LINE_AA)
        imwrite(path, img)
        written.append(path)
        log.info(f"debug image: {path.relative_to(ROOT)}  ({width_px}x{h}, {1/s:.1f} m/px)")

    x0, y0, x1, y1 = gdf.total_bounds
    draw(x0, y0, x1, y1, 4000, out_dir / "01_overview.png")

    tf = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    for name, (lon, lat, w) in DEBUG_VIEWS.items():
        cx, cy = tf.transform(lon, lat)
        if not (x0 <= cx <= x1 and y0 <= cy <= y1):
            continue
        draw(cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2, 2000, out_dir / f"01_view_{name}.png", 2)
    return written


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--pbf", default=None, help="入力 .osm.pbf（省略時 config.data.osm_pbf）")
    ap.add_argument("--out", default=None, help="出力 .parquet（省略時 config.data.filtered_out）")
    ap.add_argument("--include-parking", action="store_true",
                    help="駐車場内通路等も残す（Phase 4.5 失敗例A 用）")
    ap.add_argument("--no-debug", action="store_true")
    args = ap.parse_args()

    cfg = load_config(args.config, args.region)
    f = cfg["osm_filter"]
    crs = cfg["data"]["crs"]
    pbf = rpath(args.pbf or cfg["data"]["osm_pbf"])
    out = rpath(args.out or cfg["data"]["filtered_out"])
    rules = TagRules(f, True if args.include_parking else None)

    with Timer(log, "read pbf"):
        lons, lats, refs, counts, cols, reasons, n_seen = read_ways(pbf, rules)
    n_ways = len(counts)
    log.info(f"highway ways seen={n_seen:,}  kept={n_ways:,}  points={len(lons):,}")

    with Timer(log, "project + build lines"):
        tf = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        xs, ys = tf.transform(lons, lats)
        way_of_point = np.repeat(np.arange(n_ways, dtype=np.int64), counts)
        geoms = shapely.linestrings(np.column_stack((xs, ys)), indices=way_of_point)
        length = shapely.length(geoms)

    with Timer(log, "connected components"):
        comp = components(refs, way_of_point, n_ways)
        comp_len = np.bincount(comp, weights=length)
        keep = comp_len[comp] >= f.get("min_component_length_m", 0)
    n_small = int((~keep).sum())
    reasons["small_isolated_component"] += n_small
    log.info(f"components={len(comp_len):,}  removed small ways={n_small:,}")

    with Timer(log, "simplify + write"):
        tol = f.get("simplify_tolerance_m", 0) or 0
        g = geoms[keep]
        if tol > 0:
            g = shapely.simplify(g, tol, preserve_topology=False)
        gdf = gpd.GeoDataFrame(
            {k: np.asarray(v, dtype=object if k in ("highway", "service", "name") else None)[keep]
             for k, v in cols.items()},
            geometry=g, crs=crs)
        gdf["length_m"] = length[keep]
        gdf["comp_id"] = comp[keep]
        out.parent.mkdir(parents=True, exist_ok=True)
        gdf.to_parquet(out, index=False)
    log.info(f"wrote {out.relative_to(ROOT)}  ({out.stat().st_size / 1e6:.1f} MB)")

    by_hw = gdf.groupby("highway")["length_m"].agg(["count", "sum"]).sort_values("sum", ascending=False)
    stats = {
        "input_pbf": str(pbf.relative_to(ROOT)) if pbf.is_relative_to(ROOT) else str(pbf),
        "crs": crs,
        "include_parking": bool(args.include_parking),
        "ways_seen": n_seen,
        "ways_kept": len(gdf),
        "total_length_km": round(float(gdf["length_m"].sum()) / 1000, 1),
        "bounds": [round(float(v), 1) for v in gdf.total_bounds],
        "by_highway": {h: {"ways": int(r["count"]), "km": round(float(r["sum"]) / 1000, 1)}
                       for h, r in by_hw.iterrows()},
        "rejected": dict(reasons.most_common()),
    }
    write_json(out.with_suffix(".stats.json"), stats)
    log.info(f"total length {stats['total_length_km']:,} km")

    imgs = []
    if not args.no_debug:
        with Timer(log, "debug images"):
            out_dir = debug_run_dir(cfg, "01_filter_osm")
            imgs = render_debug(gdf, crs, out_dir)
            write_json(out_dir / "run_stats.json", stats)
        # 駐車場込みで抽出した場合は、失敗例A の比較素材として自動退避
        if args.include_parking and cfg.get("failures", {}).get("auto_archive", True):
            for p in imgs:
                archive_failure(cfg, p, "parking_included", "駐車場内通路を残した道路網（フィルタ無効）",
                                {"script": "01_filter_osm", "include_parking": True})


if __name__ == "__main__":
    main()
