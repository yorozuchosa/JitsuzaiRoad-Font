"""Phase 1（v2 の 04a）: 粗探索。全タイル × 線型・部品・輪の字 × 回転の 3 値テンプレート相関を GPU で計算する。

  1. タイル（0/1 道路マスク）をぼかして「柔らかいマスク」にする（15°刻みの角度ズレを吸収）
  2. FFT でテンプレート束との相互相関を一括計算（score = 一致した正領域 − λ × 余計な道路）
  3. v2: 文脈（枠の外側の道路の様子、context.py）を同じタイルから計算し、
         粗スコア = 相関 − μ × max(0, grid − g0) × min(ring_lines, cap)   で住宅街の格子からの切り抜きを下げる
  4. 文字ごとに回転の最大値マップ → 局所最大（NMS）→ タイル内上位 k 件（タイルの「芯」の中だけ）
     → NMS 前の生ピークとして保存（05 の一意性の指標用）
  5. 全タイル・全縮尺を通した文字ごとの NMS で上位 topk_per_char 件を残す
  6. 誤爆らしいもの（別文字の集中・市街地の上位独占）を failures/auto_suspects に自動退避

v2 で変えた点
  - 探す字は config.routes で 04a に振り分けられた型（A 線型・B 離れた部品・C 輪）。D は 04c（P5）
  - 型ごとの枠幅（search_coarse.frames_by_type。C は 3・5・8 km まで）
  - 粗探索は 1 書体（search_coarse.fonts）。対称な字は重複する角度のカーネルを省く
  - 候補は common.CAND_COLS の共通形式で output/candidates/coarse_04a_<地方>.parquet に書く

λ（background_penalty）はテンプレートの 3値ゾーンから実行時に組み直すので、
  --background-penalty 0 で失敗例A（市街地誤爆）をそのまま再現できる。--mu 0 で文脈の減点なし（v1 相当）。
"""
from __future__ import annotations

import argparse
import io
import json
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

import context as ctx
from common import (CAND_COLS, ROOT, RUN_ID, Timer, add_region_arg, archive_failure, cand_path, char_types, charset,
                    chars_for_route, debug_run_dir, get_logger, imwrite, load_config, read_roads, rel, rpath,
                    write_candidates, write_json)

log = get_logger("04_coarse")


# ---------------------------------------------------------------- テンプレート
def load_banks(cfg, lam: float, chars_sel: str, font_idx, sym_skip: bool):
    """選んだ書体の 3 値ゾーンからカーネルを組み直す。

    戻り値: kernels {字: (重み (k, s, s), [(書体番号, 角度番号)])}, Z (C, F, A, s, s) 表示用, 書体名, 角度"""
    tcfg = cfg["templates"]
    tdir = rpath(tcfg["out_dir"])
    zones, uniq, fonts = [], [], []
    chars = angles = None
    for fi in font_idx:
        stem = rpath(tcfg["fonts"][fi]).stem
        d = np.load(tdir / f"{stem}.npz")
        c, a = "".join(d["chars"].tolist()), d["angles"]
        if chars is None:
            chars, angles = c, a
        elif c != chars or not np.array_equal(a, angles):
            raise ValueError("書体間でテンプレートの文字・角度が揃っていません。02 を再実行してください")
        zones.append(d["coarse_zone"])
        uniq.append(d["angle_unique"] if sym_skip else np.ones(d["coarse_zone"].shape[:2], bool))
        fonts.append(stem)
    missing = [ch for ch in chars_sel if ch not in chars]
    if missing:
        raise ValueError(f"テンプレートに無い字: {''.join(missing)}（02 を再実行してください）")
    idx = [chars.index(ch) for ch in chars_sel]
    Z = np.stack(zones, 1)[idx]                                   # (C, F, A, s, s)
    U = np.stack(uniq, 1)[idx]                                    # (C, F, A)
    pos, neg = (Z == 1), (Z == -1)
    npos = pos.sum((-1, -2), keepdims=True).clip(min=1)
    if tcfg.get("negative_norm", "per_pixel") == "per_pixel":
        W = pos / npos - lam * neg / npos
    else:
        W = pos / npos - lam * neg / neg.sum((-1, -2), keepdims=True).clip(min=1)
    kernels = {}
    for ci, ch in enumerate(chars_sel):
        fa = [(f, a) for f in range(Z.shape[1]) for a in range(Z.shape[2]) if U[ci, f, a]]
        kernels[ch] = (np.stack([W[ci, f, a] for f, a in fa]).astype(np.float32), fa)
    return kernels, Z, fonts, angles


def build_groups(kernels: dict, chars: str, all_chars: str, kpb: int, B: int, dev):
    """字をまとめて 1 回の FFT に載せる組にする（カーネル数 kpb 以下）。

    各組: (カーネル FFT (k, B, B/2+1), [(字番号, k0, k1)], カーネル → (書体, 角度) の表)"""
    groups, cur, n = [], [], 0
    for ch in chars:
        k = len(kernels[ch][1])
        if cur and n + k > kpb:
            groups.append(cur)
            cur, n = [], 0
        cur.append(ch)
        n += k
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        Ws, segs, fa, k0 = [], [], [], 0
        for ch in g:
            w, f = kernels[ch]
            Ws.append(w)
            segs.append((all_chars.index(ch), k0, k0 + len(w)))
            fa += f
            k0 += len(w)
        Wt = torch.from_numpy(np.concatenate(Ws)).to(dev)
        out.append((kernel_fft(Wt, B), segs, fa))
        del Wt
    return out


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
    """カーネル (k, s, s) を B×B にゼロ埋めした FFT を一度だけ計算（全タイルで共有）。"""
    # 相関なので共役を取っておく（遅延共役のままだと乗算が遅い）
    return torch.fft.rfft2(Wt, s=(B, B)).conj().resolve_conj()


@torch.no_grad()
def search_tile(m: np.ndarray, soft: np.ndarray, groups, s: int, thr: float, nms_px: int, topk: int,
                min_block_px: int, dev, pen=None, core=None, mem_budget=0.6e9):
    """タイルを B×B ブロック（重なり s-1）に分け、道路のあるブロックだけ FFT 相関を計算する。

    pen: 枠の左上の位置ごとの文脈の減点 (Hv, Wv)。core: 候補を残してよい位置 (Hv, Wv) bool。
    戻り値: [(字番号, 粗スコア, 相関, y, x, カーネル番号（組の中）, 組番号)]"""
    B = groups[0][0].shape[-2]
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
    pen_t = torch.from_numpy(np.ascontiguousarray(pen)).to(dev) if pen is not None else None
    core_t = torch.from_numpy(np.ascontiguousarray(core)).to(dev) if core is not None else None
    ksz = 2 * nms_px + 1
    out = []
    for gi, (Kf, segs, _) in enumerate(groups):
        K = Kf.shape[0]
        nc = len(segs)
        val = torch.full((nc, ny * step, nx * step), -1e9, device=dev)
        arg = torch.zeros((nc, ny * step, nx * step), dtype=torch.long, device=dev)
        chunk = max(1, int(mem_budget // (K * B * B * 4)))
        for c0 in range(0, nb, chunk):
            Y = torch.fft.irfft2(Xb[c0:c0 + chunk, None] * Kf[None], s=(B, B))[..., :step, :step]  # (n, K, st, st)
            vs, as_ = [], []
            for _, k0, k1 in segs:
                v, a = Y[:, k0:k1].max(1)
                vs.append(v)
                as_.append(a + k0)
            V, A = torch.stack(vs, 1), torch.stack(as_, 1)                     # (n, nc, st, st)
            del Y
            for j, (y0, x0) in enumerate(pos[c0:c0 + chunk]):
                val[:, y0:y0 + step, x0:x0 + step] = V[j]
                arg[:, y0:y0 + step, x0:x0 + step] = A[j]
        corr, arg = val[:, :Hv, :Wv], arg[:, :Hv, :Wv]
        sc = corr - pen_t if pen_t is not None else corr
        if core_t is not None:
            sc = torch.where(core_t, sc, torch.full_like(sc, -1e9))
        pooled = F.max_pool2d(sc[:, None], ksz, 1, nms_px)[:, 0]
        v = torch.where((sc == pooled) & (sc >= thr), sc, torch.full_like(sc, -1e9)).flatten(1)
        tv, ti = v.topk(min(topk, v.shape[1]), dim=1)
        ka = arg.reshape(nc, -1).gather(1, ti)
        cv = corr.reshape(nc, -1).gather(1, ti)
        for j in range(nc):
            for score, c_, flat, k in zip(tv[j].tolist(), cv[j].tolist(), ti[j].tolist(), ka[j].tolist()):
                if score < thr:
                    break
                out.append((segs[j][0], score, c_, flat // Wv, flat % Wv, k, gi))
    return out


def tile_core(t: dict, have: set, tile: int, ov: int, s: int):
    """隣のタイルがある辺は、重なりの帯の半分より内側（芯）だけに候補を残す。枠の左上の位置で返す。"""
    r, c = t["row"], t["col"]
    lo_x = ov / 2 if (r, c - 1) in have else -1e9
    hi_x = tile - ov / 2 if (r, c + 1) in have else 1e9
    lo_y = ov / 2 if (r - 1, c) in have else -1e9
    hi_y = tile - ov / 2 if (r + 1, c) in have else 1e9
    Hv = tile - s + 1
    cx = np.arange(Hv) + s / 2
    okx = (cx >= lo_x) & (cx < hi_x)
    oky = (cx >= lo_y) & (cx < hi_y)
    return oky[:, None] & okx[None, :]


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
    ap.add_argument("--chars", default=None, help="対象文字（省略時 routes で 04a に振り分けられた全字）")
    ap.add_argument("--mvp", action="store_true", help="chars.mvp_subset の文字だけで実行（04a の型のもの）")
    ap.add_argument("--frames", default=None, help="カンマ区切りの枠幅 m（省略時 型ごとの frames_by_type）")
    ap.add_argument("--max-tiles", type=int, default=None, help="各縮尺の先頭 N タイルだけ（速度確認用）")
    ap.add_argument("--background-penalty", type=float, default=None, help="λ の上書き（0 で失敗例A 再現）")
    ap.add_argument("--mu", type=float, default=None, help="文脈の減点 μ の上書き（0 で減点なし＝v1 相当）")
    ap.add_argument("--fonts", default=None, help="書体番号（カンマ区切り。v1 相当の比較は 0,1）")
    ap.add_argument("--no-sym-skip", action="store_true", help="対称な字の角度も省かない（速度比較用）")
    ap.add_argument("--out", default=None, help="候補の出力先（生ピークは同じフォルダの raw_<名前>）")
    ap.add_argument("--report-only", action="store_true",
                    help="探索せず、保存済みの候補から一覧画像と誤爆の退避だけやり直す")
    ap.add_argument("--compare-with", default=None, help="別の実行の候補（例 --mu 0）と上位を並べた比較画像を作る")
    args = ap.parse_args()

    cfg = load_config(args.config, args.region)
    scfg, rcfg = cfg["search_coarse"], cfg["raster"]
    cs = charset(cfg)
    pool = args.chars or (cs.mvp if args.mvp else None)
    chars = chars_for_route(cfg, "04a", pool)
    if pool:
        skipped = "".join(c for c in cs.order(pool) if c not in chars)
        if skipped:
            log.info(f"04a の型ではないので飛ばす字: {skipped}（routes を参照）")
    lam = cfg["templates"]["background_penalty"] if args.background_penalty is None else args.background_penalty
    if args.mu is not None:
        cfg["context"]["mu"] = args.mu
    font_idx = [int(x) for x in args.fonts.split(",")] if args.fonts else list(scfg.get("fonts", [0]))
    sym_skip = scfg.get("symmetry_skip", True) and not args.no_sym_skip
    tiles_root = rpath(cfg["data"]["tiles_dir"]) / rpath(cfg["data"]["filtered_out"]).stem
    out = rpath(args.out) if args.out else cand_path(cfg, "04a")
    raw_out = out.with_name("raw_" + out.name) if args.out else cand_path(cfg, "04a", raw=True)
    dbg = debug_run_dir(cfg, "04_search_coarse")
    shutil.copy2(rpath(args.config) if args.config else ROOT / "config.yaml", dbg / "config_used.yaml")

    if args.report_only:
        df = pd.read_parquet(out)
        lam = float(df["background_penalty"].iloc[0])
        chars = "".join(ch for ch in chars if ch in set(df["char"]))
        _, Z, fonts, angles = load_banks(cfg, lam, chars, font_idx, sym_skip)
        log.info(f"report-only: {rel(out)}  ({len(df):,} candidates, λ={lam})")
    else:
        df, Z, fonts, angles = run_search(args, cfg, chars, lam, font_idx, sym_skip, tiles_root, out, raw_out, dbg)
        if df is None:
            return
    report(cfg, df, chars, Z, fonts, angles, lam, tiles_root, dbg)
    if args.compare_with:
        compare(cfg, df, pd.read_parquet(rpath(args.compare_with)), chars, Z, fonts, angles, tiles_root, dbg)


def frames_for(cfg, args, chars: str) -> dict:
    """枠幅 → その枠で探す字。"""
    types = char_types(cfg)
    fbt = cfg["search_coarse"]["frames_by_type"]
    allf = [float(f) for f in args.frames.split(",")] if args.frames else cfg["raster"]["frame_widths_m"]
    out = {}
    for fm in allf:
        cs_ = "".join(ch for ch in chars if fm in [float(x) for x in fbt[types[ch]["type"]]])
        if cs_:
            out[fm] = cs_
    return out


def run_search(args, cfg, chars, lam, font_idx, sym_skip, tiles_root, out, raw_out, dbg):
    scfg, rcfg, ccfg = cfg["search_coarse"], cfg["raster"], cfg["context"]
    dev = torch.device(scfg.get("device", "cuda") if torch.cuda.is_available() else "cpu")
    kernels, Z, fonts, angles = load_banks(cfg, lam, chars, font_idx, sym_skip)
    s = Z.shape[-1]
    A = len(angles)
    nms_px = max(1, int(round(scfg["nms_radius_frac"] * s)))
    types = char_types(cfg)
    n_k = sum(len(v[1]) for v in kernels.values())
    log.info(f"device={dev}  chars={len(chars)} ({chars})  fonts={fonts}  kernels={n_k} "
             f"(全角度なら {len(chars) * len(fonts) * A})  λ={lam}  μ={ccfg['mu']}  g0={ccfg['g0']}")
    use_ctx = True
    with Timer(log, "load roads for context"):
        field = ctx.SegmentField(read_roads(cfg, columns=[]))
        jz = np.load(tiles_root / "junctions.npz")
        jX, jY = jz["x"], jz["y"]
    plan = frames_for(cfg, args, chars)
    raw_k = max(scfg["raw_topk_per_tile_per_char"], scfg["topk_per_tile_per_char"])
    rows, timing = [], {}
    gcache = {}
    t_all = Timer(log, "coarse search total").__enter__()
    for fm, fchars in plan.items():
        label = f"{int(fm)}m"
        index = json.load(open(tiles_root / label / "index.json", encoding="utf-8"))
        tiles = index["tiles"][:args.max_tiles] if args.max_tiles else index["tiles"]
        have = {(t["row"], t["col"]) for t in index["tiles"]}
        mpp, T, ov = index["mpp"], index["tile_px"], index["overlap_px"]
        if fchars not in gcache:
            gcache.clear()
            gcache[fchars] = build_groups(kernels, fchars, chars, scfg["kernels_per_batch"], scfg["block_px"], dev)
        groups = gcache[fchars]
        with Timer(log, f"frame {label} ({len(tiles)} tiles, {len(fchars)} chars)") as tm:
            for t in tqdm(tiles, desc=label, ncols=90, mininterval=5):
                m = read_mask(tiles_root / label / t["file"])
                jx = (jX - index["origin_x"]) / mpp - t["x_px"]
                jy = (index["origin_y"] - jY) / mpp - t["y_px"]
                orient = field.rasters(index["origin_x"], index["origin_y"], mpp, t["x_px"], t["y_px"], *m.shape)
                cm = ctx.context_maps(m, ctx.junction_raster(jx, jy, m.shape), orient, s, mpp, ccfg)
                h = s // 2
                Hv, Wv = m.shape[0] - s + 1, m.shape[1] - s + 1
                pen = cm["penalty"][h:h + Hv, h:h + Wv] if ccfg["mu"] > 0 else None
                core = tile_core(t, have, T, ov, s)
                hits = search_tile(m, soften(m, rcfg["coarse_blur_sigma_px"]), groups, s, scfg["peak_threshold"],
                                   nms_px, raw_k, scfg["min_block_road_px"], dev, pen=pen, core=core)
                for ci, score, corr, y, x, k, gi in hits:
                    f, a = groups[gi][2][k]
                    cy_, cx_ = y + h, x + h
                    ch = chars[ci]
                    rows.append((ch, types[ch]["type"], fonts[f], float(angles[a]), fm, mpp, t["file"], x, y,
                                 index["origin_x"] + (t["x_px"] + x + s / 2) * mpp,
                                 index["origin_y"] - (t["y_px"] + y + s / 2) * mpp, score, corr,
                                 *(float(ctx.at(cm, k, cy_, cx_)) for k in
                                   ("penalty", "dens_in", "dens_ring", "ring_lines", "grid", "junc_km2"))))
        timing[label] = {"seconds": round(tm.elapsed, 1), "tiles": len(tiles), "chars": len(fchars)}
    t_all.__exit__()

    df = pd.DataFrame(rows, columns=["char", "type", "font", "angle_deg", "frame_m", "mpp", "tile", "tx", "ty",
                                     "cx", "cy", "score", "corr", "ctx_penalty", "density", "dens_ring", "ring_lines", "grid",
                                     "junc_km2"])
    log.info(f"raw peaks: {len(df):,}")
    write_json(dbg / "timing.json", {"total_s": round(t_all.elapsed, 1), "frames": timing, "kernels": n_k,
                                     "fonts": fonts, "sym_skip": sym_skip, "chars": chars})
    if df.empty:
        log.warning("候補なし。peak_threshold を下げてください")
        return None, None, None, None
    inv = pyproj.Transformer.from_crs(cfg["data"]["crs"], "EPSG:4326", always_xy=True)
    common = {"route": "04a", "background_penalty": lam, "mu": float(ccfg["mu"]), "region": cfg["project"]["region"],
              "run_id": RUN_ID}
    raw = df.assign(**common, rank=0)
    raw["lon"], raw["lat"] = inv.transform(raw["cx"].to_numpy(), raw["cy"].to_numpy())
    p = write_candidates(cfg, raw, "04a", raw=True, path=raw_out)
    log.info(f"wrote {rel(p)}  (raw {len(raw):,})")
    df = global_nms(df, scfg["nms_radius_frac"], scfg["topk_per_char"])
    df["lon"], df["lat"] = inv.transform(df["cx"].to_numpy(), df["cy"].to_numpy())
    df = df.assign(**common)
    p = write_candidates(cfg, df, "04a", path=out)
    log.info(f"wrote {rel(p)}  ({len(df):,} candidates)")
    return df, Z, fonts, angles


def is_urban(df: pd.DataFrame, ccfg: dict) -> pd.Series:
    return (df["ring_lines"] >= ccfg["urban_ring_lines"]) & (df["grid"] >= ccfg["urban_grid"])


def report(cfg, df, chars, Z, fonts, angles, lam, tiles_root, dbg):
    scfg, ccfg = cfg["search_coarse"], cfg["context"]
    cs = charset(cfg)

    # ---- 可視化
    font_bytes = rpath(cfg["templates"]["fonts"][0]).read_bytes()
    view = Viewer(tiles_root, Z, angles, fonts, font_bytes)
    summary = {}
    for ci, ch in enumerate(chars):
        g = df[df["char"] == ch].head(scfg["gallery_topn"])
        if g.empty:
            continue
        cells = [view.caption(view.crop(r, ci), [f"#{r.rank} {r.score:.3f}（相関{r.corr:.3f}）{int(r.frame_m)}m {r.angle_deg:+.0f}°",
                                                  f"周辺{r.ring_lines:.1f}本 格子{r.grid:.2f} 減点{r.ctx_penalty:.2f}"])
                 for r in g.itertuples()]
        imwrite(dbg / f"gallery_{cs.index(ch):02d}_{ch}.png", grid(cells, 4))
        top = g.iloc[0]
        summary[ch] = {"top_score": round(float(top.score), 3), "frame_m": top.frame_m, "angle": top.angle_deg,
                       "lat": round(float(top.lat), 5), "lon": round(float(top.lon), 5),
                       "n_candidates": int((df["char"] == ch).sum()),
                       "urban_share_top12": round(float(is_urban(g, ccfg).mean()), 3),
                       "frames_top12": {str(int(k)): int(v) for k, v in g["frame_m"].value_counts().items()}}
    top12 = df[df["rank"] <= scfg["gallery_topn"]]
    summary["_all"] = {"urban_share_top12": round(float(is_urban(top12, ccfg).mean()), 3),
                       "min_frame_share_top12": round(float((top12["frame_m"] == top12["frame_m"].min()).mean()), 3),
                       "mu": float(ccfg["mu"]), "lambda": lam}
    write_json(dbg / "summary.json", summary)
    log.info(f"上位 {scfg['gallery_topn']} の住宅街率 {summary['_all']['urban_share_top12']:.0%}  "
             f"最小枠率 {summary['_all']['min_frame_share_top12']:.0%}  (μ={ccfg['mu']})")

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
                             "chars": "".join(spot["char"]), "background_penalty": lam, "mu": float(ccfg["mu"])})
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
                             "background_penalty": lam, "mu": float(ccfg["mu"])})
            n_arch += 1
        log.info(f"auto-archived {n_arch} suspect image(s) → failures/{tag}/")
    log.info(f"debug: {rel(dbg)}")


def compare(cfg, df, other, chars, Z, fonts, angles, tiles_root, dbg, n=6):
    """この実行（上）と別の実行（下、例 μ=0）の上位 n 件を字ごとに並べる。赤枠＝住宅街（周辺が密で格子）。"""
    ccfg = cfg["context"]
    font_bytes = rpath(cfg["templates"]["fonts"][0]).read_bytes()
    view = Viewer(tiles_root, Z, angles, fonts, font_bytes, scale=2)
    stats = {}
    for ci, ch in enumerate(chars):
        cells = []
        for lab, d in (("今回", df), ("比較", other)):
            g = d[d["char"] == ch].sort_values("rank").head(n)
            for r in g.itertuples():
                img = view.crop(r, ci)
                if r.ring_lines >= ccfg["urban_ring_lines"] and r.grid >= ccfg["urban_grid"]:
                    cv2.rectangle(img, (0, 0), (img.shape[1] - 1, img.shape[0] - 1), (40, 40, 230), 4)
                cells.append(view.caption(img, [f"{lab} #{r.rank} {int(r.frame_m)}m", f"周{r.ring_lines:.1f}本 格{r.grid:.2f}"], 13))
            cells += [np.full((10, 10, 3), 255, np.uint8)] * (n - len(g))
        if cells:
            imwrite(dbg / f"compare_{charset(cfg).index(ch):02d}_{ch}.png", grid(cells, n))
        stats[ch] = {lab: round(float(is_urban(d[(d["char"] == ch) & (d["rank"] <= 12)], ccfg).mean()), 3)
                     for lab, d in (("this", df), ("other", other))}
    t12, o12 = df[df["rank"] <= 12], other[other["rank"] <= 12]
    stats["_all"] = {"this": round(float(is_urban(t12, ccfg).mean()), 3),
                     "other": round(float(is_urban(o12, ccfg).mean()), 3),
                     "this_min_frame": round(float((t12["frame_m"] == 200).mean()), 3),
                     "other_min_frame": round(float((o12["frame_m"] == 200).mean()), 3)}
    write_json(dbg / "compare.json", stats)
    log.info(f"比較（上位12の住宅街率）今回 {stats['_all']['this']:.0%} / 比較 {stats['_all']['other']:.0%}　"
             f"200m 枠率 今回 {stats['_all']['this_min_frame']:.0%} / 比較 {stats['_all']['other_min_frame']:.0%}")


if __name__ == "__main__":
    main()
