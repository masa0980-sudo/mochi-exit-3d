"""通路の光と影を Blender（Cycles）で計算して焼き付ける。
  python bake.py geo  <作業フォルダ>          … 書き出した立体を整理し、real/hall.json・hall.bin を作る
  python bake.py bake <作業フォルダ> <光の組>  … base / nolamp2 / lanterns / shop4 / sky / nocounter を1つずつ計算
  python bake.py env  <作業フォルダ>          … 映り込み用の全周画像
  python bake.py pack <作業フォルダ>          … 仕上げ（ノイズ取り・圧縮）
座標はゲームと同じ（x=右, y=上, z=手前）。"""
import sys, json, math, numpy as np
from pathlib import Path
SRC = Path(__file__).resolve().parent; REAL = SRC.parent; W = Path(sys.argv[2])
AW, AH = 4096, 1024                      # 光の画像の大きさ
BAY, HW, HL, WALL_H, EAVE_H, RIDGE_H = 2.6, 4.0, 26.0, 2.75, 3.4, 4.3
BAYS = [HL / 2 - BAY / 2 - i * BAY for i in range(10)]
rng = np.random.default_rng(5)
lin = lambda c: np.where(np.asarray(c) <= .04045, np.asarray(c) / 12.92, ((np.asarray(c) + .055) / 1.055) ** 2.4)
hx = lambda h: lin([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]).tolist()

# ---------------------------------------------------------------- 立体の整理
BOX = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)], float)
def bevel_box(dim, b):
    """角を小さく落とした箱。法線は大きい面のものを使うので、少ない面数でも角が丸く見える"""
    h = np.asarray(dim) / 2; P, N, F = [], [], []; vid = {}
    for ax in range(3):
        o = [a for a in range(3) if a != ax]
        for s in (-1, 1):
            q = []
            for s1, s2 in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = np.zeros(3); p[ax] = s * h[ax]; p[o[0]] = s1 * (h[o[0]] - b); p[o[1]] = s2 * (h[o[1]] - b)
                n = np.zeros(3); n[ax] = s; k = [0, 0, 0]; k[ax] = s; k[o[0]] = s1; k[o[1]] = s2
                vid[(ax, *k)] = len(P); q.append(len(P)); P.append(p); N.append(n)
            F += [(q[0], q[1], q[2], ax), (q[0], q[2], q[3], ax)]
    for ax in range(3):                                   # 12 本の稜
        o = [a for a in range(3) if a != ax]
        for s1 in (-1, 1):
            for s2 in (-1, 1):
                v = []
                for a in o:
                    for s in (-1, 1):
                        k = [0, 0, 0]; k[ax] = s; k[o[0]] = s1; k[o[1]] = s2; v.append(vid[(a, *k)])
                F += [(v[0], v[1], v[3], o[0]), (v[0], v[3], v[2], o[0])]
    for c in BOX.astype(int): F.append((*[vid[(a, *c)] for a in range(3)], 0))
    P, N = np.array(P), np.array(N); T = []
    for a, b_, c, ax in F:                                # 表向きにそろえる
        if np.dot(np.cross(P[b_] - P[a], P[c] - P[a]), P[a] + P[b_] + P[c]) < 0: b_, c = c, b_
        T.append((a, b_, c, ax))
    return P, N, T

class Out:
    """描く単位ごとに三角形をためる"""
    def __init__(s): s.g = {}
    def add(s, unit, mat, cls, pos, nor, uv, col=None, density=None, local=None):
        k = (unit, json.dumps(mat, sort_keys=True), cls, local[0] if local else None)
        g = s.g.setdefault(k, dict(unit=unit, mat=mat, cls=cls, local=local, pos=[], nor=[], uv=[], col=[], den=[]))
        n = len(pos); g["pos"].append(np.asarray(pos, np.float32)); g["nor"].append(np.asarray(nor, np.float32)); g["uv"].append(np.asarray(uv, np.float32))
        g["col"].append(np.ones((n, 3), np.float32) if col is None else np.asarray(col, np.float32)); g["den"].append(np.full(n, density or 0, np.float32))

def material(m, unit):
    """元の材質 → 実写風の材質（tex=質感画像の名前, tint=掛ける色, rough=ざらつきの倍率）"""
    k, c = m["map"], m["color"]; L = sum(c) / 3
    r = dict(tex="flat", tint=[round(x, 3) for x in c], rough=round(m["rough"], 2), metal=0)
    if k == "stone": r.update(tex="stone", tint=[1, 1, 1], rough=1)
    elif k == "timber": r.update(tex="timber", tint=[1, 1, 1] if L < .75 or min(c) > .6 else [1.9, 1.8, 1.6], rough=1)
    elif k == "wood": t = min(1.25, .55 + L * 1.2); r.update(tex="wood", tint=[t, t, t], rough=1)
    elif k == "plank": r.update(tex="plank", tint=[1, 1, 1], rough=1)
    elif k == "wall": r.update(tex="plaster", tint=[1, 1, 1], rough=1)
    elif k == "kawara": r.update(tex="flat", tint=[.035, .038, .045], rough=.5)
    elif k and k.startswith("noren"): r.update(tex="cv:" + k, detail="cloth", rough=.95)
    elif k and k != "mottle": r.update(tex="cv:" + k)
    if m["metal"] > .2: r.update(metal=1 if k is None else .8, rough=.38); r["tint"] = hx("b98a3c") if c[0] > .45 else hx("4a4038")
    if m["vc"]: r["vc"] = 1
    if m["tr"]: r.update(tr=1, op=m["op"]); r["glass"] = 1 if m["op"] < .6 else 0
    if m["side"] == 2: r["double"] = 1
    if k == "mottle" and not m["tr"] and unit[:5] == "@door" or (k == "mottle" and abs(c[0] - .1946) < .01 and c[1] < .06): r.update(tex="wood", tint=[1.35, 1.12, .95], rough=.9)          # 扉の鏡板
    if k == "mottle" and abs(c[0] - .0685) < .01 and c[1] < .035: r.update(tex="timber", tint=[.7, .66, .62], rough=.8)                          # ポスターの額
    if k == "mottle" and L < .035 and not m["tr"]: r.update(tex="timber", tint=[.36, .32, .3], rough=1)   # 濃い色の細い木
    return r

def tri_uv(P, T, m, dims):
    """箱の木目を長い辺にそろえる（メートル単位）"""
    L = int(np.argmax(dims)); wood = m["tex"] == "wood"
    off = rng.random(2); pos, nor, uv = [], [], []
    for a, b, c, ax in T:
        o = [i for i in range(3) if i != ax]
        if wood:                                         # 板: 縦の板張り。上の面は長い辺にそって並べる
            u_ax, v_ax = (o[0], 1) if 1 in o and ax != 1 and o[1] == 1 else ((o[1], 1) if ax == 0 else (L if L in o else o[0], [i for i in o if i != (L if L in o else o[0])][0]))
            if ax == 1: v_ax, u_ax = u_ax, v_ax          # 上の面は長手に木目
            su, sv = 2.0, 1.0
        else:
            v_ax = L if L in o else o[0]; u_ax = [i for i in o if i != v_ax][0]; su, sv = .5, 2.0
        for i in (a, b, c): uv.append((P[i][u_ax] / su + off[0] + ax * .37, P[i][v_ax] / sv + off[1]))
    return np.array(uv)

def geo():
    J = json.loads((W / "hall.json").read_text()); B = np.fromfile(W / "hall.bin", np.float32); O = Out(); sl = lambda r, n: B[r[0]:r[0] + r[1]].reshape(-1, n)
    D = {"stone": 96, "plaster": 64, "wood": 64, "plank": 32, "timber": 48}
    for M in J["meshes"]:
        u, m0 = M["unit"], M["mat"]; m = material(m0, u); P0, N0, U0 = sl(M["pos"], 3), sl(M["nor"], 3), sl(M["uv"], 2); C0 = sl(M["col"], 3) if M["col"] else None
        for mt in M["mats"]:
            X = np.array(mt).reshape(4, 4).T; R = X[:3, :3]; Ni = np.linalg.inv(R).T
            wp = lambda p: p @ R.T + X[:3, 3]
            wn = lambda n: (lambda q: q / np.linalg.norm(q, axis=1, keepdims=True))(n @ Ni.T)
            loc = [M["idx"], X] if u[0] == "@" else None; c = wp(P0).mean(0)
            if u == "static" and m0["map"] == "plank" and M["type"] == "PlaneGeometry" and m0["side"] == 1: continue      # 庇の裏は作り直す
            if u == "static" and m0["map"] == "kawara": eave(O, P0, X); continue
            if M["type"] == "CylinderGeometry" and np.ptp(P0[:, 1]) > 2.5 and u == "static": continue                      # 軒先の縁も作り直す
            if M["type"] == "ConeGeometry" and u == "static": shade(O, X[:3, 3]); continue
            if u == "sky" : m = dict(tex="sky", tint=[1, 1, 1], rough=1); O.add(u, m, "E", wp(P0), wn(N0), sl(M["uv"], 2) * [1, 1] ); continue
            if u == "lantern" or (u == "xlantern" and m0["map"] == "lantern"): O.add(u, dict(tex="lantern", tint=[1, 1, 1], rough=1), "E", wp(P0), wn(N0), U0); continue
            if u.startswith("@panel"): O.add(u, dict(tex="bulb", tint=[1, 1, 1], rough=1), "E", wp(P0), wn(N0), U0, local=loc); continue
            if M["type"] == "BoxGeometry" and P0.shape[0] == 36:
                dim = np.ptp(P0, axis=0); mx = dim.max(); thin = np.sort(dim)
                if mx > 30 and X[2, 3] == 0: pieces = [(-23.4, -13), (-13, 13), (13, 23.4)]
                elif mx > 2 and u == "static" and thin[1] < .125 and thin[1] > .03: pieces = None; seg = max(2, int(mx / .45))
                else: pieces = None
                if pieces: jobs = [((dim[0], dim[1], b - a), np.array([0, 0, (a + b) / 2])) for a, b in pieces]
                else: jobs = [(dim, np.zeros(3))]
                for d, o in jobs:
                    b = min(.008, float(min(d)) * .18) if min(d) > .015 else 0
                    if b: Pb, Nb, T = bevel_box(d, b)
                    else:
                        Pb, Nb, T = bevel_box(d, 0); T = T[:12]
                    if m["tex"] == "timber" and thin[1] < .02: m = dict(tex="flat", tint=[.015, .014, .013], rough=.6, metal=0)     # 電灯や提灯をつるす線
                    small = max(d) < .3 or thin[1] < .06; ii = np.array([t[:3] for t in T]).ravel()
                    uv = tri_uv(Pb, T, m, d) if m["tex"] in ("timber", "wood") else np.stack([Pb[ii][:, 0] + Pb[ii][:, 2], Pb[ii][:, 1]], 1) * 2
                    p, n = wp(Pb[ii] + o), wn(Nb[ii]); keep = ~((p[:, 1] < .004) & (n[:, 1] < -.9)); keep = keep.reshape(-1, 3).any(1).repeat(3)
                    far = abs(p[:, 2]).min() > 14.5; dn = D.get(m["tex"], 64) * (.3 if far else 1)
                    if u == "counter3" or (u == "static" and c[0] < -2.05 and p[:, 1].max() < 1.1): dn = 90
                    if max(d) > 8 and min(d) < .2: dn = 24
                    O.add(u, m, "V" if small or u[0] == "x" else "L", p[keep], n[keep], uv[keep], density=dn, local=loc)
                continue
            if M["type"] == "PlaneGeometry" and P0.shape[0] == 6:
                p, n, uv = wp(P0), wn(N0), U0.copy(); L = np.ptp(p, axis=0).max()
                if m["tex"] == "stone": uv = np.stack([(p[:, 0] + 2) / 4, -(p[:, 2] - 23.4) / 4], 1) if u == "static" else uv
                elif m["tex"] in ("wood", "plank", "plaster"):
                    ax = int(np.argmax(abs(n[0]))); su, sv = (2, 1) if m["tex"] == "wood" else (2, 2)
                    if ax == 1 and abs(n[0][0]) < .1: uv = np.stack([p[:, 0] / su, p[:, 2] / sv], 1)
                    elif m["tex"] == "plank": uv = np.stack([np.hypot(p[:, 0], p[:, 1] - 3) / su, p[:, 2] / sv], 1)[:, ::-1]
                    else: uv = np.stack([(p[:, 2] if ax == 0 else p[:, 0]) / su, p[:, 1] / sv], 1)
                if m["tex"] == "plank" and u == "static": m = dict(m); m["double"] = 1
                if L < .3: O.add(u, m, "V", p, n, uv, local=loc); continue
                dn = D.get(m["tex"], 64); dn = 32 if m["tex"] == "plank" else dn
                if L > 30:
                    for a, b in ((-23.4, -13), (-13, 13), (13, 23.4)):
                        q = p.copy(); t = (q[:, 2] > 0); q[:, 2] = np.where(t, b, a); k = (q[:, 2] - p[:, 2]); dv = (uv[p[:, 2] > 0].mean(0) - uv[p[:, 2] < 0].mean(0)) / 46.8
                        O.add(u, m, "L", q, n, uv + k[:, None] * dv, density=dn if a == -13 else dn * .3, local=loc)
                else: O.add(u, m, "L", p, n, uv, density=dn * (.3 if abs(p[:, 2]).min() > 13.01 or L > 9 else 1), local=loc)
                continue
            p, n, uv = wp(P0), wn(N0), U0
            if m["tex"] == "stone": uv = np.stack([p[:, 0] + p[:, 1], p[:, 2] - p[:, 1]], 1) / 4 * 2.3 + rng.random(2)
            if m["tex"] == "wood": uv = np.stack([U0[:, 0] / max(U0[:, 0].max(), 1) * .7, p[:, 1]], 1)
            if m["tex"] == "timber": uv = np.stack([p[:, 0] + p[:, 1], p[:, 2]], 1) * [2, .5]
            O.add(u, m, "V", p, n, uv, C0, local=loc)
    extras(O); return finish(O)

def boxat(O, unit, mat, dim, X, cls="V", dens=48, b=.004, sub=1):
    dim = np.asarray(dim, float); L = int(np.argmax(dim)); P, N, T = bevel_box(dim, b) if b else bevel_box(dim, 0)
    if not b: T = T[:12]
    ii = np.array([t[:3] for t in T]).ravel(); uv = tri_uv(P, T, mat, dim); p, n = P[ii], N[ii]
    if sub > 1:                                          # 光を頂点に持たせるので、長い材は途中で区切る
        pp, nn, uu = [], [], []; e = np.linspace(-dim[L] / 2, dim[L] / 2, sub + 1)
        for t in range(0, len(p), 3):
            q = p[t:t + 3]
            if np.ptp(q[:, L]) < dim[L] * .5: pp.append(q); nn.append(n[t:t + 3]); uu.append(uv[t:t + 3])
        o = [a for a in range(3) if a != L]
        for ax in o:
            ot = [a for a in o if a != ax][0]
            for s in (-1, 1):
                for k in range(sub):
                    c = []
                    for l_, w in ((k, -1), (k + 1, -1), (k + 1, 1), (k, 1)):
                        v = np.zeros(3); v[ax] = s * dim[ax] / 2; v[ot] = w * dim[ot] / 2; v[L] = e[l_]; c.append(v)
                    nv = np.zeros(3); nv[ax] = s; f = [0, 1, 2, 0, 2, 3]
                    if np.dot(np.cross(c[1] - c[0], c[2] - c[0]), nv) < 0: f = [0, 2, 1, 0, 3, 2]
                    pp.append(np.array([c[i] for i in f])); nn.append(np.tile(nv, (6, 1))); uu.append(np.array([(c[i][ot] / .5 + ax * .3 + rng_off, c[i][L] / 2 + rng_off) for i in f]))
        p, n, uv = map(np.concatenate, (pp, nn, uu))
    X = np.asarray(X, float); O.add(unit, mat, cls, p @ X[:3, :3].T + X[:3, 3], n @ X[:3, :3].T, uv, density=dens)
rng_off = .13
def at(x, y, z, rz=0): c, s = math.cos(rz), math.sin(rz); return [[c, -s, 0, x], [s, c, 0, y], [0, 0, 1, z], [0, 0, 0, 1]]

def grid(O, unit, mat, G, uv=None):
    """格子状の点 (m,n,3) → なめらかな面"""
    G = np.asarray(G, float); du = np.gradient(G, axis=0); dv = np.gradient(G, axis=1); N = np.cross(du, dv); N /= np.linalg.norm(N, axis=2, keepdims=True) + 1e-9
    m, n = G.shape[:2]; i, j = np.mgrid[0:m - 1, 0:n - 1]; q = np.stack([i, j, i + 1, j, i + 1, j + 1, i, j, i + 1, j + 1, i, j + 1], -1).reshape(-1, 2)
    U = np.stack(np.mgrid[0:m, 0:n], -1) / [m - 1, n - 1] if uv is None else uv
    O.add(unit, mat, "V", G[q[:, 0], q[:, 1]], N[q[:, 0], q[:, 1]], U[q[:, 0], q[:, 1]])

TILE = dict(tex="flat", tint=[.05, .053, .06], rough=.42, metal=0)
def eave(O, P0, X):
    """瓦の庇: 波形の瓦の先端（下から見えるのはここだけ）＋丸い軒瓦＋垂木と木の軒裏"""
    p = P0 @ X[:3, :3].T + X[:3, 3]; z0 = p[:, 2].mean(); o = X[:3, 3]; up, nm = X[:3, 1], X[:3, 2]; hw = .4
    z = np.linspace(-BAY / 2, BAY / 2, 81); ph = (z + BAY / 2) / BAY * 10 * 2 * math.pi
    prof = .022 * np.cos(ph) + .009 * np.cos(2 * ph)
    pt = lambda s, h: np.stack([np.full_like(z, o[0]) + up[0] * s + nm[0] * h, np.full_like(z, o[1]) + up[1] * s + nm[1] * h, z0 + z], 1)
    rows = [pt(-hw - .06, .045 + prof), pt(-hw - .06, .070 + prof), pt(-hw + .16, .075 + prof), pt(.4, .08 + prof)]
    grid(O, "static", dict(TILE, double=1), np.array(rows)); grid(O, "static", dict(TILE, double=1), np.array([pt(-hw + .35, .02 + prof), rows[0]]))
    for k in range(10):                                  # 丸い軒瓦
        zc = z0 - BAY / 2 + (k + .0) * BAY / 10; c = o + up * (-hw - .062) + nm * .078; a = np.linspace(0, 2 * math.pi, 15); G = []
        for r, d in ((.0, .012), (.026, .012), (.03, .004), (.036, .012), (.043, .010), (.045, 0), (.045, -.05)):
            G.append(np.stack([c[0] - up[0] * d + nm[0] * r * np.sin(a), c[1] - up[1] * d + nm[1] * r * np.sin(a), zc + r * np.cos(a)], 1))
        grid(O, "static", dict(TILE, double=1), np.array(G)[::-1])
    A = math.atan2(up[1], up[0]); c = o + nm * .012
    P, N, T = bevel_box((.8, .016, BAY), 0); pl = dict(tex="plank", tint=[.9, .9, .9], rough=1, metal=0); ii = np.array([t[:3] for t in T[:12]]).ravel(); R = np.array(at(*c[:2], z0, A)); q = P[ii]
    O.add("static", pl, "L", q @ R[:3, :3].T + R[:3, 3], N[ii] @ R[:3, :3].T, np.stack([q[:, 2] / 2, q[:, 0] / 2], 1)[:, ::-1], density=40)
    tm = dict(tex="timber", tint=[.95, .95, .95], rough=1, metal=0)
    for k in range(6): d = o - nm * .02; boxat(O, "static", tm, (.78, .045, .04), at(d[0], d[1], z0 - BAY / 2 + (k + .5) * BAY / 6, A), sub=3)
    d = o - up * (hw - .012) + nm * .008; boxat(O, "static", tm, (.03, .075, BAY), at(d[0], d[1], z0, A), sub=6)

def shade(O, c):
    """ほうろうの電灯のかさ（外は濃い緑・内は白）"""
    pr = [(.022, .13), (.03, .10), (.045, .085), (.09, .07), (.17, .035), (.235, -.02), (.262, -.07), (.266, -.074)]
    a = np.linspace(0, 2 * math.pi, 33)
    f = lambda off: np.array([np.stack([c[0] + (r - off) * np.cos(a), np.full_like(a, c[1] + y + .01 - off), c[2] + (r - off) * np.sin(a)], 1) for r, y in pr])
    grid(O, "static", dict(tex="flat", tint=hx("1d3a30"), rough=.28, metal=0, double=1), f(0)); grid(O, "static", dict(tex="flat", tint=hx("e9e4d6"), rough=.35, metal=0, double=1), f(.004)[::-1])

def extras(O):
    tm = lambda t=1: dict(tex="timber", tint=[t, t, t], rough=1, metal=0); th = math.atan2(RIDGE_H - EAVE_H, HW / 2); rl = math.hypot(HW / 2, RIDGE_H - EAVE_H)
    for k in range(int(46.8 / .52)):                     # 屋根の垂木
        z = -23.4 + .26 + k * .52
        if min(abs((z - 13) % BAY), abs((z - 13) % BAY - BAY)) < .1: continue
        for s in (-1, 1): boxat(O, "static", tm(.9), (rl, .075, .05), at(s * HW / 4, (EAVE_H + RIDGE_H) / 2 - .05, z, -s * th), b=.004 if abs(z) < 14 else 0, sub=5)
    y0, y1 = WALL_H + .05, EAVE_H - .12
    for s in (-1, 1):                                    # 高窓の格子
        for k in range(int(46.8 / .325)): boxat(O, "static", tm(.55), (.035, y1 - y0, .028), at(s * (HW / 2 - .035), (y0 + y1) / 2, -23.4 + (k + .5) * .325), b=0, sub=2)
        for a in range(18): boxat(O, "static", tm(.55), (.03, .022, BAY), at(s * (HW / 2 - .035), (y0 + y1) / 2, -23.4 + BAY * (a + .5)), b=0, sub=5)
    for z in BAYS: boxat(O, "static", tm(.8), (.07, .2, BAY), at(-HW / 2 + .02, WALL_H + .06, z), cls="L")      # 鴨居と庇のすき間をふさぐ桁
    for i, z in enumerate(BAYS):                         # お店の中の小さな電球（奥の壁ぎわ・のれんの陰）
        a = np.linspace(0, 2 * math.pi, 17); pr = [(.012, .07), (.03, .06), (.075, .0), (.078, -.003)]
        for off, t in ((0, "2a2622"), (.003, "e9e4d6")): 
            G = np.array([np.stack([-2.62 + (r - off) * np.cos(a), np.full_like(a, 2.12 + y - off), z + (r - off) * np.sin(a)], 1) for r, y in pr]); grid(O, "static", dict(tex="flat", tint=hx(t), rough=.4, metal=0, double=1), G if off == 0 else G[::-1])
        boxat(O, "static", dict(tex="flat", tint=[.02, .02, .02], rough=.6, metal=0), (.008, .27, .008), at(-2.62, 2.32, z), b=0)

# ---------------------------------------------------------------- まとめ・光の画像の割り付け
def finish(O):
    gs = []; charts = []
    for key, g in O.g.items():
        for k in ("pos", "nor", "uv", "col", "den"): g[k] = np.concatenate(g[k])
        n = len(g["pos"]); g["uv2"] = np.zeros((n, 2), np.float32)
        if g["cls"] == "L":
            P = g["pos"].reshape(-1, 3, 3); Nn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]); l = np.linalg.norm(Nn, axis=1); 
            Vn = g["nor"].reshape(-1, 3, 3); main = (l > 1e-9) & (np.einsum("ij,ikj->ik", Nn / np.maximum(l, 1e-9)[:, None], Vn).min(1) > .95)
            fn = np.where(main[:, None], Nn / np.maximum(l, 1e-9)[:, None], 0); cur = {}
            for t in np.where(main)[0]:
                d = float(P[t].mean(0) @ fn[t]); q = (*np.round(fn[t], 2), round(d, 2), round(float(g["den"][t * 3]), 1))
                hit = None
                for ch in cur.setdefault(q, []):
                    if np.abs(ch["v"][:, None] - P[t][None]).sum(-1).min() < 1e-3: hit = ch; break
                if hit is None: hit = dict(g=g, tri=[], v=P[t], n=fn[t], den=float(g["den"][t * 3])); cur[q].append(hit); charts.append(hit)
                hit["tri"].append(t); hit["v"] = np.concatenate([hit["v"], P[t]])
            g["_main"], g["_ch"] = main, [c for v in cur.values() for c in v]
        gs.append(g)
    for ch in charts:                                    # 面ごとの長方形。長い向きを横にする
        n = ch["n"]; a = np.array([0, 0, 1.]) if abs(n[2]) < .9 else np.array([1., 0, 0]); u = a - n * (a @ n); u /= np.linalg.norm(u); v = np.cross(n, u); q = np.stack([ch["v"] @ u, ch["v"] @ v], 1)
        if np.ptp(q[:, 1]) > np.ptp(q[:, 0]): u, v = v, -u; q = np.stack([ch["v"] @ u, ch["v"] @ v], 1)
        ch.update(u=u, w=v, mn=q.min(0), sz=np.ptp(q, axis=0))
    area = sum((c["sz"][0] * c["den"] + 5) * (c["sz"][1] * c["den"] + 5) for c in charts); k = 1.0
    while True:
        for c in charts: c["px"] = np.maximum(2, np.ceil(c["sz"] * c["den"] * k)).astype(int); c["px"][0] = min(c["px"][0], AW - 6)
        x = y = h = 0; ok = True; free = []
        for c in sorted(charts, key=lambda c: (-c["px"][1], -c["px"][0])):
            w, hh = c["px"] + 5
            for r in free:
                if r[2] - r[0] >= w and r[3] >= hh: c["at"] = (r[0], r[1]); r[0] += w; break
            else:
                free.append([w, y, AW, hh]); c["at"] = (0, y); y += hh
        if y <= AH: break
        k *= .97
    print("charts", len(charts), "scale", round(k, 3), "rows", y, "area", area / AW / AH)
    for c in charts:
        g = c["g"]; ii = (np.array(c["tri"])[:, None] * 3 + [0, 1, 2]).ravel(); p = g["pos"][ii]; q = (np.stack([p @ c["u"], p @ c["w"]], 1) - c["mn"]) / np.maximum(c["sz"], 1e-6)
        g["uv2"][ii] = (np.array(c["at"]) + 2.5 + q * (c["px"] - 1) + .5 * 0) / [AW, AH]
    for g in gs:
        if g["cls"] != "L": continue
        done = {}; ii = (np.where(g["_main"])[0][:, None] * 3 + [0, 1, 2]).ravel()
        for i in ii: done.setdefault(tuple(np.round(g["pos"][i], 4)) + tuple(np.round(g["nor"][i], 1)), g["uv2"][i])
        for t in np.where(~g["_main"])[0]:               # 角の丸みは、同じ点を持つ大きい面の色を借りる
            q = [done.get(tuple(np.round(g["pos"][i], 4)) + tuple(np.round(g["nor"][i], 1))) for i in range(t * 3, t * 3 + 3)]; f = next((x for x in q if x is not None), np.zeros(2))
            # 面をまたぐと無関係な所を拾うので、最初の点の面にそろえる
            for j, x in enumerate(q): g["uv2"][t * 3 + j] = x if x is not None and np.abs((x - f) * [AW, AH]).max() < 1 else f
    # 同じ頂点をまとめる
    items = []; vo = io = 0; blobs = []
    for g in gs:
        A = np.concatenate([g["pos"], g["nor"], g["uv"], g["uv2"], g["col"]], 1).astype(np.float32); _, i, inv = np.unique(np.round(A, 5), axis=0, return_index=True, return_inverse=True); V = A[i]; q = inv.reshape(-1, 3); inv = q[(q[:, 0] != q[:, 1]) & (q[:, 1] != q[:, 2]) & (q[:, 0] != q[:, 2])]          # つぶれた三角形は捨てる
        items.append(dict(unit=g["unit"], mat=g["mat"], cls=g["cls"], local=g["local"][0] if g["local"] else None, X=g["local"][1].T.ravel().tolist() if g["local"] else None, nv=len(V), ni=inv.size))
        blobs.append((V, inv.ravel().astype(np.uint32)))
    np.savez(W / "geo.npz", **{f"v{i}": b[0] for i, b in enumerate(blobs)}, **{f"i{i}": b[1] for i, b in enumerate(blobs)}); (W / "geo.json").write_text(json.dumps(items))
    print(len(items), "groups", sum(i["nv"] for i in items), "verts", sum(i["ni"] for i in items) // 3, "tris"); 
    from collections import Counter; c = Counter()
    for i in items: c[(i["unit"], i["cls"])] += i["nv"]
    print(c)


# ---------------------------------------------------------------- Blender で光を計算
LAMPS, LANTERNS_Z = [10.4, 5.2, 0, -5.2, -10.4], [BAYS[2], BAYS[4], BAYS[7]]
C_LAMP, C_LAN, C_SHOP = hx("ffdcb2"), hx("ff9c56"), hx("ffcd98")
P_LAMP, E_LAN, P_SHOP, E_SKY = 62, 3.2, 13, .62
HIDDEN = lambda i: i["unit"][0] == "x" or i["mat"].get("glass")

def avg_albedo(m):
    import cv2
    t = m["tex"]; T = np.array(m["tint"])
    f = {"stone": "stone", "timber": "timber", "wood": "wood", "plank": "plank", "plaster": "plaster"}.get(t)
    if f: im = cv2.imread(str(REAL / "tex" / f"{f}_c.webp"))
    elif t.startswith("cv:shop.") : im = cv2.imread(str(REAL / "tex" / "wood_c.webp")); T = T * 1.7
    elif t.startswith("cv:"): im = cv2.imread(str(W / (t[3:] + ".png")))
    else: return np.clip(T, 0, .9)
    return np.clip(lin(cv2.resize(im, (64, 64), interpolation=cv2.INTER_AREA)[..., ::-1] / 255).mean((0, 1)) * T, 0, .85)

def scene(group):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True); sc = bpy.context.scene; sc.render.engine = "CYCLES"; c = sc.cycles; c.device = "CPU"; c.max_bounces = 8; c.diffuse_bounces = 8; c.sample_clamp_indirect = 6; c.use_adaptive_sampling = False
    sc.world = bpy.data.worlds.new("w"); sc.world.color = (0, 0, 0)
    items = json.loads((W / "geo.json").read_text()); Z = np.load(W / "geo.npz"); mats = {}
    on = lambda g: group in ("base", "nocounter", "nolamp2") or group == g
    def mat(m):
        k = json.dumps(m, sort_keys=True)
        if k in mats: return mats[k]
        x = bpy.data.materials.new("m"); x.use_nodes = True; nt = x.node_tree; nt.nodes.clear(); o = nt.nodes.new("ShaderNodeOutputMaterial"); em = {"sky": (hx("c3a3d8"), E_SKY if on("sky") else 0), "lantern": (C_LAN, E_LAN if on("lanterns") else 0)}.get(m["tex"])
        if em: b = nt.nodes.new("ShaderNodeEmission"); b.inputs[0].default_value = (*em[0], 1); b.inputs[1].default_value = em[1]
        else:
            b = nt.nodes.new("ShaderNodeBsdfDiffuse"); b.inputs[0].default_value = (*avg_albedo(m), 1)
            if m.get("vc"): a = nt.nodes.new("ShaderNodeVertexColor"); a.layer_name = "col"; nt.links.new(a.outputs[0], b.inputs[0])
        nt.links.new(b.outputs[0], o.inputs[0]); mats[k] = x; return x
    obs = {}
    for name, sel in dict(L=lambda i: i["cls"] == "L" and not HIDDEN(i), V=lambda i: i["cls"] == "V" and not HIDDEN(i), HV=lambda i: i["cls"] == "V" and HIDDEN(i), HL=lambda i: i["cls"] == "L" and HIDDEN(i), E=lambda i: i["cls"] == "E" and i["mat"]["tex"] != "bulb" and i["unit"][0] != "x").items():
        idx = [k for k, i in enumerate(items) if sel(i) and not (group == "nocounter" and i["unit"] in ("counter3", "skewer"))]
        V = [Z[f"v{k}"] for k in idx]; off = np.cumsum([0] + [len(v) for v in V]); I = np.concatenate([Z[f"i{k}"].astype(np.int64) + off[j] for j, k in enumerate(idx)]); V = np.concatenate(V)
        me = bpy.data.meshes.new(name); me.vertices.add(len(V)); me.vertices.foreach_set("co", V[:, :3].ravel()); me.loops.add(len(I)); me.loops.foreach_set("vertex_index", I.astype(np.int32)); me.polygons.add(len(I) // 3); me.polygons.foreach_set("loop_start", np.arange(0, len(I), 3, dtype=np.int32))
        mi = []; 
        for k in idx:
            m = mat(items[k]["mat"]); j = me.materials.find(m.name)
            if j < 0: me.materials.append(m); j = len(me.materials) - 1
            mi += [j] * (items[k]["ni"] // 3)
        me.polygons.foreach_set("material_index", np.array(mi, np.int32)); me.polygons.foreach_set("use_smooth", np.ones(len(mi), bool))
        uv = me.uv_layers.new(name="lm"); uv.data.foreach_set("uv", V[I, 8:10].ravel().astype(np.float32))
        a = me.color_attributes.new("col", "FLOAT_COLOR", "POINT"); a.data.foreach_set("color", np.c_[V[:, 10:13], np.ones(len(V))].astype(np.float32).ravel()); me.color_attributes.new("light", "FLOAT_COLOR", "POINT")
        me.update(calc_edges=True); me.normals_split_custom_set_from_vertices(V[:, 3:6].tolist())
        ob = bpy.data.objects.new(name, me); sc.collection.objects.link(ob); obs[name] = (ob, idx, off)
        if name[0] == "H": ob.visible_diffuse = ob.visible_glossy = ob.visible_shadow = ob.visible_transmission = False
    def lamp(p, col, pw, r):
        l = bpy.data.lights.new("l", "POINT"); l.energy = pw; l.color = col; l.shadow_soft_size = r; o = bpy.data.objects.new("l", l); o.location = p; sc.collection.objects.link(o)
    for k, z in enumerate(LAMPS):
        if on("lamps") or group == f"lamp{k}": lamp((0, EAVE_H - .84, z), C_LAMP, 0 if group == "nolamp2" and k == 2 else P_LAMP, .06)
    for k, z in enumerate(BAYS):
        if on("shops") or group == f"shop{k}": lamp((-2.62, 2.08, z), C_SHOP, P_SHOP, .035)
    return bpy, sc, obs

def bake(group, spp=256):
    import time; bpy, sc, obs = scene(group); t = time.time(); im = bpy.data.images.new("lm", AW, AH, float_buffer=True, alpha=False); im.colorspace_settings.name = "Non-Color"
    for x in bpy.data.materials:
        n = x.node_tree.nodes.new("ShaderNodeTexImage"); n.image = im; x.node_tree.nodes.active = n
    res = {}
    for name in ("L", "HL", "V", "HV"):
        ob, idx, off = obs[name]; bpy.ops.object.select_all(action="DESELECT"); ob.select_set(True); bpy.context.view_layer.objects.active = ob
        me = ob.data; me.color_attributes.active_color_index = me.color_attributes.find("light"); me.color_attributes.render_color_index = 0
        sc.cycles.samples = spp if name[-1] == "L" else spp * 2
        bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, target="IMAGE_TEXTURES" if name[-1] == "L" else "VERTEX_COLORS", margin=4, use_clear=name == "L")
        if name[-1] == "V": a = np.zeros(len(me.vertices) * 4, np.float32); me.color_attributes["light"].data.foreach_get("color", a); a = a.reshape(-1, 4)[:, :3]; [res.__setitem__(f"v{k}", a[off[j]:off[j + 1]]) for j, k in enumerate(idx)]
        else: a = np.zeros(AW * AH * 4, np.float32); im.pixels.foreach_get(a); res["lm"] = a.reshape(AH, AW, 4)[..., :3]
        print(group, name, round(time.time() - t), "s", flush=True)
    np.savez(W / f"bake_{group}.npz", **res)

def env(spp=192):
    bpy, sc, obs = scene("base"); import mathutils; cd = bpy.data.cameras.new("c"); cd.type = "PANO"; cd.panorama_type = "EQUIRECTANGULAR"; cam = bpy.data.objects.new("c", cd); sc.collection.objects.link(cam); sc.camera = cam
    cam.matrix_world = mathutils.Matrix(((0, 0, -1, 0), (0, 1, 0, 1.5), (1, 0, 0, 0), (0, 0, 0, 1))); sc.render.resolution_x, sc.render.resolution_y = 1024, 512; c = sc.cycles; c.samples = spp; c.use_denoising = True
    sc.render.image_settings.file_format = "OPEN_EXR"; sc.view_settings.view_transform = "Raw"; sc.render.filepath = str(W / "env.exr"); bpy.ops.render.render(write_still=True)

# ---------------------------------------------------------------- 仕上げ
M_LIGHT, M_ENV, M_RATIO = 4.0, 8.0, 16.0      # 明るさは平方根にして8ビットで持つ（暗い所のなめらかさを保つ）
def oidn(img):
    """ノイズ取り（Intel Open Image Denoise）。pip install pyoidn が必要"""
    import pyoidn; from pyoidn.filter import Filter; from pyoidn.device import Device
    a = np.ascontiguousarray(img, np.float32); out = np.zeros_like(a); d = Device(); d.commit(); f = Filter(d, "RTLightmap"); f.set_image("color", a, 3, a.shape[1], a.shape[0]); f.set_image("output", out, 3, a.shape[1], a.shape[0]); f.commit(); f.execute()
    return np.maximum(out, 0)

def smooth_vert(k, a, Z):
    """頂点の明るさのざらつきを、つながった頂点どうしでならす"""
    I = Z[f"i{k}"].reshape(-1, 3); n = len(a); s = np.zeros((n, 3)); c = np.zeros(n)
    for x, y in ((0, 1), (1, 2), (2, 0), (1, 0), (2, 1), (0, 2)): np.add.at(s, I[:, x], a[I[:, y]]); np.add.at(c, I[:, x], 1)
    return a * .5 + s / np.maximum(c, 1)[:, None] * .5

def gz(path, b):
    import gzip
    path.write_bytes(gzip.compress(b, 9, mtime=0))

def hidden_wall(lm, items, Z):
    """ポスターの裏の壁（普段は見えず真っ黒）を、まわりの明るさで埋める。ポスターが消える異変で黒い四角が残らないように"""
    import cv2
    mask = np.zeros((AH, AW), np.uint8)
    for k, i in enumerate(items):
        if i["unit"] != "wallR": continue
        V, I = Z[f"v{k}"], Z[f"i{k}"].reshape(-1, 3)
        for z in (BAYS[1], BAYS[4]):
            for t in I:                                  # 平らな面なので、位置→画像の場所は1次式で決まる
                P = np.c_[V[t][:, 1:3], np.ones(3)]
                if abs(np.linalg.det(P)) < 1e-6 or not V[t][:, 2].min() - .1 <= z <= V[t][:, 2].max() + .1: continue
                M = np.linalg.solve(P, V[t][:, 8:10] * [AW, AH]); q = np.array([[y, zz, 1] for y in (1.6 - .6, 1.6 + .6) for zz in (z - .425, z + .425)]) @ M; a, b = np.floor(q.min(0)).astype(int), np.ceil(q.max(0)).astype(int)
                mask[a[1]:b[1], a[0]:b[0]] = 1; break
    y, x = np.where(mask); print("hidden wall texels", len(y))
    f = np.sqrt(lm / M_LIGHT); u8 = (np.clip(f, 0, 1) * 255).astype(np.uint8)
    n, lab = cv2.connectedComponents(mask)
    for j in range(1, n):
        yy, xx = np.where(lab == j); s = np.s_[yy.min() - 6:yy.max() + 7, xx.min() - 6:xx.max() + 7]; f[s] = np.where((lab[s] == j)[..., None], cv2.GaussianBlur(cv2.inpaint(u8[s], (lab[s] == j).astype(np.uint8), 5, cv2.INPAINT_TELEA), (0, 0), 2) / 255., f[s])
    lm[:] = np.where(mask[..., None] > 0, f ** 2 * M_LIGHT, lm)

def pack():
    import cv2
    items = json.loads((W / "geo.json").read_text()); Z = np.load(W / "geo.npz"); q8 = lambda x: (np.clip(x, 0, 1) * 255 + .5).astype(np.uint8)
    wr = lambda n, im, q: cv2.imwrite(str(REAL / n), q8(im)[..., ::-1], [cv2.IMWRITE_WEBP_QUALITY, q])
    B = {}
    for g in ("base", "nolamp2", "lanterns", "shop4", "sky", "nocounter"):
        f = W / f"bake_{g}.npz"
        if f.exists(): z = dict(np.load(f)); z["lm"] = oidn(z["lm"]); B[g] = {k: (v if k == "lm" else smooth_vert(int(k[1:]), v, Z)) for k, v in z.items()}
    base = B["base"]
    if "nocounter" in B:                                 # 売り台の下など、普段は隠れて真っ黒な所には、どかしたときの明るさを入れておく
        for k, v in B["nocounter"].items(): 
            h = (base[k].max(-1) < .02) & (v.max(-1) > base[k].max(-1) * 4)
            if k == "lm": h = cv2.dilate(h.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            base[k][h] = v[h]
    hidden_wall(base["lm"], items, Z)
    wr("light.webp", np.sqrt(base["lm"][::-1] / M_LIGHT), 92)
    # 本体のデータ
    out, off = [], 0
    def put(a):
        nonlocal off
        b = a.tobytes(); b += b"\0" * (-len(b) % 4); at = off; out.append(b); off += len(b); return at
    J = []
    for k, i in enumerate(items):
        V, I = Z[f"v{k}"], Z[f"i{k}"]; p = V[:, :3].copy()
        if i["local"] is not None: X = np.array(i["X"]).reshape(4, 4).T; Y = np.linalg.inv(X); p = p @ Y[:3, :3].T + Y[:3, 3]; N = V[:, 3:6] @ X[:3, :3]; N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-9
        else: N = V[:, 3:6]
        b = lambda a: (a.min(0), np.maximum(np.ptp(a, axis=0), 1e-6)); (p0, ps), (u0, us) = b(p), b(V[:, 6:8])
        e = dict(unit=i["unit"], mat=i["mat"], cls=i["cls"], idx=i["local"], nv=len(V), ni=len(I), p0=[round(float(x), 6) for x in p0], ps=[round(float(x), 6) for x in ps], u0=[round(float(x), 5) for x in u0], us=[round(float(x), 5) for x in us])
        e["pos"] = put(np.c_[(p - p0) / ps * 65535 + .5, np.zeros(len(p))].astype(np.uint16)); e["nor"] = put(np.c_[np.round(np.nan_to_num(N) * 127), np.zeros(len(p))].astype(np.int8)); e["uv"] = put(((V[:, 6:8] - u0) / us * 65535 + .5).astype(np.uint16))
        if i["cls"] == "L": e["uv2"] = put((V[:, 8:10] * 65535 + .5).astype(np.uint16))
        if i["cls"] == "V": e["light"] = put(np.c_[q8(np.sqrt(base[f"v{k}"] / M_LIGHT)), np.full(len(V), 255)].astype(np.uint8))
        if i["mat"].get("vc"): e["col"] = put(np.c_[q8(np.sqrt(V[:, 10:13])), np.full(len(V), 255)].astype(np.uint8))
        e["ind"] = put(I.astype(np.uint16 if len(V) < 65536 else np.uint32)); J.append(e)
    gz(REAL / "hall.bin.gz", b"".join(out)); (REAL / "hall.json").write_text(json.dumps(dict(total=json.loads((W / "hall.json").read_text())["total"], light=M_LIGHT, env=M_ENV, ratio=M_RATIO, items=J), separators=(",", ":")))
    # 異変のときの光の変化（元の明るさとの比）
    tint = dict(lanterns_red=np.array([1, .10, .08]), sky_night=np.array([.10, .15, .34]))
    alt = dict(light_dead=lambda k: B["nolamp2"][k], shop_dark=lambda k: base[k] - .97 * B["shop4"][k], lanterns_red=lambda k: base[k] - B["lanterns"][k] * (1 - tint["lanterns_red"]), sky_night=lambda k: base[k] - B["sky"][k] * (1 - tint["sky_night"]), counter_gone=lambda k: B["nocounter"].get(k, base[k]))
    need = dict(light_dead="nolamp2", shop_dark="shop4", lanterns_red="lanterns", sky_night="sky", counter_gone="nocounter")
    for n, f in alt.items():
        if need[n] not in B: continue
        r = lambda k: np.clip((np.maximum(f(k), 0) + .002) / (base[k] + .002), 0, M_RATIO) / M_RATIO
        im = np.sqrt(r("lm"))[::-1].astype(np.float32); wr(f"alt_{n}.webp", cv2.resize(im, (AW // 2, AH // 2), interpolation=cv2.INTER_AREA), 88)
        gz(REAL / f"alt_{n}.bin.gz", b"".join(np.c_[q8(np.sqrt(r(f"v{k}"))), np.full(i["nv"], 255)].astype(np.uint8).tobytes() for k, i in enumerate(items) if i["cls"] == "V"))
    if (W / "env.exr").exists():
        import os; os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"; import OpenEXR
        f = OpenEXR.File(str(W / "env.exr")); c = f.channels(); e = c["RGB"].pixels if "RGB" in c else c["RGBA"].pixels[..., :3]; wr("env.webp", np.sqrt(e / M_ENV), 92)
    print("pack", [(f.name, f.stat().st_size // 1024) for f in sorted(REAL.glob("*.*"))])

if __name__ == "__main__":
    j = sys.argv[1]
    if j == "geo": geo()
    elif j == "bake": bake(sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 256)
    elif j == "env": env()
    elif j == "pack": pack()
