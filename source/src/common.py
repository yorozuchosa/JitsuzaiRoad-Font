"""全スクリプト共通のユーティリティ（設定読み込み・パス解決・ログ）。"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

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

    return fill(cfg)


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
