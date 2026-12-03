"""Phase 2: 人の目で 46 文字の採用地点を選ぶための review.html を作る／選んだ結果を取り込む。

作る（既定）:
  python src/06_export_review.py                    # 道路・文字の重ね画像 ＋ 各文字上位 N 件の航空写真
  python src/06_export_review.py --photos 15        # 航空写真を全候補ぶん取る（キャッシュは使い回し）
  python src/06_export_review.py --photos 0         # 写真なし（すぐ終わる）
  python src/06_export_review.py --photos-for review_selection.json   # 選んだ候補の写真を最優先で取る

  入力  output/candidates/top_candidates.json（05 の全国選定結果）
  出力  output/candidates/review/review.html と img/
        各候補は「文字が正立する向き」に回した 3 枚重ね（航空写真 JPG / 道路 PNG / 文字の中心線 PNG）。
        航空写真は国土地理院タイルを data/gsi_cache/ にキャッシュし、実際に取得したときだけ間隔を空ける。

  review.html でやること（ブラウザ上で完結。状態はブラウザに自動保存）:
    候補をクリック → その文字の採用地点。保留・該当なし・メモ、面白い誤爆の印（★）も付けられる。
    最後に「選定結果を書き出す」→ review_selection.json がダウンロードされる。

取り込む:
  python src/06_export_review.py --apply <review_selection.json>
    → output/selected_glyphs.json（07 の入力。データ部分は ODbL）
    → ★を付けた候補は 3 枚を合成して output/video_assets/failures/review_marked/ に退避
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import time
import urllib.error
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pyproj
from tqdm import tqdm

from common import ROOT, RUN_ID, Timer, archive_failure, get_logger, load_config, rel, rpath, write_json

log = get_logger("06_review")


def load_refine():
    """05_search_refine.py（数字始まりで import できない）を読み込み、道路・骨格の共通処理を使い回す。"""
    spec = importlib.util.spec_from_file_location("refine05", ROOT / "src" / "05_search_refine.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def cand_id(ch: str, c: dict) -> str:
    key = f"{ch}|{c['lat']:.6f}|{c['lon']:.6f}|{c['angle_deg']}|{c['frame_m']}|{c['font']}"
    return hashlib.sha1(key.encode()).hexdigest()[:8]


# ---------------------------------------------------------------- 表示窓（正立した u,v 座標 → 画素）
class View:
    """候補 1 件の表示窓。中心 (cx,cy)、文字枠 F の scale 倍の正方形を、文字が正立する向きで N px に描く。"""

    def __init__(self, c: dict, N: int, scale: float):
        self.c, self.N = c, N
        self.F = float(c["frame_m"])
        self.half = self.F * scale / 2
        self.t = math.radians(c["angle_deg"])

    def uv_to_px(self, u, v):
        k = self.N / (2 * self.half)
        return (u + self.half) * k, (self.half - v) * k

    def world_to_uv(self, dx, dy):
        cs, sn = math.cos(self.t), math.sin(self.t)
        return dx * cs + dy * sn, -dx * sn + dy * cs

    def pixel_grid_world(self):
        """出力画素の中心ごとの世界座標（UTM）。"""
        g = (np.arange(self.N) + 0.5) / self.N * 2 * self.half - self.half
        U, V = np.meshgrid(g, -g)
        cs, sn = math.cos(self.t), math.sin(self.t)
        return self.c["cx"] + U * cs - V * sn, self.c["cy"] + U * sn + V * cs


def rgba_from_mask(mask: np.ndarray, bgr) -> np.ndarray:
    out = np.zeros(mask.shape + (4,), np.uint8)
    out[..., 0], out[..., 1], out[..., 2] = bgr
    out[..., 3] = mask
    return out


def road_layer(ref, sh, view: View) -> np.ndarray:
    N, c = view.N, view.c
    loc = ref.local_coords(sh, c["cx"], c["cy"], view.half * 1.45)
    mask = np.zeros((N, N), np.uint8)
    if loc is not None:
        coords, splits = loc
        u, v = view.world_to_uv(coords[:, 0], coords[:, 1])
        col, row = view.uv_to_px(u, v)
        pts = (np.column_stack((col, row)) * 16).astype(np.int32)
        cv2.polylines(mask, np.split(pts, splits), False, 255, 2, cv2.LINE_AA, 4)
    return rgba_from_mask(mask, (255, 235, 90))          # ネオン水色


def glyph_layer(pts01: np.ndarray, view: View) -> np.ndarray:
    N, F = view.N, view.F
    mask = np.zeros((N, N), np.uint8)
    u, v = (pts01[:, 0] - 0.5) * F, (0.5 - pts01[:, 1]) * F
    col, row = view.uv_to_px(u, v)
    for x, y in zip(col, row):
        cv2.circle(mask, (int(round(x * 16)), int(round(y * 16))), 2 * 16, 255, -1, cv2.LINE_AA, 4)
    out = rgba_from_mask(mask, (90, 60, 255))           # 赤ピンク
    out[..., 3] = (out[..., 3] * 0.8).astype(np.uint8)
    # 文字枠（正立しているので軸に平行な正方形）
    (x0, y0), (x1, y1) = view.uv_to_px(-F / 2, F / 2), view.uv_to_px(F / 2, -F / 2)
    frame = np.zeros((N, N), np.uint8)
    cv2.rectangle(frame, (int(x0), int(y0)), (int(x1) - 1, int(y1) - 1), 200, 1)
    sel = frame > 0
    out[sel] = (0, 165, 255, 200)
    return out


# ---------------------------------------------------------------- 国土地理院タイル
class GsiTiles:
    def __init__(self, cfg: dict):
        g = cfg["gsi"]
        self.url, self.interval = g["tile_url"], float(g["request_interval_sec"])
        self.ua = g.get("user_agent", "JitsuzaiRoadFont/0.1")
        self.cache = rpath(g["cache_dir"]) / "seamlessphoto"
        self.zmin, self.zmax = int(g.get("zoom_min", 14)), int(g.get("zoom_max", 18))
        self.last = 0.0
        self.downloaded = self.hits = self.missing = 0

    def get(self, z, x, y):
        p = self.cache / str(z) / str(x) / f"{y}.jpg"
        miss = p.with_suffix(".404")
        if p.exists():
            self.hits += 1
            return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if miss.exists():
            return None
        wait = self.interval - (time.monotonic() - self.last)
        if wait > 0:
            time.sleep(wait)
        url = self.url.format(z=z, x=x, y=y)
        data = None
        for attempt in range(3):
            self.last = time.monotonic()
            try:
                req = urllib.request.Request(url, headers={"User-Agent": self.ua})
                with urllib.request.urlopen(req, timeout=20) as r:
                    data = r.read()
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    miss.parent.mkdir(parents=True, exist_ok=True)
                    miss.touch()
                    self.missing += 1
                    return None
                log.warning(f"tile {z}/{x}/{y}: HTTP {e.code}（{attempt + 1}回目）")
            except (urllib.error.URLError, TimeoutError) as e:
                log.warning(f"tile {z}/{x}/{y}: {e}（{attempt + 1}回目）")
            time.sleep(self.interval * (2 + attempt * 3))
        if data is None:
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        self.downloaded += 1
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def photo_layer(tiles: GsiTiles, view: View, crs: str):
    """出力画素ごとに世界座標 → 緯度経度 → Web メルカトル画素を求め、タイルを貼り合わせて remap する。
    回転・縮尺・UTM と経緯度のずれ（子午線収差）をまとめて正確に扱える。"""
    X, Y = view.pixel_grid_world()
    lon, lat = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(X, Y)
    mpp_out = 2 * view.half / view.N
    lat0 = math.radians(float(view.c["lat"]))
    z = math.ceil(math.log2(156543.03392 * math.cos(lat0) / mpp_out) - 0.25)
    z = max(tiles.zmin, min(tiles.zmax, z))
    lat_r = np.radians(lat)
    while z >= tiles.zmin:
        n = 256 * 2 ** z
        px = (lon + 180) / 360 * n
        py = (1 - np.arcsinh(np.tan(lat_r)) / math.pi) / 2 * n
        tx0, tx1 = int(px.min() // 256), int(px.max() // 256)
        ty0, ty1 = int(py.min() // 256), int(py.max() // 256)
        mosaic = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256, 3), np.uint8)
        ok = True
        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):
                im = tiles.get(z, tx, ty)
                if im is None:
                    ok = False
                    break
                mosaic[(ty - ty0) * 256:(ty - ty0 + 1) * 256, (tx - tx0) * 256:(tx - tx0 + 1) * 256] = im
            if not ok:
                break
        if ok:
            img = cv2.remap(mosaic, (px - tx0 * 256 - 0.5).astype(np.float32),
                            (py - ty0 * 256 - 0.5).astype(np.float32), cv2.INTER_LINEAR)
            return img, z
        z -= 1
    return None, None


# ---------------------------------------------------------------- HTML
def gsi_link(lat, lon, z=16):
    return f"https://maps.gsi.go.jp/#{z}/{lat:.6f}/{lon:.6f}/&base=std&ls=seamlessphoto&disp=1&vs=c1g1j0h0k0l0u0t0z0r0s0m0f1"


def write_html(path: Path, data: dict):
    tpl = (ROOT / "src" / "review_template.html").read_text(encoding="utf-8")
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    path.write_text(tpl.replace("/*__DATA__*/null", js), encoding="utf-8")


# ---------------------------------------------------------------- 作る
def build(args, cfg):
    rv = cfg["review"]
    out_dir = rpath(rv["out_dir"])
    img_dir = out_dir / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    N, scale = int(rv["view_px"]), float(rv["view_scale"])
    n_photo = rv["photos_top_per_char"] if args.photos is None else args.photos

    top = json.loads((rpath(cfg["search_refine"]["out_dir"]) / "top_candidates.json").read_text(encoding="utf-8"))
    base = cfg["chars"]["base"]
    chars = [c for c in base if c in top["chars"]]
    if args.chars:
        chars = [c for c in chars if c in args.chars]

    items = []          # (char_index, char, cand)
    for ch in chars:
        for c in top["chars"][ch]:
            c["id"] = cand_id(ch, c)
            c["stem"] = f"{base.index(ch):02d}_{c['rank']:02d}_{c['id']}"
            items.append((base.index(ch), ch, c))
    log.info(f"{len(chars)} chars, {len(items)} candidates, photos for top {n_photo} per char")

    # ---- 道路・文字レイヤー（地方ごとに道路を読み込む）
    ref = load_refine()
    by_region = {}
    for it in items:
        by_region.setdefault(it[2]["region"], []).append(it)
    with Timer(log, "road/glyph layers"):
        for region, its in by_region.items():
            todo = [it for it in its if args.refresh or not (img_dir / f"{it[2]['stem']}_road.png").exists()]
            if not todo:
                continue
            sh = ref.load_shared(load_config(args.config, region))
            for _, ch, c in todo:
                v = View(c, N, scale)
                cv2.imencode(".png", road_layer(ref, sh, v))[1].tofile(str(img_dir / f"{c['stem']}_road.png"))
                cv2.imencode(".png", glyph_layer(sh["skel"][c["font"]][ch], v))[1].tofile(
                    str(img_dir / f"{c['stem']}_glyph.png"))
            log.info(f"  {region}: {len(todo)} candidates")
            del sh

    def html():
        data = {
            "run_id": top["run_id"], "built": RUN_ID, "regions": top["regions"],
            "footer": cfg["video"]["dashboard_footer"],
            "chars": [{
                "char": ch, "index": base.index(ch),
                "cands": [{
                    **{k: c[k] for k in ("rank", "lat", "lon", "angle_deg", "frame_m", "font", "final", "f1",
                                         "coverage", "precision", "road_length_m", "prefecture", "municipality",
                                         "region", "id", "stem")},
                    "photo": (img_dir / f"{c['stem']}_photo.jpg").exists(),
                    "gsi": gsi_link(c["lat"], c["lon"]),
                } for c in top["chars"][ch]],
            } for ch in chars],
        }
        write_html(out_dir / "review.html", data)

    html()

    # ---- 航空写真（各文字の 1 位をまず全部、次に 2 位…の順に取るので、途中で止めても偏らない）
    #      --photos-for で渡した選定結果の候補は順位に関係なく最優先で取る
    extra = set()
    if args.photos_for:
        sel = json.loads(Path(args.photos_for).read_text(encoding="utf-8"))
        extra = {s["id"] for s in sel.get("chars", {}).values() if s.get("id")}
        extra |= {f["id"] for f in sel.get("failures", [])}
    want = sorted((it for it in items if it[2]["rank"] <= n_photo or it[2]["id"] in extra),
                  key=lambda it: (it[2]["id"] not in extra, it[2]["rank"], it[0]))
    want = [it for it in want if args.refresh or not (img_dir / f"{it[2]['stem']}_photo.jpg").exists()]
    if want:
        tiles = GsiTiles(cfg)
        log.info(f"photos: {len(want)} candidates（取得間隔 {tiles.interval}s、キャッシュ {rel(tiles.cache)}）")
        failed = []
        with Timer(log, "photos"):
            for k, (_, ch, c) in enumerate(tqdm(want, ncols=90, mininterval=5)):
                img, z = photo_layer(tiles, View(c, N, scale), c["crs"])
                if img is None:
                    failed.append(f"{ch}#{c['rank']}")
                    continue
                cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tofile(
                    str(img_dir / f"{c['stem']}_photo.jpg"))
                if k % 25 == 24:
                    html()
        log.info(f"tiles: downloaded {tiles.downloaded}, cache hits {tiles.hits}, not available {tiles.missing}")
        if failed:
            log.warning(f"写真なし（タイル未整備）: {', '.join(failed)}")
        html()
    log.info(f"wrote {rel(out_dir / "review.html")}")


# ---------------------------------------------------------------- 取り込む
def composite(img_dir: Path, stem: str) -> np.ndarray:
    def rd(name, flag):
        p = img_dir / f"{stem}_{name}"
        return cv2.imdecode(np.fromfile(str(p), np.uint8), flag) if p.exists() else None

    road, glyph = rd("road.png", cv2.IMREAD_UNCHANGED), rd("glyph.png", cv2.IMREAD_UNCHANGED)
    base = rd("photo.jpg", cv2.IMREAD_COLOR)
    if base is None:
        base = np.full(road.shape[:2] + (3,), 22, np.uint8)
    out = base.astype(np.float32)
    for lay, op in ((road, 0.9), (glyph, 0.7)):
        a = lay[..., 3:4].astype(np.float32) / 255 * op
        out = out * (1 - a) + lay[..., :3].astype(np.float32) * a
    return out.astype(np.uint8)


def apply(args, cfg):
    rv = cfg["review"]
    sel = json.loads(Path(args.apply).read_text(encoding="utf-8"))
    top = json.loads((rpath(cfg["search_refine"]["out_dir"]) / "top_candidates.json").read_text(encoding="utf-8"))
    if sel.get("run_id") != top["run_id"]:
        log.warning(f"選定ファイルの run_id {sel.get('run_id')} が top_candidates.json の {top['run_id']} と違います"
                    "（候補は ID で照合します）")
    by_id = {}
    for ch, lst in top["chars"].items():
        for c in lst:
            by_id[cand_id(ch, c)] = (ch, c)

    glyphs, missing, hold = [], [], []
    for ch in cfg["chars"]["base"]:
        s = sel.get("chars", {}).get(ch, {})
        status = s.get("status", "")
        if status == "hold":
            hold.append(ch)
        if not s.get("id"):
            missing.append(ch)
            continue
        if s["id"] not in by_id:
            raise SystemExit(f"「{ch}」の候補 {s['id']} が top_candidates.json にありません")
        _, c = by_id[s["id"]]
        glyphs.append({
            "char": ch, "status": status or "ok", "note": s.get("note", ""), "candidate_id": s["id"],
            **{k: c[k] for k in ("rank", "lat", "lon", "angle_deg", "frame_m", "font", "final", "f1", "coverage",
                                 "precision", "template_score", "road_length_m", "prefecture", "municipality",
                                 "region", "crs", "cx", "cy", "meridian_convergence_deg")},
        })

    out = {
        "name": "JitsuzaiRoad Font selected glyphs",
        "license": "ODbL 1.0（OpenStreetMap から派生したデータ。https://opendatacommons.org/licenses/odbl/1-0/）",
        "attribution": "Map data © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)",
        "osm_snapshot_date": cfg["data"].get("osm_snapshot_date"),
        "angle_convention": "angle_deg: 文字を地図（UTM グリッド北が上）上で反時計回りに回した角度。frame_m: 文字枠の一辺 m",
        "source_run_id": top["run_id"], "review_exported_at": sel.get("exported_at"), "applied_run_id": RUN_ID,
        "count": len(glyphs), "missing": missing, "hold": hold, "glyphs": glyphs,
    }
    dst = rpath(rv["selected_out"])
    write_json(dst, out)
    log.info(f"wrote {rel(dst)}: {len(glyphs)}/46 文字"
             + (f"、未選定 {''.join(missing)}" if missing else "") + (f"、保留 {''.join(hold)}" if hold else ""))

    img_dir = rpath(rv["out_dir"]) / "img"
    tmp = rpath(cfg["search_refine"]["debug_dir"]) / "06_export_review" / RUN_ID
    n = 0
    for f in sel.get("failures", []):
        if f.get("id") not in by_id:
            continue
        ch, c = by_id[f["id"]]
        stem = f"{cfg['chars']['base'].index(ch):02d}_{c['rank']:02d}_{f['id']}"
        if not (img_dir / f"{stem}_road.png").exists():
            continue
        p = tmp / f"marked_{stem}_{ch}.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        cv2.imencode(".png", composite(img_dir, stem))[1].tofile(str(p))
        archive_failure(cfg, p, "review_marked", f.get("note") or f"目視選定で★を付けた「{ch}」#{c['rank']}",
                        {"script": "06_export_review", "char": ch, "lat": c["lat"], "lon": c["lon"],
                         "place": f"{c['prefecture']}{c['municipality']}", "f1": c["f1"]})
        n += 1
    if n:
        log.info(f"★ {n} 件を failures/review_marked/ に退避")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--photos", type=int, default=None, help="航空写真を取る各文字の上位件数（省略時 config）")
    ap.add_argument("--photos-for", default=None,
                    help="review_selection.json を渡すと、選んだ候補・★の候補の航空写真を順位に関係なく取る")
    ap.add_argument("--chars", default=None, help="対象文字（試験用）")
    ap.add_argument("--refresh", action="store_true", help="既存の画像も作り直す")
    ap.add_argument("--apply", default=None, help="review.html で書き出した review_selection.json を取り込む")
    args = ap.parse_args()
    cfg = load_config(args.config)
    if args.apply:
        apply(args, cfg)
    else:
        build(args, cfg)


if __name__ == "__main__":
    main()
