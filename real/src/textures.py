"""実写風の質感画像を作る（写真素材は使わず、すべて計算で作る）。
色（*_c.webp）と、凹凸の向き(R,G)＋ざらつき(B)をまとめた画像（*_n.webp）を real/tex/ に書き出す。
どの画像も端がつながる（FFT で作ったむらは周期的なので、並べても継ぎ目が出ない）。"""
import sys, numpy as np, cv2
from pathlib import Path
OUT = Path(__file__).resolve().parents[1] / "tex"; OUT.mkdir(exist_ok=True)

def noise(h, w, lo, hi, seed, slope=1.0, ax=1.0, ay=1.0):
    """lo〜hi（1枚あたりの波の数）だけを通した周期ノイズ。ax/ay を小さくすると横／縦に伸びる。平均0・標準偏差1"""
    r = np.random.default_rng(seed)
    f = np.fft.rfft2(r.standard_normal((h, w)).astype(np.float32))
    fy = np.fft.fftfreq(h)[:, None] * h / ay; fx = np.fft.rfftfreq(w)[None] * w / ax
    k = np.hypot(fx, fy); k[0, 0] = 1
    a = np.exp(-(k / hi) ** 4) * (1 - np.exp(-(k / lo) ** 4)) * k ** -slope
    a[0, 0] = 0
    n = np.fft.irfft2(f * a, s=(h, w)).astype(np.float32)
    return (n - n.mean()) / n.std()

def sm(a, b, x): t = np.clip((x - a) / max(b - a, 1e-6), 0, 1); return t * t * (3 - 2 * t)
def mix(a, b, t): return a + (b - a) * (t[..., None] if np.ndim(b) and np.ndim(t) == 2 else t)
def hexc(h): return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)], np.float32)
def blur(x, s): return cv2.GaussianBlur(np.pad(x, 64, mode="wrap"), (0, 0), s)[64:-64, 64:-64]

def save(name, c, height, rough, mpp, q=88, strength=1.0):
    """height はメートル、mpp は1画素の長さ（メートル）"""
    gx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / (2 * mpp) * strength
    gy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) / (2 * mpp) * strength
    n = 1 / np.sqrt(gx * gx + gy * gy + 1)
    N = np.stack([-gx * n * .5 + .5, gy * n * .5 + .5, np.clip(rough, 0.04, 1)], -1)   # G は上向きが正（three.js の向き）
    for k, im in (("c", c), ("n", N)):
        cv2.imwrite(str(OUT / f"{name}_{k}.webp"), (np.clip(im, 0, 1)[..., ::-1] * 255 + .5).astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, q])
    print(name, c.shape, "mean", c.mean((0, 1)).round(3))

def stone():
    """石畳 4m×4m（1m×0.5m の石を半分ずつずらす。元のゲームと同じ割り付け）"""
    S = 2048; mpp = 4 / S; y, x = np.mgrid[0:S, 0:S].astype(np.float32) * mpp
    x = x + noise(S, S, 20, 120, 1) * .0016; y = y + noise(S, S, 20, 120, 2) * .0016
    row = np.floor(y / .5).astype(int) % 8; xo = x + (row % 2) * .5; col = np.floor(xo).astype(int) % 4
    u = xo % 1; v = (y % .5)
    d = np.minimum(np.minimum(u, 1 - u), np.minimum(v, .5 - v))          # 目地までの距離
    r = np.random.default_rng(7); t = r.random((8, 4, 6)).astype(np.float32)
    T = t[row, col]
    big, mid, fine, pit = noise(S, S, 2, 14, 3), noise(S, S, 14, 90, 4), noise(S, S, 120, 700, 5, .3), noise(S, S, 60, 400, 6, .5)
    grain = noise(S, S, 300, 1000, 8, 0)
    vein = np.abs(noise(S, S, 3, 40, 9, 1.4, ay=.6)); vein = np.exp(-(vein / .035) ** 2)
    base = mix(np.broadcast_to(hexc("7f7b75"), (S, S, 3)), hexc("6f6a66"), T[..., 0]); base = mix(base, hexc("8d857b"), T[..., 1] * .6)
    c = base * (1 + .07 * big + .06 * mid + .05 * fine + .075 * grain + (T[..., 2] - .5) * .13)[..., None]
    c = mix(c, hexc("b5aca0"), vein * .10 * (T[..., 3] > .5))
    pits = sm(1.5, 2.3, pit); c *= (1 - .45 * pits)[..., None]
    edge = 1 - sm(.004, .05, d + .008 * mid); c *= (1 - .22 * edge)[..., None]               # 縁の黒ずみ
    j = 1 - sm(.0035, .0075, d); c = mix(c, hexc("2c2620") * (1 + .25 * fine)[..., None], j)
    wear = sm(-.3, 1.2, big + .4 * mid)
    h = (sm(.002, .016, d) - 1) * .006 + mid * .0005 + fine * .00016 + big * .0005 - pits * .0011 + (T[..., 4] - .5) * u * .004 + (T[..., 5] - .5) * v * .006
    rough = .50 - .15 * wear + .05 * fine + .25 * j + .2 * pits + (T[..., 2] - .5) * .1
    wet = sm(-.1, 1.5, noise(S, S, 1.5, 7, 12, 1.3) + .35 * mid + .25 * (T[..., 5] - .5)) * (1 - .3 * edge)      # しめった所: 色が濃く、よく映る
    c = c * (1 - .17 * wet)[..., None]; rough = rough + (.16 + .05 * fine + .3 * pits - rough) * wet * .9
    save("stone", c, h, np.clip(rough, .1, .95), mpp, 86)

def boards(name, W, H, mw, nb, seed, cols, gap=.004, dirt=.3, vertical=True, rough0=.5, q=88, cup=.0015):
    """板張り。vertical: 板が縦に並ぶ（木目も縦）。mw=横幅のメートル"""
    w, h = (W, H) if vertical else (H, W)
    mpp = mw / W; yy, xx = np.mgrid[0:h, 0:w].astype(np.float32); bw = w / nb
    b = np.floor(xx / bw).astype(int); u = (xx % bw) / bw; r = np.random.default_rng(seed); T = r.random((nb, 8)).astype(np.float32)[b]
    # 板ごとに違う所の木目を取り出す（縦にずらす・横にもずらす）
    def pick(a, k): return a[(yy + T[..., k] * h).astype(int) % h, (xx + (T[..., k + 1] * w)).astype(int) % w]
    warpn = pick(noise(h, w, 1.2, 9, seed + 1, 1.5, ax=1, ay=.35), 0)
    cx = u - .5 + (T[..., 2] - .5) * 1.6
    ring = cx * (6 + 7 * T[..., 3]) + warpn * .85                          # 年輪: 板目に見えるよう、ゆるく曲げる
    g1 = .5 + .5 * np.sin(ring * 6.283 * 1.6); g1 = g1 ** 2.2
    fib = pick(noise(h, w, 60, 900, seed + 2, .4, ax=1, ay=.018), 4); fib2 = pick(noise(h, w, 20, 300, seed + 3, .8, ax=1, ay=.03), 5)
    pore = sm(1.1, 2.4, pick(noise(h, w, 100, 900, seed + 4, 0, ax=1, ay=.05), 6))
    st = noise(h, w, 1.5, 12, seed + 5, 1.2, ax=1, ay=.5); mid = noise(h, w, 12, 90, seed + 6)
    A, B, D = map(hexc, cols)
    c = mix(np.broadcast_to(A, (h, w, 3)), B, np.clip(.62 * g1 + .13 * fib + .12 * fib2 + .1, 0, 1))
    c = c * (1 + .09 * fib + .06 * mid + (T[..., 7] - .5) * .34 + .05 * st)[..., None]
    c = mix(c, D, np.clip(pore * .55 + dirt * sm(.2, 2.2, st + .3 * mid), 0, .9))
    gp = gap / mpp / bw; e = np.minimum(u, 1 - u); j = 1 - sm(gp * .5, gp * .9, e) if gap else 0 * e
    c *= (1 - .3 * (1 - sm(gp, gp * 5, e)) * (gap > 0))[..., None]; c = mix(c, hexc("0c0705"), j)
    H_ = -j * .006 - g1 * .00022 + fib * .00010 - pore * .00028 - (u - .5) ** 2 * cup * 4 + (T[..., 0] - .5) * .0016
    R = rough0 + .10 * g1 + .05 * fib + .15 * pore + .07 * st * dirt + j * .4
    if not vertical: c, H_, R = np.rot90(c), np.rot90(H_), np.rot90(R)
    save(name, np.ascontiguousarray(c), np.ascontiguousarray(H_), np.ascontiguousarray(R), mpp, q)

def plaster():
    """漆喰 2m×2m: こての跡・細かい砂・薄いしみ・髪の毛ほどのひび"""
    S = 1024; mpp = 2 / S
    big, mid, tr, fine = noise(S, S, 1.5, 8, 21, 1.2), noise(S, S, 8, 50, 22), noise(S, S, 5, 60, 23, 1.1, ax=.45), noise(S, S, 150, 500, 24, .2)
    cr = np.abs(noise(S, S, 1.5, 26, 25, 1.7)); cr = np.exp(-(cr / .012) ** 2) * sm(.5, 1.3, noise(S, S, 1.5, 5, 26))
    c = np.broadcast_to(hexc("cdbd9f"), (S, S, 3)) * (1 + .035 * big + .025 * mid + .02 * tr + .022 * fine)[..., None]
    c = mix(c, hexc("8f7450"), .32 * sm(.7, 2.4, big + .5 * mid)); c = mix(c, hexc("5a4630"), cr * .5)
    save("plaster", c, tr * .0011 + mid * .0006 + fine * .00016 - cr * .001, .82 + .05 * fine - .05 * tr, mpp, 88)

def cloth():
    """藍染めの布 0.25m 四方: 織り目（色はつけず明暗だけ。のれんの色と文字は別の画像）"""
    S = 512; mpp = .25 / S; y, x = np.mgrid[0:S, 0:S]; n = 128
    a, b = np.sin(x / S * 6.283 * n), np.sin(y / S * 6.283 * n); ov = np.sign(a * b); wv = np.where(ov > 0, np.abs(a), np.abs(b))
    sl = noise(S, S, 10, 200, 31, .5, ay=.05) + noise(S, S, 10, 200, 32, .5, ax=.05)
    v = .82 + .13 * wv + .022 * sl; save("cloth", np.repeat(np.clip(v, 0, 1)[..., None], 3, 2), wv * .00012 + sl * .00005, .9 + 0 * v, mpp, 84)

def sky():
    """高窓の外の夕空（すりガラスごし・横に長い）"""
    H, W = 128, 2048; y = np.linspace(0, 1, H)[:, None] * np.ones((1, W)); cl = noise(H, W, 2, 40, 71, 1.6, ax=1, ay=.5); c2 = noise(H, W, 6, 200, 72, 1.2, ay=.3)
    c = mix(np.broadcast_to(hexc("6f6c9c"), (H, W, 3)), hexc("c98f9c"), sm(.1, .75, y)); c = mix(c, hexc("f0b486"), sm(.55, 1.05, y))
    c = mix(c, hexc("f3c8a8"), .5 * sm(.2, 1.8, cl + .35 * c2)); c = mix(c, hexc("57527c"), .35 * sm(.3, 2, -cl)); c = mix(c, hexc("cfc0bd"), .38 + 0 * y); c = c * (1 + .012 * noise(H, W, 40, 600, 73, 0))[..., None]
    cv2.imwrite(str(OUT / "sky.webp"), (np.clip(c, 0, 1)[..., ::-1] * 255).astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, 88])

J = dict(sky=sky, stone=stone, plaster=plaster, cloth=cloth,
  plank=lambda: boards("plank", 1024, 1024, 2.0, 11, 41, ("735539", "4a3423", "21170f"), vertical=False, rough0=.62, dirt=.45),        # 屋根裏の野地板
  wood=lambda: boards("wood", 2048, 1024, 2.0, 14, 51, ("6a4a33", "443022", "1a120c"), rough0=.42, dirt=.35),                          # 腰板・お店の板
  timber=lambda: boards("timber", 512, 2048, 0.5, 1, 61, ("664a33", "402d1f", "18110b"), gap=0, rough0=.45, dirt=.5, cup=0))          # 柱・梁
for k in (sys.argv[1:] or J): J[k]()
