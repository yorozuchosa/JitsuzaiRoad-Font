"""Phase 2（v2）: 人の目で 72 文字の採用地点を選ぶための review.html を作る／選んだ結果を取り込む。

作る（既定）:
  python src/06_export_review.py                    # 道路・部品色分け文字の重ね画像 ＋ 各文字上位 N 件の航空写真
  python src/06_export_review.py --photos 18        # 航空写真を全候補ぶん取る（キャッシュは使い回し）
  python src/06_export_review.py --photos 0         # 写真なし（すぐ終わる）
  python src/06_export_review.py --photos-for review_selection.json   # 選んだ候補の写真を最優先で取る

  入力  output/candidates/top_candidates.json（05 の全国選定結果）
        output/candidates/refined_all.parquet（文脈・面白枠の補足指標）
        data/templates/confusion.json・templates_meta.json（紛らわしい字・型・部品）
        reference/v1/selected_glyphs.json（v1 ひらがなとの比較サムネイル用・読み取り専用）
  出力  output/candidates/review/review.html と img/
        各候補は「文字が正立する向き」に回した 3 枚重ね（航空写真 JPG / 道路 PNG / 部品色分け中心線 PNG）。
        航空写真は国土地理院タイルを data/gsi_cache/ にキャッシュし、実際に取得したときだけ間隔を空ける。

  review.html でやること（ブラウザ上で完結。状態はブラウザに自動保存）:
    候補をクリック → その文字の採用地点。保留・該当なし・メモ、面白い誤爆の印（★）も付けられる。
    タブ（すべて / カタカナ / 数字 / 記号・゛゜ / 面白枠 / 準候補あり）、スケール帯フィルタ、紛らわしい字の比較サムネイル付き。
    最後に「選定結果を書き出す」→ review_selection.json がダウンロードされる。

取り込む:
  python src/06_export_review.py --apply <review_selection.json>
    → output/selected_glyphs_v2.json（07 の入力。データ部分は ODbL）
    → ★を付けた候補は 3 枚を合成して output/video_assets/failures/review_marked/ に退避
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
import urllib.error
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pyproj
from tqdm import tqdm

import refine_pose as rp
from common import (ROOT, RUN_ID, Timer, archive_failure, char_types, charset, get_logger, load_config, rel, rpath,
                    write_json)

log = get_logger("06_review")

# 部品ごとの色（BGR）。航空写真＋水色道路の上でも見分けやすい高コントラスト配色
COMP_COLORS_BGR = [
    (90, 60, 255),    # 0: 赤ピンク
    (255, 80, 220),   # 1: マゼンタ紫
    (40, 235, 255),   # 2: 黄色
    (30, 155, 255),   # 3: 橙
    (90, 240, 110),   # 4: 黄緑
    (255, 195, 70),   # 5: 青
]
COMP_COLORS_CSS = ["#ff3c5a", "#dc50ff", "#ffeb28", "#ff9b1e", "#6ef05a", "#46c3ff"]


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


def road_layer(sh: dict, view: View) -> np.ndarray:
    N, c = view.N, view.c
    loc = rp.local_coords(sh, c["cx"], c["cy"], view.half * 1.45)
    mask = np.zeros((N, N), np.uint8)
    if loc is not None:
        coords, splits = loc
        u, v = view.world_to_uv(coords[:, 0], coords[:, 1])
        col, row = view.uv_to_px(u, v)
        pts = (np.column_stack((col, row)) * 16).astype(np.int32)
        cv2.polylines(mask, np.split(pts, splits), False, 255, 2, cv2.LINE_AA, 4)
    return rgba_from_mask(mask, (255, 235, 90))          # ネオン水色


def load_skeletons_with_comp(cfg: dict) -> dict[tuple[str, str], tuple[np.ndarray, np.ndarray]]:
    """(font_stem, char) -> (pts01 (M,2), comp (M,) int)。v2 と較正用 v1 ひらがなの両方を読む。"""
    tcfg = cfg["templates"]
    tdir = rpath(tcfg["out_dir"])
    v1_suf = tcfg.get("v1_suffix", "_v1")
    out = {}
    for fp in tcfg["fonts"]:
        stem = rpath(fp).stem
        for suf in ("", v1_suf):
            p = tdir / f"{stem}{suf}_skeleton.json"
            if not p.exists():
                continue
            sk = json.loads(p.read_text(encoding="utf-8"))["glyphs"]
            for ch, g in sk.items():
                pts = np.asarray(g["points"], np.float32)
                comp = np.asarray(g["comp"], int) if "comp" in g else np.zeros(len(pts), int)
                out[(stem, ch)] = (pts, comp)
    return out


def glyph_layer(pts01: np.ndarray, comp: np.ndarray, view: View) -> np.ndarray:
    """部品（comp）ごとに色分けしたお手本の中心線レイヤー＋橙の文字枠。"""
    N, F = view.N, view.F
    out = np.zeros((N, N, 4), np.uint8)
    u, v = (pts01[:, 0] - 0.5) * F, (0.5 - pts01[:, 1]) * F
    col, row = view.uv_to_px(u, v)
    uniq = np.unique(comp)
    for k, cid in enumerate(uniq):
        m = np.zeros((N, N), np.uint8)
        idx = np.flatnonzero(comp == cid)
        for x, y in zip(col[idx], row[idx]):
            cv2.circle(m, (int(round(x * 16)), int(round(y * 16))), 2 * 16, 255, -1, cv2.LINE_AA, 4)
        bgr = COMP_COLORS_BGR[k % len(COMP_COLORS_BGR)]
        alpha = (m.astype(np.float32) * 0.85).astype(np.uint8)
        sel = alpha > out[..., 3]
        out[sel, 0] = bgr[0]
        out[sel, 1] = bgr[1]
        out[sel, 2] = bgr[2]
        out[sel, 3] = alpha[sel]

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
        self.ua = g.get("user_agent", "JitsuzaiRoadFont/0.2")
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
    """出力画素ごとに世界座標 → 緯度経度 → Web メルカトル画素を求め、タイルを貼り合わせて remap する。"""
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


# ---------------------------------------------------------------- 補足データ（文脈・面白枠・紛らわしい字）
EXTRA_COLS = ["ring_lines", "crossings_excess", "gap_open", "comp_cov_min", "hole_closed",
              "isolation", "impact", "rank_longest", "rank_isolated", "ring_bonus",
              "road_roundabout", "road_link", "road_bridge"]


def load_extra_metrics(cfg: dict) -> dict[tuple[str, float, float], dict]:
    """refined_all.parquet の選定行から、top_candidates.json に無い文脈・面白枠の補足列を引く。"""
    p = rpath(cfg["search_refine"]["out_dir"]) / "refined_all.parquet"
    if not p.exists():
        return {}
    df = pd.read_parquet(p)
    sel = df[df["selected_rank"] > 0]
    cols = [c for c in EXTRA_COLS if c in sel.columns]
    out = {}
    for r in sel.itertuples():
        d = {}
        for col in cols:
            v = getattr(r, col)
            if pd.isna(v):
                d[col] = None
            elif col in ("rank_longest", "rank_isolated"):
                d[col] = int(v)
            else:
                d[col] = round(float(v), 3)
        out[(r.char, round(float(r.lat), 5), round(float(r.lon), 5))] = d
    return out


def load_rivals_info(cfg: dict, chars_set: set[str], max_rivals: int = 3) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    """confusion.json から各字の紛らわしい相手（最大 max_rivals 件）と、必要な v1 ひらがな地点情報を返す。"""
    conf_p = rpath(cfg["templates"]["out_dir"]) / "confusion.json"
    v1_p = rpath(cfg["search_refine"]["selection"]["v1_selected"])
    v1_glyphs = {}
    if v1_p.exists():
        for g in json.loads(v1_p.read_text(encoding="utf-8")).get("glyphs", []):
            if g.get("lat") is not None:
                v1_glyphs[g["char"]] = g

    rivals_map: dict[str, list[dict]] = {}
    v1_needed: dict[str, dict] = {}
    if not conf_p.exists():
        return rivals_map, v1_needed

    raw = json.loads(conf_p.read_text(encoding="utf-8")).get("rivals", {})
    for ch in chars_set:
        lst = raw.get(ch, [])
        # forced / same_shape を優先し、次に chamfer が小さい順
        ranked = sorted(lst, key=lambda x: (not x.get("forced", False), not x.get("same_shape", False), x.get("chamfer", 9.0)))
        picked, seen = [], set()
        for e in ranked:
            rv = e["rival"]
            if rv == ch or rv in seen:
                continue
            if rv in chars_set:
                seen.add(rv)
                picked.append({
                    "char": rv, "set": "v2", "same_shape": bool(e.get("same_shape")),
                    "forced": bool(e.get("forced")), "chamfer": round(float(e.get("chamfer", 0)), 3),
                })
            elif rv in v1_glyphs:
                seen.add(rv)
                v1_needed[rv] = v1_glyphs[rv]
                vg = v1_glyphs[rv]
                picked.append({
                    "char": rv, "set": "v1", "same_shape": bool(e.get("same_shape")),
                    "forced": bool(e.get("forced")), "chamfer": round(float(e.get("chamfer", 0)), 3),
                    "stem": f"v1_{ord(rv):04x}",
                    "place": f"{vg.get('prefecture', '')}{vg.get('municipality', '')}",
                    "frame_m": round(float(vg["frame_m"])),
                })
            if len(picked) >= max_rivals:
                break
        rivals_map[ch] = picked
    return rivals_map, v1_needed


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
    cs = charset(cfg)
    types = char_types(cfg)
    base = cs.search
    chars = [c for c in base if c in top["chars"]]
    if args.chars:
        chars = [c for c in chars if c in args.chars]

    extra_m = load_extra_metrics(cfg)
    rivals_map, v1_needed = load_rivals_info(cfg, set(chars))
    skels = load_skeletons_with_comp(cfg)
    fun_purpose = cfg["search_fun"]["roads"]

    items = []          # (char_index, char, cand, purpose)
    for ch in chars:
        for c in top["chars"][ch]:
            c["id"] = cand_id(ch, c)
            c["stem"] = f"{cs.index(ch):02d}_{c['rank']:02d}_{c['id']}"
            for k_ex, v_ex in extra_m.get((ch, round(float(c["lat"]), 5), round(float(c["lon"]), 5)), {}).items():
                c.setdefault(k_ex, v_ex)
            purpose = fun_purpose if c.get("route") == "04c" else "search"
            items.append((cs.index(ch), ch, c, purpose))
    log.info(f"{len(chars)} chars, {len(items)} candidates, v1 rival thumbs {len(v1_needed)}, photos for top {n_photo} per char")

    # ---- 道路・部品色分け文字レイヤー（地方 × 道路集合ごとに読み込む）
    by_rp: dict[tuple[str, str], list] = {}
    for it in items:
        by_rp.setdefault((it[2]["region"], it[3]), []).append(it)
    # v1 ひらがな比較サムネイルも地方ごとにまとめて描く
    v1_by_reg: dict[str, list[tuple[str, dict]]] = {}
    for ch_v1, vg in v1_needed.items():
        v1_by_reg.setdefault(vg["region"], []).append((ch_v1, vg))

    with Timer(log, "road/glyph layers"):
        all_keys = sorted(set(by_rp.keys()) | {(r, "search") for r in v1_by_reg})
        for region, purpose in all_keys:
            its = by_rp.get((region, purpose), [])
            todo = [it for it in its if args.refresh or not (img_dir / f"{it[2]['stem']}_road.png").exists()
                    or not (img_dir / f"{it[2]['stem']}_glyph.png").exists()]
            v1_list = v1_by_reg.get(region, []) if purpose == "search" else []
            v1_todo = [(ch1, vg) for ch1, vg in v1_list
                       if args.refresh or not (img_dir / f"v1_{ord(ch1):04x}_road.png").exists()]
            if not todo and not v1_todo:
                continue
            sh = rp.load_shared(load_config(args.config, region), purpose)
            for _, ch, c, _ in todo:
                v = View(c, N, scale)
                cv2.imencode(".png", road_layer(sh, v))[1].tofile(str(img_dir / f"{c['stem']}_road.png"))
                pts, comp = skels[(c["font"], ch)]
                cv2.imencode(".png", glyph_layer(pts, comp, v))[1].tofile(str(img_dir / f"{c['stem']}_glyph.png"))
            for ch1, vg in v1_todo:
                v = View(vg, 180, scale)
                stem1 = f"v1_{ord(ch1):04x}"
                cv2.imencode(".png", road_layer(sh, v))[1].tofile(str(img_dir / f"{stem1}_road.png"))
                font1 = vg.get("font") or Path(cfg["templates"]["fonts"][0]).stem
                if (font1, ch1) in skels:
                    pts, comp = skels[(font1, ch1)]
                    cv2.imencode(".png", glyph_layer(pts, comp, v))[1].tofile(str(img_dir / f"{stem1}_glyph.png"))
            log.info(f"  {region} ({purpose}): {len(todo)} candidates" + (f" + {len(v1_todo)} v1 rivals" if v1_todo else ""))
            del sh

    cand_fields = ("rank", "tier", "band", "pass", "route", "lat", "lon", "angle_deg", "frame_m", "font",
                   "score", "machine_rank", "shape", "f1", "coverage", "part_cov_min", "precision",
                   "rival", "rival_margin", "grid", "uniqueness", "road_types", "road_length_m",
                   "prefecture", "municipality", "region", "id", "stem", *EXTRA_COLS)

    def html():
        char_entries = []
        for ch in chars:
            tinfo = types.get(ch, {})
            # 部品数（代表書体）
            f0 = Path(cfg["templates"]["fonts"][0]).stem
            n_comp = int(len(np.unique(skels[(f0, ch)][1]))) if (f0, ch) in skels else 1
            char_entries.append({
                "char": ch, "index": cs.index(ch),
                "group": cs.kind(ch), "type": tinfo.get("type", "A"),
                "n_comp": n_comp,
                "has_fallback": any(c.get("tier") == "fallback" for c in top["chars"][ch]),
                "rivals": rivals_map.get(ch, []),
                "cands": [{
                    **{k: c.get(k) for k in cand_fields},
                    "photo": (img_dir / f"{c['stem']}_photo.jpg").exists(),
                    "gsi": gsi_link(c["lat"], c["lon"]),
                } for c in top["chars"][ch]],
            })
        data = {
            "version": cfg["font"].get("version", "2.0"),
            "run_id": top["run_id"], "built": RUN_ID, "regions": top["regions"],
            "fallback_chars": top.get("fallback_chars", ""),
            "footer": cfg["video"]["dashboard_footer"],
            "comp_colors": COMP_COLORS_CSS,
            "chars": char_entries,
        }
        write_html(out_dir / "review.html", data)

    html()

    # ---- 航空写真（各文字の 1 位をまず全部、次に 2 位…の順に取るので、途中で止めても偏らない）
    extra = set()
    if args.photos_for:
        sel = json.loads(Path(args.photos_for).read_text(encoding="utf-8"))
        extra = {s["id"] for s in sel.get("chars", {}).values() if s.get("id")}
        extra |= {f["id"] for f in sel.get("failures", [])}
    want = sorted((it for it in items if it[2]["rank"] <= n_photo or it[2].get("pass") == "indep_dot" or it[2]["id"] in extra),
                  key=lambda it: (it[2]["id"] not in extra, it[2]["rank"], it[0]))
    want = [it for it in want if args.refresh or not (img_dir / f"{it[2]['stem']}_photo.jpg").exists()]
    if want:
        tiles = GsiTiles(cfg)
        log.info(f"photos: {len(want)} candidates（取得間隔 {tiles.interval}s、キャッシュ {rel(tiles.cache)}）")
        failed = []
        with Timer(log, "photos"):
            for k, (_, ch, c, _) in enumerate(tqdm(want, ncols=90, mininterval=5)):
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
    log.info(f"wrote {rel(out_dir / 'review.html')}")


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
    for lay, op in ((road, 0.9), (glyph, 0.8)):
        a = lay[..., 3:4].astype(np.float32) / 255 * op
        out = out * (1 - a) + lay[..., :3].astype(np.float32) * a
    return out.astype(np.uint8)


def apply(args, cfg):
    rv = cfg["review"]
    cs = charset(cfg)
    sel = json.loads(Path(args.apply).read_text(encoding="utf-8"))
    top = json.loads((rpath(cfg["search_refine"]["out_dir"]) / "top_candidates.json").read_text(encoding="utf-8"))
    if sel.get("run_id") != top["run_id"]:
        log.warning(f"選定ファイルの run_id {sel.get('run_id')} が top_candidates.json の {top['run_id']} と違います"
                    "（候補は ID で照合します）")
    by_id = {}
    for ch, lst in top["chars"].items():
        for c in lst:
            by_id[cand_id(ch, c)] = (ch, c)

    copy_keys = ("rank", "tier", "band", "pass", "route", "lat", "lon", "angle_deg", "frame_m", "font",
                 "score", "machine_rank", "shape", "f1", "coverage", "part_cov_min", "precision",
                 "rival", "rival_margin", "grid", "uniqueness", "road_types", "road_length_m",
                 "prefecture", "municipality", "region", "crs", "cx", "cy", "meridian_convergence_deg")

    glyphs, missing, hold = [], [], []
    for ch in cs.search:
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
            "char": ch, "group": cs.kind(ch), "status": status or "ok",
            "note": s.get("note", ""), "candidate_id": s["id"],
            **{k: c.get(k) for k in copy_keys if k in c},
        })

    out = {
        "name": "JitsuzaiRoad Font v2.0 selected glyphs",
        "version": cfg["font"].get("version", "2.0"),
        "license": "ODbL 1.0（OpenStreetMap から派生したデータ。https://opendatacommons.org/licenses/odbl/1-0/）",
        "attribution": "Map data © OpenStreetMap contributors (https://www.openstreetmap.org/copyright)",
        "osm_snapshot_date": cfg["data"].get("osm_snapshot_date"),
        "angle_convention": "angle_deg: 文字を地図（UTM グリッド北が上）上で反時計回りに回した角度。frame_m: 文字枠の一辺 m",
        "source_run_id": top["run_id"], "review_exported_at": sel.get("exported_at"), "applied_run_id": RUN_ID,
        "count": len(glyphs), "total": len(cs.search), "missing": missing, "hold": hold, "glyphs": glyphs,
    }
    dst = rpath(rv["selected_out"])
    write_json(dst, out)
    log.info(f"wrote {rel(dst)}: {len(glyphs)}/{len(cs.search)} 文字"
             + (f"、未選定 {''.join(missing)}" if missing else "") + (f"、保留 {''.join(hold)}" if hold else ""))

    img_dir = rpath(rv["out_dir"]) / "img"
    tmp = rpath(cfg["search_refine"]["debug_dir"]) / "06_export_review" / RUN_ID
    n = 0
    for f in sel.get("failures", []):
        if f.get("id") not in by_id:
            continue
        ch, c = by_id[f["id"]]
        stem = f"{cs.index(ch):02d}_{c['rank']:02d}_{f['id']}"
        if not (img_dir / f"{stem}_road.png").exists():
            continue
        p = tmp / f"marked_{stem}_{ch}.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        cv2.imencode(".png", composite(img_dir, stem))[1].tofile(str(p))
        archive_failure(cfg, p, "review_marked", f.get("note") or f"目視選定で★を付けた「{ch}」#{c['rank']}",
                        {"script": "06_export_review", "char": ch, "lat": c["lat"], "lon": c["lon"],
                         "place": f"{c['prefecture']}{c['municipality']}", "shape": c.get("shape"), "f1": c.get("f1")})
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
