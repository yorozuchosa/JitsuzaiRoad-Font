"""Phase 1: 粗探索。全タイル × 全文字 × 全回転 × 全フォントの 3値テンプレート相関を GPU で計算する。

  1. タイル（0/1 道路マスク）をぼかして「柔らかいマスク」にする（15°刻みの角度ズレを吸収）
  2. FFT でテンプレート束との相互相関を一括計算（score = 一致した正領域 − λ × 余計な道路）
  3. 文字ごとに (フォント, 回転) の最大値マップ → 局所最大（NMS）→ タイル内上位 k 件
  4. 全タイル・全縮尺を通した文字ごとの NMS で上位 topk_per_char 件を残す
  5. 誤爆らしいもの（別文字の集中・市街地の上位独占）を failures/auto_suspects に自動退避

λ（background_penalty）はテンプレートの 3値ゾーンから実行時に組み直すので、
  --background-penalty 0 で失敗例A（市街地誤爆）をそのまま再現できる。
"""
from __future__ import annotations

import argparse
import io
import math
import shutil

import cv2
import numpy as np
import pandas as pd
import pyproj
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw, ImageFont
from scipy.spatial import cKDTree
from tqdm import tqdm

from common import (ROOT, RUN_ID, Timer, add_region_arg, archive_failure, debug_run_dir, get_logger, imwrite, load_config,
                    rpath, write_json)

log = get_logger("04_coarse")


# ---------------------------------------------------------------- テンプレート
def load_banks(cfg, lam: float, chars_sel: str):
    tcfg = cfg["templates"]
    tdir = rpath(tcfg["out_dir"])
    zones, fonts = [], []
    chars = angles = None
    for fp in tcfg["fonts"]:
        stem = rpath(fp).stem
        d = np.load(tdir / f"{stem}.npz")
        c, a = "".join(d["chars"].tolist()), d["angles"]
        if chars is None:
            chars, angles = c, a
        elif c != chars or not np.array_equal(a, angles):
            raise ValueError("フォント間でテンプレートの文字・角度が揃っていません。02 を再実行してください")
        zones.append(d["coarse_zone"])
        fonts.append(stem)
    Z = np.stack(zones, 1)                                   # (C, F, A, s, s)
    idx = [chars.index(ch) for ch in chars_sel]
    Z = Z[idx]
    pos, neg = (Z == 1), (Z == -1)
    npos = pos.sum((-1, -2), keepdims=True).clip(min=1)
    if tcfg.get("negative_norm", "per_pixel") == "per_pixel":
        W = pos / npos - lam * neg / npos
    else:
        W = pos / npos - lam * neg / neg.sum((-1, -2), keepdims=True).clip(min=1)
    C, Fn, A, s, _ = Z.shape
    return W.reshape(C, Fn * A, s, s).astype(np.float32), Z, fonts, angles


# ---------------------------------------------------------------- 画像入出力
def read_mask(path) -> np.ndarray:
    return (cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE) > 0).astype(np.float32)


def soften(m: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0:
        return m
    return np.clip(cv2.GaussianBlur(m, (0, 0), sigma) * math.sqrt(2 * math.pi) * sigma, 0, 1)


# ---------------------------------------------------------------- 1 タイルの探索
@torch.no_grad()
def kernel_fft(Wt: torch.Tensor, B: int) -> torch.Tensor:
    """カーネルを B×B にゼロ埋めした FFT を一度だけ計算（全タイルで共有）。"""
    C, K, s, _ = Wt.shape
    # 相関なので共役を取っておく（遅延共役のままだと乗算が遅い）
    return torch.fft.rfft2(Wt.reshape(-1, s, s), s=(B, B)).conj().resolve_conj().reshape(C, K, B, B // 2 + 1)


@torch.no_grad()
def search_tile(m: np.ndarray, soft: np.ndarray, Kf: torch.Tensor, s: int, cpb: int, thr: float,
                nms_px: int, topk: int, min_block_px: int, dev, mem_budget=0.6e9):
    """タイルを B×B ブロック（重なり s-1）に分け、道路のあるブロックだけ FFT 相関を計算する。"""
    C, K, B, _ = Kf.shape
    H, Wd = soft.shape
    Hv, Wv = H - s + 1, Wd - s + 1
    step = B - s + 1
    ny, nx = math.ceil(Hv / step), math.ceil(Wv / step)
    PH, PW = ny * step + s - 1, nx * step + s - 1
    softp = np.zeros((PH, PW), np.float32)
    softp[:H, :Wd] = soft
    integ = cv2.integral(m)

    blocks, pos = [], []
    for by in range(ny):
        for bx in range(nx):
            y0, x0 = by * step, bx * step
            y1, x1 = min(y0 + B, H), min(x0 + B, Wd)
            if y0 >= H or x0 >= Wd:
                continue
            n = integ[y1, x1] - integ[y0, x1] - integ[y1, x0] + integ[y0, x0]
            if n >= min_block_px:
                blocks.append(softp[y0:y0 + B, x0:x0 + B])
                pos.append((y0, x0))
    if not blocks:
        return []
    Xb = torch.fft.rfft2(torch.from_numpy(np.stack(blocks)).to(dev))      # (nb, B, B/2+1)
    nb = len(blocks)
    ksz = 2 * nms_px + 1
    out = []
    for b in range(0, C, cpb):
        Kb = Kf[b:b + cpb]
        cb = Kb.shape[0]
        val = torch.full((cb, ny * step, nx * step), -1e9, device=dev)
        arg = torch.zeros((cb, ny * step, nx * step), dtype=torch.long, device=dev)
        chunk = max(1, int(mem_budget // (cb * K * B * B * 4)))
        for c0 in range(0, nb, chunk):
            Y = torch.fft.irfft2(Xb[c0:c0 + chunk, None, None] * Kb[None], s=(B, B))[..., :step, :step]
            v, a = Y.max(2)                                                    # (n, cb, step, step)
            del Y
            for j, (y0, x0) in enumerate(pos[c0:c0 + chunk]):
                val[:, y0:y0 + step, x0:x0 + step] = v[j]
                arg[:, y0:y0 + step, x0:x0 + step] = a[j]
        val, arg = val[:, :Hv, :Wv], arg[:, :Hv, :Wv]
        pooled = F.max_pool2d(val[:, None], ksz, 1, nms_px)[:, 0]
        v = torch.where((val == pooled) & (val >= thr), val, torch.full_like(val, -1e9)).flatten(1)
        tv, ti = v.topk(topk, dim=1)
        ka = arg.reshape(cb, -1).gather(1, ti)
        for j in range(cb):
            for score, flat, k in zip(tv[j].tolist(), ti[j].tolist(), ka[j].tolist()):
                if score < thr:
                    break
                out.append((b + j, score, flat // Wv, flat % Wv, k))
    return out


# ---------------------------------------------------------------- 後処理
def global_nms(df: pd.DataFrame, frac: float, keep_n: int) -> pd.DataFrame:
    keep_idx = []
    for _, g in df.sort_values("score", ascending=False).groupby("char", sort=False):
        kx, ky, kf = [], [], []
        for i, x, y, f in zip(g.index, g["cx"].to_numpy(), g["cy"].to_numpy(), g["frame_m"].to_numpy()):
            if kx:
                ax, ay, af = np.asarray(kx), np.asarray(ky), np.asarray(kf)
                r = frac * np.maximum(af, f)
                if np.any((ax - x) ** 2 + (ay - y) ** 2 < r * r):
                    continue
            kx.append(x); ky.append(y); kf.append(f); keep_idx.append(i)
            if len(kx) >= keep_n:
                break
    out = df.loc[keep_idx].copy()
    out["rank"] = out.groupby("char")["score"].rank(ascending=False, method="first").astype(int)
    return out.sort_values(["char", "rank"])


def find_hotspots(df: pd.DataFrame, radius: float, min_chars: int, top_per_char: int):
    top = df[df["rank"] <= top_per_char].reset_index(drop=True)
    if top.empty:
        return []
    tree = cKDTree(top[["cx", "cy"]].to_numpy())
    spots, used = [], np.zeros(len(top), bool)
    order = np.argsort(-top["score"].to_numpy())
    for i in order:
        if used[i]:
            continue
        nb = tree.query_ball_point(top.loc[i, ["cx", "cy"]].to_numpy(), radius)
        chars = set(top.loc[nb, "char"])
        if len(chars) >= min_chars:
            used[nb] = True
            spots.append(top.loc[nb].sort_values("score", ascending=False))
    return spots


# ---------------------------------------------------------------- 可視化
class Viewer:
    """候補の周辺を切り出し、テンプレート正領域を重ねた画像を作る。"""

    def __init__(self, tiles_root, Z, angles, fonts, font_bytes, scale=3):
        self.root, self.Z, self.angles, self.fonts, self.k = tiles_root, Z, angles, fonts, scale
        self.cache = {}
        self.font_bytes = font_bytes

    def mask(self, frame_label, tile):
        key = (frame_label, tile)
        if key not in self.cache:
            if len(self.cache) > 64:
                self.cache.clear()
            self.cache[key] = read_mask(self.root / frame_label / tile)
        return self.cache[key]

    def crop(self, row, ci) -> np.ndarray:
        s = self.Z.shape[-1]
        m = self.mask(f"{int(row.frame_m)}m", row.tile)
        pad = s // 2
        mp = np.pad(m, pad)
        win = mp[row.ty:row.ty + 2 * s, row.tx:row.tx + 2 * s]     # 枠の周囲 s/2 ずつ余白
        k = self.k
        img = np.full(win.shape + (3,), 22, np.uint8)
        img[win > 0] = (235, 235, 235)
        img = cv2.resize(img, (2 * s * k, 2 * s * k), interpolation=cv2.INTER_NEAREST)
        fi = self.fonts.index(row.font)
        ai = int(np.where(np.isclose(self.angles, row.angle_deg))[0][0])
        z = cv2.resize((self.Z[ci, fi, ai] == 1).astype(np.uint8), (s * k, s * k),
                       interpolation=cv2.INTER_NEAREST).astype(bool)
        sub = img[pad * k:pad * k + s * k, pad * k:pad * k + s * k]
        sub[z] = (0.45 * sub[z] + 0.55 * np.array((80, 200, 60))).astype(np.uint8)
        cv2.rectangle(img, (pad * k, pad * k), (pad * k + s * k - 1, pad * k + s * k - 1), (0, 140, 255), 1)
        return img

    def caption(self, img: np.ndarray, lines: list[str], size=15) -> np.ndarray:
        pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        h = (size + 4) * len(lines) + 6
        out = Image.new("RGB", (pil.width, pil.height + h), (255, 255, 255))
        out.paste(pil, (0, 0))
        d = ImageDraw.Draw(out)
        f = ImageFont.truetype(io.BytesIO(self.font_bytes), size)
        for i, t in enumerate(lines):
            d.text((4, pil.height + 3 + i * (size + 4)), t, font=f, fill=(20, 20, 20))
        return cv2.cvtColor(np.asarray(out), cv2.COLOR_RGB2BGR)


def grid(cells: list[np.ndarray], cols: int) -> np.ndarray:
    h = max(c.shape[0] for c in cells)
    w = max(c.shape[1] for c in cells)
    rows = (len(cells) + cols - 1) // cols
    sheet = np.full((rows * (h + 6), cols * (w + 6), 3), 255, np.uint8)
    for i, c in enumerate(cells):
        r, q = divmod(i, cols)
        sheet[r * (h + 6):r * (h + 6) + c.shape[0], q * (w + 6):q * (w + 6) + c.shape[1]] = c
    return sheet


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    add_region_arg(ap)
    ap.add_argument("--chars", default=None, help="対象文字（省略時 chars.base 全46文字）")
    ap.add_argument("--mvp", action="store_true", help="chars.mvp_subset の文字だけで実行")
    ap.add_argument("--frames", default=None, help="カンマ区切りの枠幅 m（省略時 config 全部）")
    ap.add_argument("--max-tiles", type=int, default=None, help="各縮尺の先頭 N タイルだけ（速度確認用）")
    ap.add_argument("--background-penalty", type=float, default=None, help="λ の上書き（0 で失敗例A 再現）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--report-only", action="store_true",
                    help="探索せず、保存済みの候補から一覧画像と誤爆の退避だけやり直す")
    args = ap.parse_args()

    cfg = load_config(args.config, args.region)
    scfg, rcfg = cfg["search_coarse"], cfg["raster"]
    chars = args.chars or (cfg["chars"]["mvp_subset"] if args.mvp else cfg["chars"]["base"])
    lam = cfg["templates"]["background_penalty"] if args.background_penalty is None else args.background_penalty
    frames = [float(f) for f in args.frames.split(",")] if args.frames else rcfg["frame_widths_m"]
    tiles_root = rpath(cfg["data"]["tiles_dir"]) / rpath(cfg["data"]["filtered_out"]).stem
    out = rpath(args.out or scfg["output"])
    dbg = debug_run_dir(cfg, "04_search_coarse")
    shutil.copy2(rpath(args.config) if args.config else ROOT / "config.yaml", dbg / "config_used.yaml")

    if args.report_only:
        df = pd.read_parquet(out)
        lam = float(df["background_penalty"].iloc[0])
        chars = "".join(ch for ch in chars if ch in set(df["char"]))
        _, Z, fonts, angles = load_banks(cfg, lam, chars)
        log.info(f"report-only: {out.relative_to(ROOT)}  ({len(df):,} candidates, λ={lam})")
    else:
        df, Z, fonts, angles = run_search(args, cfg, chars, lam, frames, tiles_root, out)
        if df is None:
            return
    report(cfg, df, chars, Z, fonts, angles, lam, tiles_root, dbg)


def run_search(args, cfg, chars, lam, frames, tiles_root, out):
    scfg, rcfg = cfg["search_coarse"], cfg["raster"]
    dev = torch.device(scfg.get("device", "cuda") if torch.cuda.is_available() else "cpu")
    W, Z, fonts, angles = load_banks(cfg, lam, chars)
    Wt = torch.from_numpy(W).to(dev)
    s = W.shape[-1]
    Kf = kernel_fft(Wt, scfg["block_px"])
    del Wt
    A = len(angles)
    nms_px = max(1, int(round(scfg["nms_radius_frac"] * s)))
    log.info(f"device={dev}  chars={len(chars)}  fonts={fonts}  angles={A}  kernels={W.shape[0] * W.shape[1]}  λ={lam}")

    rows = []
    t_all = Timer(log, "coarse search total").__enter__()
    for fm in frames:
        label = f"{int(fm)}m"
        index = __import__("json").load(open(tiles_root / label / "index.json", encoding="utf-8"))
        tiles = index["tiles"][:args.max_tiles] if args.max_tiles else index["tiles"]
        mpp = index["mpp"]
        with Timer(log, f"frame {label} ({len(tiles)} tiles)"):
            for t in tqdm(tiles, desc=label, ncols=90, mininterval=5):
                m = read_mask(tiles_root / label / t["file"])
                integ = cv2.integral(m)
                hits = search_tile(m, soften(m, rcfg["coarse_blur_sigma_px"]), Kf, s, scfg["chars_per_batch"],
                                   scfg["peak_threshold"], nms_px, scfg["topk_per_tile_per_char"],
                                   scfg["min_block_road_px"], dev)
                for ci, score, y, x, k in hits:
                    dens = (integ[y + s, x + s] - integ[y, x + s] - integ[y + s, x] + integ[y, x]) / (s * s)
                    rows.append((chars[ci], fonts[k // A], float(angles[k % A]), fm, mpp, t["file"],
                                 x, y, index["origin_x"] + (t["x_px"] + x + s / 2) * mpp,
                                 index["origin_y"] - (t["y_px"] + y + s / 2) * mpp, score, float(dens)))
    t_all.__exit__()

    df = pd.DataFrame(rows, columns=["char", "font", "angle_deg", "frame_m", "mpp", "tile", "tx", "ty",
                                     "cx", "cy", "score", "density"])
    log.info(f"raw peaks: {len(df):,}")
    if df.empty:
        log.warning("候補なし。peak_threshold を下げてください")
        return None, None, None, None
    df = global_nms(df, scfg["nms_radius_frac"], scfg["topk_per_char"])
    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)
    df["lon"], df["lat"] = inv.transform(df["cx"].to_numpy(), df["cy"].to_numpy())
    df["background_penalty"] = lam
    df["run_id"] = RUN_ID
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    log.info(f"wrote {out.relative_to(ROOT)}  ({len(df):,} candidates)")
    return df, Z, fonts, angles


def report(cfg, df, chars, Z, fonts, angles, lam, tiles_root, dbg):
    scfg = cfg["search_coarse"]

    # ---- 可視化
    font_bytes = rpath(cfg["templates"]["fonts"][0]).read_bytes()
    view = Viewer(tiles_root, Z, angles, fonts, font_bytes)
    summary = {}
    for ci, ch in enumerate(chars):
        g = df[df["char"] == ch].head(scfg["gallery_topn"])
        if g.empty:
            continue
        cells = [view.caption(view.crop(r, ci), [f"#{r.rank} {r.score:.3f}  {int(r.frame_m)}m  {r.angle_deg:+.0f}°",
                                                  f"{r.lat:.4f}, {r.lon:.4f}  密度{r.density:.2f}"])
                 for r in g.itertuples()]
        imwrite(dbg / f"gallery_{ci:02d}_{ch}.png", grid(cells, 4))
        top = g.iloc[0]
        summary[ch] = {"top_score": round(float(top.score), 3), "frame_m": top.frame_m, "angle": top.angle_deg,
                       "lat": round(float(top.lat), 5), "lon": round(float(top.lon), 5),
                       "n_candidates": int((df["char"] == ch).sum())}
    write_json(dbg / "summary.json", summary)

    # ---- 誤爆の自動退避
    if cfg.get("failures", {}).get("auto_archive", True):
        n_arch = 0
        tag = "city_noise" if lam == 0 else "auto_suspects"
        for hi, spot in enumerate(find_hotspots(df, scfg["hotspot_radius_m"], scfg["hotspot_min_chars"],
                                                scfg["hotspot_top_per_char"])[:5]):
            spot = spot.drop_duplicates("char").head(8)
            cells = [view.caption(view.crop(r, chars.index(r.char)), [f"「{r.char}」 #{r.rank} {r.score:.3f}",
                                                                       f"{int(r.frame_m)}m {r.angle_deg:+.0f}°"])
                     for r in spot.itertuples()]
            p = dbg / f"hotspot_{hi}.png"
            imwrite(p, grid(cells, 4))
            archive_failure(cfg, p, tag, f"{len(spot)}文字の上位候補が半径{scfg['hotspot_radius_m']}m に集中: "
                            + "".join(spot["char"]),
                            {"script": "04_search_coarse", "lat": float(spot.lat.mean()), "lon": float(spot.lon.mean()),
                             "chars": "".join(spot["char"]), "background_penalty": lam})
            n_arch += 1
        dense = df[(df["rank"] <= 3) & (df["density"] >= scfg["dense_flag"])]
        if len(dense):
            cells = [view.caption(view.crop(r, chars.index(r.char)), [f"「{r.char}」 #{r.rank} {r.score:.3f}",
                                                                       f"密度{r.density:.2f} {int(r.frame_m)}m"])
                     for r in dense.head(16).itertuples()]
            p = dbg / "dense_top3.png"
            imwrite(p, grid(cells, 4))
            archive_failure(cfg, p, tag, f"道路密度{scfg['dense_flag']}以上の場所が上位3位に {len(dense)} 件",
                            {"script": "04_search_coarse", "chars": "".join(dense["char"]),
                             "background_penalty": lam})
            n_arch += 1
        log.info(f"auto-archived {n_arch} suspect image(s) → failures/{tag}/")
    log.info(f"debug: {dbg.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
