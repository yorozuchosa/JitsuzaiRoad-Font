"""全スクリプト共通のユーティリティ（設定読み込み・パス解決・ログ）。"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config(path: str | Path | None = None, region: str | None = None) -> dict:
    """config.yaml を読み、地方（region）に応じて {region} を置換し CRS を設定する。"""
    p = Path(path) if path else ROOT / "config.yaml"
    with open(p, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    region = region or cfg["project"]["region"]
    regions = cfg.get("regions") or {}
    if regions and region not in regions:
        raise ValueError(f"未知の地方: {region}（config.regions: {', '.join(regions)}）")
    cfg["project"]["region"] = region
    if region in regions:
        cfg["data"]["crs"] = regions[region]["crs"]

    def fill(o):
        if isinstance(o, dict):
            return {k: fill(v) for k, v in o.items()}
        if isinstance(o, list):
            return [fill(v) for v in o]
        return o.replace("{region}", region) if isinstance(o, str) else o

    cfg = fill(cfg)
    ch = cfg.get("chars", {})
    if "base" not in ch:   # v1 由来のスクリプト互換：探索対象の字
        ch["base"] = "".join(ch.get(k, "") for k in CHAR_GROUPS)
    return cfg


# ---------------------------------------------------------------- 文字セット（v2）
CHAR_GROUPS = ("katakana", "digits", "symbols", "marks")   # この順が並び順・ファイル番号になる

# カタカナの濁音・半濁音（v2 で合成）。ひらがなは v0.1 から取り込むのでここには含めない
VOICED_KATA = dict(zip("ガギグゲゴザジズゼゾダヂヅデドバビブベボヴ", "カキクケコサシスセソタチツテトハヒフヘホウ"))
SEMI_KATA = dict(zip("パピプペポ", "ハヒフヘホ"))


class CharSet:
    """v2 の文字の情報を 1 か所にまとめたもの。

    search      探索する字（katakana + digits + symbols + marks の順）
    kind(ch)    "katakana" / "digits" / "symbols" / "marks"
    index(ch)   並び順（ファイル番号 NN_<字> に使う。0 始まり）
    ascii_of(ch)   全角の探索字に割り当てる ASCII の字（無ければ空）
    advance(c)  送り幅（全角 1000、ASCII は 550〜600）
    frozen_ranges   v0.1 から輪郭を取り込むコードポイントの範囲
    """

    def __init__(self, cfg: dict):
        c = cfg["chars"]
        self.groups = {k: c.get(k, "") for k in CHAR_GROUPS}
        self.search = "".join(self.groups.values())
        if len(set(self.search)) != len(self.search):
            raise ValueError("chars の探索字に重複があります")
        self._kind = {ch: k for k, s in self.groups.items() for ch in s}
        self._index = {ch: i for i, ch in enumerate(self.search)}
        self.mvp = c.get("mvp_subset") or self.search
        self.v1_base = c.get("v1_base", "")
        fz = c.get("frozen_v1") or {}
        self.frozen_ttf = rpath(fz["ttf"]) if fz.get("ttf") else None
        self.frozen_ranges = [tuple(r) for r in fz.get("ranges", [])]
        sk = c.get("small_kana") or {}
        self.small = dict(zip(sk.get("chars", ""), sk.get("from", "")))
        a = c.get("ascii") or {}
        self.ascii_map = dict(a.get("map") or {})            # ASCII → 全角の探索字
        for k, v in self.ascii_map.items():
            if v not in self._kind:
                raise ValueError(f"chars.ascii.map: {k!r} の割り当て先 {v!r} が探索字にありません")
        self.ascii_advance = int(a.get("advance", 550))
        self.ascii_wide = {k: int(v) for k, v in (a.get("advance_wide") or {}).items()}
        self.full_advance = int(c.get("fullwidth_advance", 1000))
        self.space_advance = int(c.get("space_advance", 500))
        self.voiced, self.semi = VOICED_KATA, SEMI_KATA

    def kind(self, ch: str) -> str:
        return self._kind[ch]

    def index(self, ch: str) -> int:
        return self._index[ch]

    def order(self, chars) -> list[str]:
        """探索字の並び順に並べ替える（探索字でないものは落とす）。"""
        return sorted((ch for ch in set(chars) if ch in self._index), key=self._index.get)

    def ascii_of(self, ch: str) -> list[str]:
        return [a for a, f in self.ascii_map.items() if f == ch]

    def advance(self, c: str) -> int:
        if c == " ":
            return self.space_advance
        if c in self.ascii_map:
            return self.ascii_wide.get(c, self.ascii_advance)
        return self.full_advance

    def is_frozen(self, cp: int) -> bool:
        return any(lo <= cp <= hi for lo, hi in self.frozen_ranges)


def charset(cfg: dict) -> CharSet:
    return CharSet(cfg)


# ---------------------------------------------------------------- 道路の読み込み（v2）
def read_roads(cfg: dict, path: str | Path | None = None, columns: list | None = None, purpose: str = "search"):
    """01 の道路 GeoParquet を config.road_use の決まりで読む。

    purpose: "search"（探索・評価・フォント化。exclude_noise の印の道を除く）
             "simple"（面白枠 04c。exclude_noise_simple だけ除く）
             "all"（何も除かない。写真に描く線など）
    road_use.use_merged が true なら、上下線を中心線へ寄せた形（geom_merged_wkb）に置き換える（"all" では置き換えない）。
    v1 形式（noise 列が無い）の parquet もそのまま読める。"""
    import geopandas as gpd
    import pyarrow.parquet as pq
    import shapely

    ru = cfg.get("road_use") or {}
    p = rpath(path or cfg["data"]["filtered_out"])
    have = set(pq.read_schema(p).names)
    want = None
    if columns is not None:
        want = [c for c in dict.fromkeys([*columns, "geometry", "noise", "geom_merged_wkb"]) if c in have]
    g = gpd.read_parquet(p, columns=want)
    if purpose != "all" and "noise" in g:
        excl = ru.get("exclude_noise_simple" if purpose == "simple" else "exclude_noise") or []
        g = g[~g["noise"].isin(excl)]
    g = g.reset_index(drop=True)
    if purpose != "all" and ru.get("use_merged", True) and "geom_merged_wkb" in g:
        w = g["geom_merged_wkb"].to_numpy()
        m = g["geom_merged_wkb"].notna().to_numpy()
        if m.any():
            geoms = np.array(g.geometry.values, dtype=object)
            geoms[m] = shapely.from_wkb(w[m])
            g = g.set_geometry(gpd.GeoSeries(geoms, crs=g.crs, index=g.index))
    return g


# ---------------------------------------------------------------- 字の型と探索の振り分け・候補の共通形式（v2）
def char_types(cfg: dict) -> dict:
    """02 の templates_meta.json から {字: {"type": A/B/C/D, "flags": [...]}}（v2 の探索字だけ）。"""
    p = rpath(cfg["templates"]["out_dir"]) / "templates_meta.json"
    if not p.exists():
        raise SystemExit(f"{rel(p)} がありません。先に 02_make_templates.py を実行してください")
    meta = json.loads(p.read_text(encoding="utf-8"))["chars"]
    return {ch: {"type": d["type"], "flags": d["flags"]} for ch, d in meta.items() if d["set"] == "v2"}


def chars_for_route(cfg: dict, route: str, chars=None) -> str:
    """config.routes で route（"04a" など）に振り分けられた字を、探索字の並び順で返す。"""
    cs = charset(cfg)
    types = char_types(cfg)
    want = {t for t, rs in (cfg.get("routes") or {}).items() if route in rs}
    pool = cs.search if chars is None else cs.order(chars)
    return "".join(ch for ch in pool if ch in types and types[ch]["type"] in want)


# 候補の共通の列（04a/04b/04c → 05）。各探索はこれに自分の列を足してよい
CAND_COLS = ["route", "char", "type", "font", "angle_deg", "frame_m", "cx", "cy", "lon", "lat", "score", "rank",
             "region", "run_id"]


def cand_path(cfg: dict, route: str, raw: bool = False) -> Path:
    """output/candidates/coarse_<route>_<region>.parquet（raw は NMS 前の生ピーク）。"""
    region = cfg["project"]["region"]
    d = rpath(cfg["search_refine"]["out_dir"])
    return d / f"coarse_{'raw_' if raw else ''}{route}_{region}.parquet"


def write_candidates(cfg: dict, df, route: str, raw: bool = False, path=None) -> Path:
    missing = [c for c in CAND_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"候補に共通の列がありません: {missing}")
    p = Path(path) if path else cand_path(cfg, route, raw)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=False)
    return p


def read_candidates(cfg: dict, routes=None):
    """search_refine.inputs（または routes）の探索の候補を 1 つの表にまとめる。ファイルが無い探索は飛ばす。"""
    import pandas as pd

    routes = routes or cfg["search_refine"].get("inputs") or ["04a"]
    frames = []
    for r in routes:
        p = cand_path(cfg, r)
        if p.exists():
            frames.append(pd.read_parquet(p))
    if not frames:
        raise SystemExit(f"候補がありません（{', '.join(rel(cand_path(cfg, r)) for r in routes)}）")
    return pd.concat(frames, ignore_index=True)


def add_region_arg(ap) -> None:
    ap.add_argument("--region", default=None, help="地方名（config.regions のキー。省略時 project.region）")


def rpath(p: str | Path) -> Path:
    """config 内の相対パスをプロジェクトルート基準の絶対パスに。"""
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


def rel(p: str | Path) -> str:
    """ログ・記録用の表示パス（プロジェクト内なら相対、外なら絶対）。"""
    p = Path(p)
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def native_path(p: str | Path) -> str:
    """C++ 拡張（libosmium 等）向けのパス。Windows では日本語を含む絶対パスを開けないため、
    カレントをプロジェクトルートに移して ASCII の相対パスを返す。"""
    p = rpath(p).resolve()
    if str(p).isascii():
        return str(p)
    os.chdir(ROOT)
    rel = os.path.relpath(p, ROOT)
    if rel.isascii():
        return rel
    raise RuntimeError(f"ASCII 以外を含むパスは C++ 拡張で開けません: {p}")


def get_logger(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    if not log.handlers:
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(message)s", "%H:%M:%S"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
    return log


class Timer:
    def __init__(self, log: logging.Logger, label: str):
        self.log, self.label = log, label

    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *exc):
        self.elapsed = time.perf_counter() - self.t0
        self.log.info(f"{self.label}: {self.elapsed:.1f}s")


def imwrite(path: str | Path, img) -> None:
    """cv2.imwrite は Windows で日本語パスに書けないため、エンコードしてから Python で書き出す。"""
    import cv2

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(path.suffix or ".png", img)
    if not ok:
        raise RuntimeError(f"画像エンコード失敗: {path}")
    buf.tofile(str(path))


RUN_ID = time.strftime("%Y%m%d-%H%M%S")


def debug_run_dir(cfg: dict, script: str) -> Path:
    """デバッグ画像の出力先。実行ごとに別フォルダにして、過去の画像を上書きしない。"""
    d = rpath(cfg["search_refine"]["debug_dir"]) / script / RUN_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def archive_failure(cfg: dict, src: str | Path, category: str, note: str = "",
                    meta: dict | None = None) -> Path:
    """面白い誤爆・失敗画像を動画素材として退避する（上書き・削除はしない）。

    output/video_assets/failures/<category>/<RUN_ID>_<元ファイル名> にコピーし、
    failures/index.jsonl に「いつ・どのスクリプト設定で・何が起きたか」を追記する。
    """
    import shutil

    src = rpath(src)
    root = rpath(cfg.get("failures", {}).get("dir", "output/video_assets/failures"))
    dst_dir = root / category
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{RUN_ID}_{src.name}"
    i = 1
    while dst.exists():
        dst = dst_dir / f"{RUN_ID}_{i}_{src.name}"
        i += 1
    shutil.copy2(src, dst)
    entry = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "run_id": RUN_ID,
        "category": category,
        "file": rel(dst),
        "source": rel(src),
        "note": note,
        "meta": meta or {},
    }
    with open(root / "index.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False, default=_json_default) + "\n")
    return dst


def video_asset(cfg: dict, topic: str, src=None, name: str | None = None, note: str = "", data=None,
                meta: dict | None = None) -> Path:
    """動画の解説素材を output/video_assets/<topic>/ に残す（上書き・削除はしない。2026-12-09 の共通ルール）。

    src（ファイル）をコピーするか、data（dict/list → JSON、pandas.DataFrame → CSV）を書く。
    同じ名前があれば RUN_ID を付けた別名にする。<topic>/manifest.json に説明・元ファイル・数字を追記する。"""
    import shutil

    root = rpath((cfg.get("video_assets") or {}).get("dir", "output/video_assets")) / topic
    root.mkdir(parents=True, exist_ok=True)
    if src is not None:
        src = rpath(src)
        name = name or src.name
    if not name:
        raise ValueError("name が要ります")
    dst = root / name
    if dst.exists():
        dst = root / f"{Path(name).stem}_{RUN_ID}{Path(name).suffix}"
        i = 1
        while dst.exists():
            dst = root / f"{Path(name).stem}_{RUN_ID}_{i}{Path(name).suffix}"
            i += 1
    if src is not None:
        shutil.copy2(src, dst)
    elif hasattr(data, "to_csv"):
        data.to_csv(dst, index=False, encoding="utf-8-sig")
    else:
        write_json(dst, data)
    man = root / "manifest.json"
    entries = json.loads(man.read_text(encoding="utf-8")) if man.exists() else []
    entries.append({"file": dst.name, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "run_id": RUN_ID,
                    "source": rel(src) if src is not None else None, "note": note, "meta": meta or {}})
    write_json(man, entries)
    return dst


def apply_overrides(cfg: dict, sets: list | None) -> dict:
    """--set a.b.c=値（値は YAML として読む）で設定を一時的に書き換える（前後比較の再現用）。"""
    for s in sets or []:
        key, val = s.split("=", 1)
        d = cfg
        ks = key.split(".")
        for k in ks[:-1]:
            d = d.setdefault(k, {})
        d[ks[-1]] = yaml.safe_load(val)
    return cfg


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=_json_default)


def _json_default(o):
    """numpy の数値・配列を JSON に書けるようにする。"""
    import numpy as np

    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    raise TypeError(f"JSON に変換できない型: {type(o).__name__}")
