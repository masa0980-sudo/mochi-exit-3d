// 今のゲームの通路（buildHall）を立体データとして書き出す → bake.py が読む。
// 使い方: node export_hall.cjs <出力フォルダ>（リポジトリ直下を http://localhost:8490 で配信しておく）
const { chromium } = require("playwright"), fs = require("fs"), path = require("path");
(async () => {
  const out = process.argv[2], url = process.argv[3] || "http://localhost:8490/index.html"; fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const p = await b.newPage({ viewport: { width: 640, height: 400 } }); p.on("pageerror", (e) => { console.log(e.message); process.exitCode = 1; });
  await p.goto(url); await p.waitForFunction(() => window.__exit3d);
  const r = await p.evaluate(async () => {
    const { tagUnits } = await import(new URL("real/units.js", location.href).href);
    const { buildHall, sharedCanvases, THREE } = window.__exit3d.dev, C = sharedCanvases(), s = buildHall(0), g = s.group; g.updateMatrixWorld(true);
    const name = new Map(), walk = (v, k) => { if (v instanceof HTMLCanvasElement) name.set(v, k); else if (v && typeof v === "object") for (const [i, x] of Object.entries(v)) walk(x, k ? `${k}.${i}` : i); }; walk(C, "");
    const unit = new Map(), tag = (o, u) => o && o.traverse((m) => unit.set(m, u));
    tagUnits(s, tag, C);
    const bin = [], meshes = []; let off = 0;
    const push = (a) => { const f = new Float32Array(a); bin.push(f); const at = off; off += f.length; return [at, f.length]; };
    let idx = -1;
    g.traverse((m) => {
      if (!m.isMesh) return; idx++;
      const u = unit.get(m) || "static", mt = m.material; if (u === "keep" || u === "drop") return;
      const mats = m.isInstancedMesh ? Array.from({ length: m.count }, (_, k) => { const t = new THREE.Matrix4(); m.getMatrixAt(k, t); return t.premultiply(m.matrixWorld); }) : [m.matrixWorld];
      const geo = m.geometry.index ? m.geometry.toNonIndexed() : m.geometry, t = mt.map, rep = t ? [t.repeat.x, t.repeat.y] : [1, 1];
      const uv = Float32Array.from(geo.attributes.uv.array, (v, i) => v * rep[i % 2]);
      meshes.push({ idx, unit: u, type: m.geometry.type, mats: mats.map((x) => x.elements.slice()), pos: push(geo.attributes.position.array), nor: push(geo.attributes.normal.array), uv: push(uv),
        col: geo.attributes.color ? push(geo.attributes.color.array) : null,
        mat: { map: t ? name.get(t.image) || "?" : null, em: !!mt.emissiveMap, basic: !!mt.isMeshBasicMaterial, color: mt.color.toArray(), rough: mt.roughness ?? 1, metal: mt.metalness ?? 0, side: mt.side, vc: !!mt.vertexColors, tr: !!mt.transparent, op: mt.opacity } });
    });
    const all = new Float32Array(off); let o = 0; bin.forEach((f) => { all.set(f, o); o += f.length; });
    const u8 = new Uint8Array(all.buffer); let str = ""; for (let i = 0; i < u8.length; i += 32768) str += String.fromCharCode.apply(null, u8.subarray(i, i + 32768));
    const imgs = {}; for (const [c, k] of name) if (c && c.toDataURL) imgs[k] = c.toDataURL("image/png");
    return { meshes, total: idx + 1, bin: btoa(str), imgs };
  });
  fs.writeFileSync(path.join(out, "hall.json"), JSON.stringify({ meshes: r.meshes, total: r.total })); fs.writeFileSync(path.join(out, "hall.bin"), Buffer.from(r.bin, "base64"));
  for (const [k, v] of Object.entries(r.imgs)) fs.writeFileSync(path.join(out, k + ".png"), Buffer.from(v.split(",")[1], "base64"));
  const cnt = {}; r.meshes.forEach((m) => { const k = m.unit + "|" + m.mat.map; (cnt[k] = cnt[k] || [0, 0]); cnt[k][0]++; cnt[k][1] += m.pos[1] / 9 * m.mats.length; });
  console.log(r.total, r.bin.length, cnt); await b.close();
})();
