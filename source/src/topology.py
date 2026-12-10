"""道路グラフのつながり（次数・鎖・交差点）を、**使う道路集合の中で**数える共通の関数（v2）。

01 は全部の辺（ノイズの印の道も含む）で次数・鎖を数えて parquet に書く。けれど探索で使うのは
read_roads(purpose="search" / "simple") で印の道を除いた集合なので、たとえば「駐車場の通路が
つながっていたせいで交差点（次数 3）になっていた点」は、除いた後では次数 2 の通り道になる。
01b の部品（鎖・面）、03 の交差点、04b・04c の判定がこのずれを起こさないよう、
どこでも retopo / junctions で同じ集合から数え直す。

  chains(ui, vi, deg)  次数 2 のノードでつながる辺を「鎖」にまとめ、種類を付ける（01 から移した）
  retopo(g)            g（read_roads の結果。u, v 列が要る）の中で deg_u, deg_v, chain_id, chain_kind,
                       chain_len_m を数え直した g を返す
  junctions(g)         g の中の次数 3 以上のノード。位置は使う形（上下線の統合後）の端点の平均
"""
from __future__ import annotations

import numpy as np
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def chains(ui: np.ndarray, vi: np.ndarray, deg: np.ndarray):
    """次数 2 のノードでつながる辺をまとめて「鎖」にし、鎖の種類を付ける。"""
    E = len(ui)
    if E == 0:
        return np.zeros(0, int), np.zeros(0, dtype=object)
    eid = np.arange(E)
    inc_n = np.concatenate((ui, vi))
    inc_e = np.concatenate((eid, eid))
    m = deg[inc_n] == 2
    n2, e2 = inc_n[m], inc_e[m]
    o = np.argsort(n2, kind="stable")
    n2, e2 = n2[o], e2[o]
    a, b = e2[0::2], e2[1::2]                 # 次数 2 のノードには辺の端がちょうど 2 つ
    adj = coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(E, E))
    _, cid = connected_components(adj, directed=False)

    # 鎖の端（次数が 2 でないノード）
    ends_n = inc_n[~m]
    ends_c = cid[inc_e[~m]]
    n_chain = int(cid.max()) + 1
    n_ends = np.bincount(ends_c, minlength=n_chain)
    # 端が 2 つの鎖の、端のノードの次数（小さい方・大きい方）と、同じノードか
    o = np.argsort(ends_c, kind="stable")
    ec, en = ends_c[o], ends_n[o]
    first = np.full(n_chain, -1)
    second = np.full(n_chain, -1)
    starts = np.flatnonzero(np.r_[True, ec[1:] != ec[:-1]]) if len(ec) else np.zeros(0, int)
    first[ec[starts]] = en[starts]
    has2 = starts[(starts + 1 < len(ec))]
    has2 = has2[ec[has2 + 1] == ec[has2]] if len(has2) else has2
    second[ec[has2]] = en[has2 + 1]
    d1 = np.where(first >= 0, deg[np.maximum(first, 0)], 0)
    d2 = np.where(second >= 0, deg[np.maximum(second, 0)], 0)
    lo, hi = np.minimum(d1, d2), np.maximum(d1, d2)

    kind = np.full(n_chain, "through", dtype=object)
    kind[n_ends == 0] = "cycle"
    kind[(n_ends == 2) & (lo == 1) & (hi == 1)] = "isolated"
    kind[(n_ends == 2) & (lo == 1) & (hi >= 3)] = "stub"
    kind[(n_ends == 2) & (first == second) & (lo >= 3)] = "loop"
    return cid, kind


def node_index(g):
    """g の u, v（OSM ノード ID）を、この集合の中だけの 0..N-1 の番号にする。"""
    u = g["u"].to_numpy(np.int64)
    v = g["v"].to_numpy(np.int64)
    ids, inv = np.unique(np.concatenate((u, v)), return_inverse=True)
    return inv[:len(u)], inv[len(u):], ids


def retopo(g):
    """g の中だけで次数・鎖を数え直す（列 deg_u, deg_v, chain_id, chain_kind, chain_len_m を上書き）。"""
    g = g.copy()
    ui, vi, ids = node_index(g)
    N = len(ids)
    deg = np.bincount(ui, minlength=N) + np.bincount(vi, minlength=N)
    cid, kind = chains(ui, vi, deg)
    L = g["length_m"].to_numpy() if "length_m" in g else shapely.length(g.geometry.values)
    g["u_i"], g["v_i"] = ui, vi
    g["deg_u"], g["deg_v"] = deg[ui], deg[vi]
    g["chain_id"], g["chain_kind"] = cid, kind[cid] if len(cid) else kind
    g["chain_len_m"] = np.bincount(cid, weights=L)[cid] if len(cid) else L
    return g


def nodes(g):
    """g の全ノード：(x, y, deg, osm_id)。位置は使う形の端点の平均（上下線の統合で少し動く）。"""
    p0, p1 = end_points(g.geometry.values)
    ui, vi, ids = node_index(g)
    inv = np.concatenate((ui, vi))
    xy = np.vstack([p0, p1])
    deg = np.bincount(inv, minlength=len(ids))
    ok = ~np.isnan(xy[:, 0])            # 形の無い辺（まれ）は位置の平均に入れない
    n = np.bincount(inv[ok], minlength=len(ids))
    sx = np.bincount(inv[ok], xy[ok, 0], minlength=len(ids)) / np.maximum(n, 1)
    sy = np.bincount(inv[ok], xy[ok, 1], minlength=len(ids)) / np.maximum(n, 1)
    return sx, sy, deg, ids


def end_points(geoms):
    """各形の最初と最後の座標 (N, 2) × 2。MultiLineString（上下線の統合でまれにできる）は最初の線の始点と
    最後の線の終点、空の形は nan。get_point は MultiLineString で None になり、行がずれるので使わない。"""
    xy, gi = shapely.get_coordinates(geoms, return_index=True)
    n = len(geoms)
    p0 = np.full((n, 2), np.nan)
    p1 = np.full((n, 2), np.nan)
    if len(gi):
        first = np.r_[True, gi[1:] != gi[:-1]]
        last = np.r_[gi[1:] != gi[:-1], True]
        p0[gi[first]] = xy[first]
        p1[gi[last]] = xy[last]
    return p0, p1


def junctions(g, min_deg: int = 3):
    """g の中で次数 min_deg 以上のノード：(x, y, deg)。"""
    g = g[g["u"].notna() & g["v"].notna()]
    x, y, deg, _ = nodes(g)
    k = deg >= min_deg
    return x[k], y[k], deg[k]


def coord_at(geoms, k):
    """各形の k 番目の座標（負なら後ろから）(N, 2)。座標が足りない・空の形は nan。get_point と違い行がずれない。"""
    xy, gi = shapely.get_coordinates(geoms, return_index=True)
    n = len(geoms)
    out = np.full((n, 2), np.nan)
    if len(gi) == 0:
        return out
    cnt = np.bincount(gi, minlength=n)
    start = np.r_[0, np.cumsum(cnt)[:-1]]
    j = start + (k if k >= 0 else cnt + k)
    ok = (cnt > (k if k >= 0 else -k - 1))
    out[ok] = xy[j[ok]]
    return out
