"""Phase 1: 道路ベクタを縮尺ごとの二値画像タイルにする（粗探索 04 の入力）。

各縮尺（1文字枠の幅 frame_m）について
  m/px = frame_m / coarse_size_px   （32px テンプレートがちょうど 1 文字枠になる解像度）
で全域を tile_px 四方のタイルに分割し、道路を等幅の線で描く。
タイルは overlap_px 重ねて並べるので、境界をまたぐ文字も必ずどこかのタイルに丸ごと入る。

v2: 道路は read_roads(purpose="search")。ノイズの印の道（駐車場・商業地・私道網・切れ端）を除き、
上下線は中心線にまとめた形を描く。探索で字を当てる道と、文脈（枠の外側の混み具合・格子らしさ）を測る道を
同じにするため、交差点もこの道路集合の中で次数を数え直して junctions.npz に書く（駐車場の通路が
付いているだけの点は交差点にしない）。文脈マップ自体は 04a がタイルごとに context.py で計算する。

出力:
  data/tiles/<frame>m/r###_c###.png   0/255 の二値 PNG
  data/tiles/<frame>m/index.json      座標変換情報とタイル一覧
  data/tiles/junctions.npz            交差点（次数 3 以上）の UTM 座標と次数
画素 (row, col) の中心の UTM 座標:
  X = origin_x + (tile.x_px + col + 0.5) * mpp
  Y = origin_y - (tile.y_px + row + 0.5) * mpp
"""
from __future__ import annotations

import argparse

import cv2
import geopandas as gpd
import numpy as np
import pyproj
import shapely

import context as ctx
from topology import junctions
from common import (ROOT, Timer, add_region_arg, debug_run_dir, get_logger, imwrite, load_config, read_roads, rpath,
                    write_json)

log = get_logger("03_tiles")


def prepare(gdf: gpd.GeoDataFrame):
    geoms = gdf.geometry.values
    coords, idx = shapely.get_coordinates(geoms, return_index=True)
    offsets = np.concatenate(([0], np.cumsum(np.bincount(idx, minlength=len(geoms)))))
    tree = shapely.STRtree(geoms)
    return coords, offsets, tree


def rasterize_scale(frame_m, coords, offsets, tree, bounds, rcfg, tcfg, out_dir):
    SC, S = tcfg["coarse_size_px"], tcfg["size_px"]
    mpp = frame_m / SC
    tile, ov = rcfg["tile_px"], rcfg["overlap_px"]
    stride = tile - ov
    lw = max(1, int(round(rcfg["line_width_px"] * SC / S)))
    min_px = rcfg["min_road_ratio"] * tile * tile

    x0, y0, x1, y1 = bounds
    origin_x, origin_y = np.floor(x0 / mpp) * mpp - ov * mpp, np.ceil(y1 / mpp) * mpp + ov * mpp
    W = int(np.ceil((x1 - origin_x) / mpp)) + ov
    H = int(np.ceil((origin_y - y0) / mpp)) + ov
    n_cols, n_rows = int(np.ceil(max(W - ov, 1) / stride)), int(np.ceil(max(H - ov, 1) / stride))

    # 全座標を一度だけ画素座標（サブピクセル精度 4bit）に変換
    shift = 4
    pix = np.empty_like(coords)
    pix[:, 0] = (coords[:, 0] - origin_x) / mpp
    pix[:, 1] = (origin_y - coords[:, 1]) / mpp

    out_dir.mkdir(parents=True, exist_ok=True)
    tiles, coverage = [], np.zeros((n_rows, n_cols), np.float32)
    for r in range(n_rows):
        for c in range(n_cols):
            xp, yp = c * stride, r * stride
            bx0, by1 = origin_x + xp * mpp, origin_y - yp * mpp
            box = shapely.box(bx0, by1 - tile * mpp, bx0 + tile * mpp, by1)
            hit = tree.query(box)
            if len(hit) == 0:
                continue
            off = np.array([xp, yp])
            lines = [((pix[offsets[i]:offsets[i + 1]] - off) * (1 << shift)).astype(np.int32) for i in hit]
            img = np.zeros((tile, tile), np.uint8)
            cv2.polylines(img, lines, False, 255, lw, cv2.LINE_8, shift)
            n = int(np.count_nonzero(img))
            coverage[r, c] = n / (tile * tile)
            if n < min_px:
                continue
            name = f"r{r:03d}_c{c:03d}.png"
            imwrite(out_dir / name, img)
            tiles.append({"file": name, "row": r, "col": c, "x_px": xp, "y_px": yp, "road_px": n})

    index = {
        "frame_m": frame_m, "mpp": mpp, "template_px": SC, "line_width_px": lw,
        "origin_x": origin_x, "origin_y": origin_y,
        "tile_px": tile, "overlap_px": ov, "stride_px": stride,
        "grid": [n_rows, n_cols], "tiles": tiles,
    }
    write_json(out_dir / "index.json", index)
    return index, coverage


def context_debug(cfg, tiles_root, frames, jxy, field, dbg):
    """確認用：代表地点のまわりの道路・周辺密度・格子らしさ・交差点密度・減点を並べる。"""
    from PIL import Image, ImageDraw, ImageFont

    ccfg = cfg["context"]
    tf = pyproj.Transformer.from_crs("EPSG:4326", cfg["data"]["crs"], always_xy=True)
    fnt = ImageFont.truetype(str(rpath(cfg["templates"]["fonts"][0])), 16)
    s = cfg["templates"]["coarse_size_px"]
    for name, (lon, lat) in (ccfg.get("debug_places") or {}).items():
        X, Y = tf.transform(lon, lat)
        for fm in frames:
            if fm > 1250:
                continue
            d = tiles_root / f"{int(fm)}m"
            idx = __import__("json").loads((d / "index.json").read_text(encoding="utf-8"))
            mpp, ox, oy, T = idx["mpp"], idx["origin_x"], idx["origin_y"], idx["tile_px"]
            px, py = (X - ox) / mpp, (oy - Y) / mpp
            best = None
            for t in idx["tiles"]:
                lx, ly = px - t["x_px"], py - t["y_px"]
                if 0 <= lx < T and 0 <= ly < T:
                    edge = min(lx, ly, T - lx, T - ly)
                    if best is None or edge > best[0]:
                        best = (edge, t, lx, ly)
            if best is None:
                continue
            _, t, lx, ly = best
            m = (cv2.imdecode(np.fromfile(str(d / t["file"]), np.uint8), cv2.IMREAD_GRAYSCALE) > 0).astype(np.float32)
            jx = (jxy[0] - ox) / mpp - t["x_px"]
            jy = (oy - jxy[1]) / mpp - t["y_px"]
            orient = field.rasters(ox, oy, mpp, t["x_px"], t["y_px"], *m.shape)
            cm = ctx.context_maps(m, ctx.junction_raster(jx, jy, m.shape), orient, s, mpp, ccfg)
            h = 160
            y0, x0 = int(np.clip(ly - h, 0, T - 2 * h)), int(np.clip(lx - h, 0, T - 2 * h))
            sl = np.s_[y0:y0 + 2 * h, x0:x0 + 2 * h]
            road = cv2.cvtColor((m[sl] * 235).astype(np.uint8), cv2.COLOR_GRAY2BGR)
            cv2.rectangle(road, (h - s // 2, h - s // 2), (h + s // 2, h + s // 2), (0, 160, 255), 1)
            panels = [("道路（探索タイル）", road),
                      ("周辺の本数 ring_lines（枠幅あたり 0〜2 本）", ctx.colorize(ctx.full(cm, "ring_lines", m.shape)[sl], 2.0)),
                      ("格子らしさ grid（0〜1）", ctx.colorize(ctx.full(cm, "grid", m.shape)[sl], 1.0)),
                      ("交差点密度（0〜300 個/km²）", ctx.colorize(ctx.full(cm, "junc_km2", m.shape)[sl], 300)),
                      (f"減点 {ccfg['mu']}×max(0,grid−{ccfg['g0']})×min(本数,{ccfg['ring_lines_cap']})（0〜0.3）",
                       ctx.colorize(cm["penalty"][sl], 0.3))]
            k = 2
            W = len(panels) * (2 * h * k + 8)
            im = Image.new("RGB", (W, 2 * h * k + 52), (255, 255, 255))
            dr = ImageDraw.Draw(im)
            dr.text((6, 4), f"{name}  枠 {int(fm)} m（橙の四角）  {mpp:.2f} m/px", font=fnt, fill=(0, 0, 0))
            for i, (lab, img) in enumerate(panels):
                big = cv2.resize(img, (2 * h * k, 2 * h * k), interpolation=cv2.INTER_NEAREST)
                im.paste(Image.fromarray(cv2.cvtColor(big, cv2.COLOR_BGR2RGB)), (i * (2 * h * k + 8), 48))
                dr.text((i * (2 * h * k + 8) + 4, 26), lab, font=fnt, fill=(40, 40, 40))
            buf = __import__("io").BytesIO()
            im.save(buf, format="PNG")
            (dbg / f"context_{name}_{int(fm)}m.png").write_bytes(buf.getvalue())


def coverage_image(coverage, saved, path, cell=6):
    """タイル格子の可視化: 保存タイル=道路密度で明るさ、未保存=暗い。"""
    h, w = coverage.shape
    v = np.clip(coverage / max(coverage.max(), 1e-9), 0, 1) ** 0.5
    img = np.zeros((h, w, 3), np.uint8)
    img[..., 1] = (v * 230).astype(np.uint8)
    img[..., 2] = (v * 120).astype(np.uint8)
    img[~saved] //= 4
    imwrite(path, cv2.resize(img, (w * cell, h * cell), interpolation=cv2.INTER_NEAREST))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--roads", default=None, help="入力 GeoParquet（省略時 config.data.filtered_out）")
    ap.add_argument("--frames", default=None, help="カンマ区切りの枠幅 m（省略時 config 全部）")
    args = ap.parse_args()

    cfg = load_config(args.config, args.region)
    rcfg, tcfg = cfg["raster"], cfg["templates"]
    frames = [float(f) for f in args.frames.split(",")] if args.frames else rcfg["frame_widths_m"]
    roads = rpath(args.roads or cfg["data"]["filtered_out"])
    tiles_root = rpath(cfg["data"]["tiles_dir"]) / roads.stem
    dbg = debug_run_dir(cfg, "03_rasterize_tiles")

    with Timer(log, "load roads"):
        gdf = read_roads(cfg, roads, columns=["u", "v"])
        coords, offsets, tree = prepare(gdf)
    log.info(f"{len(gdf):,} lines, {len(coords):,} vertices")
    tiles_root.mkdir(parents=True, exist_ok=True)
    with Timer(log, "junctions"):
        jx, jy, jd = junctions(gdf) if "u" in gdf else (np.zeros(0), np.zeros(0), np.zeros(0, int))
        np.savez_compressed(tiles_root / "junctions.npz", x=jx, y=jy, deg=jd)
    log.info(f"junctions (deg>=3, noise excluded): {len(jx):,}")

    summary = {}
    for fm in frames:
        label = f"{int(fm)}m"
        with Timer(log, f"frame {label}") as t:
            index, cov = rasterize_scale(fm, coords, offsets, tree, gdf.total_bounds, rcfg, tcfg,
                                         tiles_root / label)
        n_rows, n_cols = index["grid"]
        saved = np.zeros((n_rows, n_cols), bool)
        for ti in index["tiles"]:
            saved[ti["row"], ti["col"]] = True
        mp = sum(1 for _ in index["tiles"]) * index["tile_px"] ** 2 / 1e6
        log.info(f"  {index['mpp']:.2f} m/px  grid {n_rows}x{n_cols}  saved {len(index['tiles'])} tiles "
                 f"({len(index['tiles']) / (n_rows * n_cols):.0%}, {mp:,.0f} Mpx)")
        summary[label] = {"mpp": index["mpp"], "grid": index["grid"], "tiles": len(index["tiles"]),
                          "megapixels": round(mp), "seconds": round(t.elapsed, 1)}
        coverage_image(cov, saved, dbg / f"coverage_{label}.png")

        # 道路が最も多いタイルを 1 枚コピー（確認用）
        if index["tiles"]:
            best = max(index["tiles"], key=lambda t: t["road_px"])
            img = cv2.imdecode(np.fromfile(str(tiles_root / label / best["file"]), np.uint8), cv2.IMREAD_GRAYSCALE)
            imwrite(dbg / f"sample_densest_{label}.png", img)

    with Timer(log, "context debug"):
        context_debug(cfg, tiles_root, frames, (jx, jy), ctx.SegmentField(gdf), dbg)
    write_json(tiles_root / "summary.json", summary)
    write_json(dbg / "summary.json", summary)
    log.info(f"tiles: {tiles_root.relative_to(ROOT)}   debug: {dbg.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
