// 実写風モード。選ばれたときだけ index.html から読み込む。
// 考え方: 光と影は先に Blender で計算して画像と頂点に焼き付けてある（real/src/bake.py）。遊んでいる間は
// 光源の計算をせず、焼いた明るさ × 質感画像 ＋ 映り込み だけなので、見た目の割に軽い。
// 通路の作り・異変・判定は今の版と同じ（buildHall が作った部品を、同じ位置の作り込んだ部品へ置き換える）。
import * as THREE from "../vendor/three.module.min.js";
import { tagUnits } from "./units.js";
const BASE = new URL("./", import.meta.url).href;
const ALTS = ["light_dead", "lanterns_red", "counter_gone", "sky_night", "shop_dark"];   // 光の当たり方が変わる異変
const GAIN = 3.4;                                                                        // 焼いた明るさ → 画面の明るさ

export async function loadReal({ renderer, sharedCanvases, onProgress = () => {} }) {
  let done = 0, total = 0;
  const step = (p) => { total++; return p.then((r) => { onProgress(++done / total); return r; }); };
  const get = async (n) => { const r = await fetch(BASE + n); if (!r.ok) throw new Error(n + " " + r.status); return r; };
  const image = async (n) => createImageBitmap(await (await get(n)).blob(), { imageOrientation: "flipY", premultiplyAlpha: "none", colorSpaceConversion: "none" });
  const data = async (n) => {                            // 圧縮したデータ。配信側がすでに展開していればそのまま使う
    const b = await (await get(n)).arrayBuffer(), h = new Uint8Array(b, 0, 2);
    return h[0] === 0x1f && h[1] === 0x8b ? new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer() : b;
  };
  const aniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  const tex = async (n, srgb, repeat, mip = true) => {
    const t = new THREE.Texture(await step(image(n))); t.flipY = false; t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
    if (repeat) { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = aniso; }
    if (!mip) { t.generateMipmaps = false; t.minFilter = THREE.LinearFilter; }
    t.needsUpdate = true; t.userData.shared = true; return t;
  };
  const names = ["stone", "timber", "wood", "plank", "plaster", "cloth"], T = {};
  const [meta, bin, light, envBmp, sky] = await Promise.all([step(get("hall.json").then((r) => r.json())), step(data("hall.bin.gz")), tex("light.webp", false, false, false), step(image("env.webp")), tex("tex/sky.webp", true, true),
    ...names.flatMap((n) => [n !== "cloth" && tex(`tex/${n}_c.webp`, true, true).then((t) => { T[n] = t; }), tex(`tex/${n}_n.webp`, false, true).then((t) => { T[n + "N"] = t; })])]);
  T.clothN.repeat.set(8, 3); T.sky = sky; sky.repeat.set(1 / 3, 1);

  // ---- 映り込み用の全周画像（明るさは平方根で入っているので戻す）
  const env = (() => {
    const c = document.createElement("canvas"); c.width = envBmp.width; c.height = envBmp.height; const x = c.getContext("2d", { willReadFrequently: true }); x.drawImage(envBmp, 0, 0);
    const d = x.getImageData(0, 0, c.width, c.height).data, f = new Uint16Array(d.length);
    for (let i = 0; i < d.length; i += 4) { for (let k = 0; k < 3; k++) f[i + k] = THREE.DataUtils.toHalfFloat((d[i + k] / 255) ** 2 * meta.env * GAIN); f[i + 3] = THREE.DataUtils.toHalfFloat(1); }
    const t = new THREE.DataTexture(f, c.width, c.height, THREE.RGBAFormat, THREE.HalfFloatType); t.mapping = THREE.EquirectangularReflectionMapping; t.minFilter = t.magFilter = THREE.LinearFilter; t.needsUpdate = true;
    const g = new THREE.PMREMGenerator(renderer), r = g.fromEquirectangular(t).texture; t.dispose(); r.userData.shared = true; return r;
  })();
  const one = new THREE.DataTexture(new Uint8Array([64, 64, 64, 255]), 1, 1); one.needsUpdate = true;     // 比 1（√(1/16)=0.25）

  // ---- 床の映り込み（床を鏡にした景色を小さく描いておき、ぼかして重ねる）
  const mirror = new THREE.WebGLRenderTarget(512, 512, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
  const mirrorCam = new THREE.PerspectiveCamera(), U = { uMirror: { value: mirror.texture }, uMirrorOn: { value: 0 }, uRes: { value: new THREE.Vector2(1, 1) } };

  // ---- 材質
  const HEAD_V = `
    varying vec3 vWP; varying vec3 vWN;
    #ifdef R_LM
      attribute vec2 aLm; varying vec2 vL;
    #else
      attribute vec4 aLight; varying vec3 vL;
      #ifdef R_ALT
        attribute vec4 aAlt;
      #endif
    #endif
    #ifdef R_COL
      attribute vec4 aCol; varying vec3 vC;
    #endif`;
  const HEAD_F = `
    varying vec3 vWP; varying vec3 vWN; uniform sampler2D uLight, uAlt, uMirror; uniform float uMirrorOn, uRough; uniform vec2 uRes;
    #ifdef R_LM
      varying vec2 vL;
    #else
      varying vec3 vL;
    #endif
    #ifdef R_COL
      varying vec3 vC;
    #endif
    vec3 rBaked() {
      #ifdef R_LM
        vec3 l = texture2D(uLight, vL).rgb, a = texture2D(uAlt, vL).rgb; return l * l * a * a * ${(meta.light * meta.ratio * GAIN).toFixed(3)};
      #else
        return vL * ${(meta.light * GAIN).toFixed(3)};
      #endif
    }
    // 近くの灯り2つ（通路は前後の電灯、お店の中は電球）。1つだけだと、境目で照り返しが急に切り替わって線が見える
    const vec3 SHOP = vec3(-2.62, 2.08, 1.3);
    vec3 rLampA(vec3 p) { return p.x < -2.02 ? vec3(SHOP.xy, clamp(round((p.z - 1.3) / 2.6), -5.0, 4.0) * 2.6 + 1.3) : vec3(0.0, 2.56, clamp(floor(p.z / 5.2), -2.0, 1.0) * 5.2); }
    vec3 rLampB(vec3 p) { return p.x < -2.02 ? rLampA(p) : rLampA(p) + vec3(0.0, 0.0, 5.2); }`;
  const ALT = new WeakMap();                            // 材質 → 光の変化の画像（L の材質だけが使う）
  function patch(m, { lm, col, floor, rough = 1, flat }) {
    m.defines = Object.assign(m.defines || {}, lm ? { R_LM: 1 } : {}, col ? { R_COL: 1 } : {}, floor ? { R_FLOOR: 1 } : {}, flat ? {} : { R_NR: 1 });
    const alt = { value: one }; ALT.set(m, alt);
    m.onBeforeCompile = (s) => {
      Object.assign(s.uniforms, U, { uLight: { value: light }, uAlt: alt, uRough: { value: rough } });
      s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>" + HEAD_V).replace("#include <project_vertex>", `#include <project_vertex>
        vWP = (modelMatrix * vec4(transformed, 1.0)).xyz; vWN = mat3(modelMatrix) * objectNormal;
        #ifdef R_LM
          vL = aLm;
        #else
          vL = aLight.rgb * aLight.rgb;
          #ifdef R_ALT
            vL *= aAlt.rgb * aAlt.rgb * ${meta.ratio.toFixed(1)};
          #endif
        #endif
        #ifdef R_COL
          vC = aCol.rgb * aCol.rgb;
        #endif`);
      s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>" + HEAD_F)
        .replace("#include <color_fragment>", `
          #ifdef R_COL
            diffuseColor.rgb *= vC;
          #endif`)
        .replace("#include <roughnessmap_fragment>", `float roughnessFactor = roughness;
          #ifdef R_NR
            vec3 nr = texture2D(normalMap, vNormalMapUv).xyz; roughnessFactor = clamp(nr.z * uRough, 0.06, 1.0);
          #endif`)
        .replace("#include <normal_fragment_maps>", `
          vec3 nGeo = normal;
          #ifdef R_NR
            vec2 nxy = (nr.xy * 2.0 - 1.0) * normalScale; normal = normalize(tbn * vec3(nxy, sqrt(max(0.05, 1.0 - dot(nxy, nxy)))));
          #endif`)
        .replace("#include <lights_fragment_begin>", `
          vec3 geometryPosition = -vViewPosition, geometryNormal = normal, geometryViewDir = normalize(vViewPosition), geometryClearcoatNormal = vec3(0.0);
          vec3 baked = rBaked(), tA = rLampA(vWP) - vWP, tB = rLampB(vWP) - vWP; float dA = dot(tA, tA), dB = dot(tB, tB), d2 = min(dA, dB);
          vec3 Lv = normalize((viewMatrix * vec4(tA / (dA * dA) + tB / (dB * dB), 0.0)).xyz);
          float ndl = dot(normal, Lv), gdl = dot(nGeo, Lv);
          vec3 lit = baked * mix(1.0, clamp((max(ndl, 0.0) + 0.3) / (max(gdl, 0.0) + 0.3), 0.35, 1.9), 0.85);      // 焼いた明るさに、細かい凹凸の陰影を足す
          float lum = dot(baked, vec3(0.3333));
          reflectedLight.indirectDiffuse += lit * material.diffuseColor;
          float expect = max(gdl, 0.0) * 2.4 / (d2 + 0.6) + 0.05, open = clamp(lum / (expect * ${GAIN.toFixed(1)}) * 1.4, 0.0, 1.0);                 // 影の中では照り返しを出さない
          for (int i = 0; i < 2; i++) { if (i == 1 && vWP.x < -2.02) break; vec3 t = i == 0 ? tA : tB; float d = dot(t, t); vec3 l = normalize((viewMatrix * vec4(t, 0.0)).xyz); float nl = dot(normal, l);
            if (nl > 0.0) reflectedLight.directSpecular += BRDF_GGX(l, geometryViewDir, normal, material) * nl * vec3(1.0, 0.8, 0.58) * open * (vWP.x < -2.02 ? 1.0 : 1.0 - smoothstep(3.4, 5.2, abs(t.z))) * ${(GAIN * 7.5).toFixed(2)} / (d + 0.4); }
          vec3 irradiance = vec3(0.0), radiance = vec3(0.0), iblIrradiance = vec3(0.0), clearcoatRadiance = vec3(0.0);`)
        .replace("#include <lights_fragment_maps>", `
          { vec3 r = reflect(-geometryViewDir, geometryNormal); r = normalize(mix(r, geometryNormal, material.roughness * material.roughness)); r = inverseTransformDirection(r, viewMatrix);
            // 通路の幅と高さに合わせて映り込みの位置を直す
            vec3 q = vec3(vWP.x, vWP.y, vWP.z - round(vWP.z / 5.2) * 5.2), hi = vec3(2.0, 3.7, 13.0), lo = vec3(-2.0, 0.0, -13.0);
            if (q.x > -2.02) { vec3 a = (hi - q) / r, b = (lo - q) / r, c = max(a, b); r = q + r * max(0.05, min(min(c.x, c.y), c.z)) - vec3(0.0, 1.5, 0.0); }
            float so = clamp(lum * 1.1 / ${GAIN.toFixed(1)} * 3.2 + 0.08, 0.0, 1.0);
            radiance = textureCubeUV(envMap, normalize(r), material.roughness).rgb * so;
            #ifdef R_FLOOR
              if (uMirrorOn < 0.5) radiance *= smoothstep(2.6, 1.7, abs(q.z)) * 0.75 + 0.25;                  // 繰り返しの境目をぼかす
            #endif
            #ifdef R_FLOOR
              if (uMirrorOn > 0.5) { vec2 p = gl_FragCoord.xy / uRes; p.y = 1.0 - p.y; vec3 nv = normal - nGeo; p += nv.xy * 0.22;
                float lod = clamp(material.roughness * 5.5 + 0.5, 0.0, 5.0), o = 0.0011 * exp2(lod); vec3 m = textureLod(uMirror, p, lod).rgb * 0.4 + 0.15 * (textureLod(uMirror, p + vec2(o, 0.0), lod).rgb + textureLod(uMirror, p - vec2(o, 0.0), lod).rgb + textureLod(uMirror, p + vec2(0.0, o * 1.8), lod).rgb + textureLod(uMirror, p - vec2(0.0, o * 1.8), lod).rgb);
                radiance = min(m, vec3(4.0)) * 2.6; }
            #endif
          }`);
    };
    m.customProgramCacheKey = () => "real" + JSON.stringify(m.defines);
    return m;
  }
  const cvTex = (cv) => { const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = aniso; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.userData.shared = true; return t; };
  const C = sharedCanvases(), CV_CACHE = new Map();
  const canvasTex = (path) => { if (!CV_CACHE.has(path)) CV_CACHE.set(path, cvTex(path.startsWith("shop.") || path === "shopMenuAlt" ? shopBack(path) : path.split(".").reduce((o, k) => o[k], C))); return CV_CACHE.get(path); };
  // お店の奥の壁: 板張り＋品書きの札（札の文字は今の版の画像から写す）
  function shopBack(path) {
    const src = path === "shopMenuAlt" ? C.shopMenuAlt : C.shop[+path.slice(5)], c = document.createElement("canvas"); c.width = c.height = 1024; const x = c.getContext("2d");
    x.drawImage(T.wood.image, 0, 0, 2048, 1024, 0, 0, 846, 384); x.drawImage(T.wood.image, 0, 0, 2048, 1024, 846, 0, 846, 384); x.drawImage(T.wood.image, 0, 0, 2048, 1024, 0, 384, 846, 384); x.drawImage(T.wood.image, 0, 0, 2048, 1024, 846, 384, 846, 384); x.drawImage(T.wood.image, 0, 0, 2048, 512, 0, 768, 846, 256); x.drawImage(T.wood.image, 0, 0, 2048, 512, 846, 768, 846, 256);
    x.globalCompositeOperation = "color-dodge"; x.fillStyle = "#6a5c4c"; x.fillRect(0, 0, 1024, 1024); x.globalCompositeOperation = "source-over";
    const X0 = 56, X1 = 276, Y0 = 112, Y1 = 424;
    // 札だけを写す: 札は 3 枚。枠の色（こげ茶の地）との差で切り抜く
    const t = document.createElement("canvas"); t.width = X1 - X0; t.height = Y1 - Y0; const q = t.getContext("2d", { willReadFrequently: true }); q.drawImage(src, X0, Y0, t.width, t.height, 0, 0, t.width, t.height);
    const d = q.getImageData(0, 0, t.width, t.height), w = t.width, h = t.height, col = []; const isTag = (i) => d.data[i] - d.data[i + 2] < 95 && d.data[i] > 150 && d.data[i + 1] > 125;
    for (let u = 0; u < w; u++) { let n = 0; for (let v = 0; v < h; v++) if (isTag((v * w + u) * 4)) n++; col.push(n > h * 0.45); }
    let a = -1; for (let u = 0; u <= w; u++) { if (col[u] && a < 0) a = u; if (!col[u] && a >= 0) { if (u - a > 24) { let v0 = 0, v1 = h - 1; const um = a + 4; while (v0 < h && !isTag((v0 * w + um) * 4)) v0++; while (v1 > 0 && !isTag((v1 * w + um) * 4)) v1--;
      x.shadowColor = "#000b"; x.shadowBlur = 9; x.shadowOffsetX = 3; x.shadowOffsetY = 5; x.drawImage(t, a, v0, u - a, v1 - v0 + 1, X0 + a, Y0 + v0, u - a, v1 - v0 + 1); x.shadowColor = "transparent"; } a = -1; } }
    return c;
  }
  // 提灯: 中の灯りで真ん中が明るい和紙。竹ひごの影と墨の文字
  const lanternTex = cvTex((() => {
    const c = document.createElement("canvas"); c.width = 1024; c.height = 512; const x = c.getContext("2d"), g = x.createLinearGradient(0, 0, 0, 512);
    [[0, "#3a0f04"], [0.07, "#a5400f"], [0.25, "#f08a34"], [0.45, "#ffc476"], [0.62, "#ffb662"], [0.82, "#e87a28"], [0.94, "#97380c"], [1, "#2c0a03"]].forEach(([p, k]) => g.addColorStop(p, k)); x.fillStyle = g; x.fillRect(0, 0, 1024, 512);
    let s = 7; const r = () => (s = (s * 16807) % 2147483647) / 2147483647;
    for (let k = 0; k < 2600; k++) { x.strokeStyle = r() > 0.5 ? `rgba(255,236,200,${r() * 0.10})` : `rgba(90,30,5,${r() * 0.10})`; x.lineWidth = 0.6 + r(); const a = r() * 1024, b = r() * 512; x.beginPath(); x.moveTo(a, b); x.quadraticCurveTo(a + (r() - 0.5) * 30, b + (r() - 0.5) * 20, a + (r() - 0.5) * 60, b + (r() - 0.5) * 26); x.stroke(); }
    x.fillStyle = "#1c0b05"; x.font = '900 190px "Hiragino Mincho ProN","Yu Mincho","Noto Serif JP",serif'; x.textAlign = "center"; x.textBaseline = "middle"; [0, 1].forEach((k) => { x.fillText("も", 170 + k * 512, 262); x.fillText("ち", 345 + k * 512, 262); });
    for (let k = 0; k < 10; k++) { const y = 28 + k * 50.6; x.fillStyle = "rgba(70,22,4,.5)"; x.fillRect(0, y - 2, 1024, 3.4); x.fillStyle = "rgba(255,226,170,.16)"; x.fillRect(0, y + 2, 1024, 7); }
    return c; })());

  const SHARED = new Map();                              // 異変が触らない単位の材質は、通路を作り直しても使い回す
  function makeMat(it) {
    const m = it.mat, lm = it.cls === "L", dbl = m.double ? THREE.DoubleSide : THREE.FrontSide;
    if (m.tex === "sky") return new THREE.MeshBasicMaterial({ map: T.sky, fog: false });
    if (m.tex === "bulb") return new THREE.MeshBasicMaterial({ color: 0xfff1cc, fog: false });
    if (m.tex === "lantern") {
      const b = new THREE.MeshBasicMaterial({ map: lanternTex });
      b.onBeforeCompile = (s) => {                       // 中の電球が透ける: 正面ほど明るく、ふちほど暗い
        s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nvarying vec3 vN, vP;").replace("#include <project_vertex>", "#include <project_vertex>\nvN = normalMatrix * normal; vP = -mvPosition.xyz;");
        s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>\nvarying vec3 vN, vP;").replace("#include <opaque_fragment>", "float f = abs(dot(normalize(vN), normalize(vP))); outgoingLight *= mix(0.42, 1.25, f * f);\n#include <opaque_fragment>");
      }; return b;
    }
    const o = { color: new THREE.Color().setRGB(...m.tint), roughness: Math.max(0.05, m.rough), metalness: m.metal || 0, side: dbl, envMap: env, envMapIntensity: 1 };
    if (m.glass) { Object.assign(o, { transparent: true, opacity: 0.16, depthWrite: false, roughness: 0.04, color: 0xdfeef0 }); const g = patch(new THREE.MeshStandardMaterial(o), { lm, flat: true }); g.userData.glass = true; return g; }
    const wood = T[m.tex + "N"];
    if (wood) { o.map = T[m.tex]; o.normalMap = wood; }
    else if (m.tex.startsWith("cv:")) { o.map = canvasTex(m.tex.slice(3)); if (m.detail) { o.normalMap = T.clothN; o.color.multiply(new THREE.Color().setRGB(0.95, 0.82, 0.68)); } if (m.tex === "cv:felt") o.color.multiplyScalar(0.62); if (/^cv:shop\.\d/.test(m.tex)) o.roughness = 0.6; }
    return patch(new THREE.MeshStandardMaterial(o), { lm, col: !!m.vc, floor: m.tex === "stone", flat: !o.normalMap, rough: m.rough });
  }

  // ---- 形
  const geos = meta.items.map((it) => {
    const g = new THREE.BufferGeometry(), at = (T_, off, n, size, norm) => new THREE.BufferAttribute(new T_(bin, off, n), size, norm);
    const p = new Uint16Array(bin, it.pos, it.nv * 4), P = new Float32Array(it.nv * 3), u = new Uint16Array(bin, it.uv, it.nv * 2), V = new Float32Array(it.nv * 2);
    for (let i = 0; i < it.nv; i++) { for (let k = 0; k < 3; k++) P[i * 3 + k] = it.p0[k] + p[i * 4 + k] / 65535 * it.ps[k]; for (let k = 0; k < 2; k++) V[i * 2 + k] = it.u0[k] + u[i * 2 + k] / 65535 * it.us[k]; }
    g.setAttribute("position", new THREE.BufferAttribute(P, 3)); g.setAttribute("uv", new THREE.BufferAttribute(V, 2)); g.setAttribute("normal", at(Int8Array, it.nor, it.nv * 4, 4, true));
    if (it.uv2 !== undefined) g.setAttribute("aLm", at(Uint16Array, it.uv2, it.nv * 2, 2, true)); if (it.light !== undefined) g.setAttribute("aLight", at(Uint8Array, it.light, it.nv * 4, 4, true)); if (it.col !== undefined) g.setAttribute("aCol", at(Uint8Array, it.col, it.nv * 4, 4, true));
    g.setIndex(at(it.nv < 65536 ? Uint16Array : Uint32Array, it.ind, it.ni, 1)); g.userData.shared = true; return g;
  });

  // ---- 光の当たり方が変わる異変のデータ（始まってから裏で読む）
  const alt = {};
  const altReady = (async () => { for (const id of ALTS) { try {
    const [t, b] = await Promise.all([tex(`alt_${id}.webp`, false, false, false), data(`alt_${id}.bin.gz`)]); let off = 0;
    alt[id] = { tex: t, g: [], v: meta.items.map((it) => { if (it.cls !== "V") return null; const a = new THREE.BufferAttribute(new Uint8Array(b, off, it.nv * 4), 4, true); off += it.nv * 4; return a; }) };
  } catch (e) { console.warn("alt", id, e); } } })();

  function realize(s) {
    const g = s.group, unit = new Map(), meshes = []; tagUnits(s, (o, u) => o && o.traverse((m) => unit.set(m, u)), C);
    g.traverse((m) => { if (m.isMesh) meshes.push(m); });
    if (meshes.length !== meta.total) throw new Error(`通路の部品の数が焼き付けたときと違う（${meshes.length} / ${meta.total}）。real/src/README.md の手順で焼き直す`);
    const N = {}, un = (u) => (N[u] = N[u] || new THREE.Group()), local = new Set(); s.realMeshes = [];
    const sharedUnit = new Map();
    meta.items.forEach((it, k) => {
      const key = JSON.stringify(it.mat) + it.cls; let mt;
      if (it.unit === "static") { if (!SHARED.has(key)) { const m = makeMat(it); m.userData.shared = true; SHARED.set(key, m); } mt = SHARED.get(key); }
      else { const uk = it.unit + key; if (!sharedUnit.has(uk)) sharedUnit.set(uk, makeMat(it)); mt = sharedUnit.get(uk); }
      let m; if (it.unit[0] === "@") { const o = meshes[it.idx]; if (local.has(o)) { m = new THREE.Mesh(geos[k], mt); o.add(m); } else { m = o; o.geometry = geos[k]; o.material = mt; local.add(o); } }
      else { m = new THREE.Mesh(geos[k], mt); m.matrixAutoUpdate = false; un(it.unit).add(m); }
      if (mt.userData.glass) m.renderOrder = 2; s.realMeshes.push([m, k]);
    });
    meshes.forEach((m) => { const u = unit.get(m) || "static"; if (u !== "keep" && !local.has(m)) { if (m.isInstancedMesh) m.dispose(); m.removeFromParent(); } });
    for (const u in N) if (u[0] !== "x") g.add(N[u]);
    // 異変が触る参照を、新しい部品へつなぎ替える
    const kid = (u) => N[u].children[0]; s.wallR = kid("wallR"); s.skyMat = kid("sky").material; s.lanternMat = kid("lantern").material;
    N.xlantern.children.forEach((m) => { if (m.material.isMeshBasicMaterial) m.material = s.lanternMat; }); s.extraLantern.attach(N.xlantern);
    s.shops.forEach((sh, i) => { sh.pole = N.noren; const all = N.noren.children;
      if (i === 2) { sh.noren = N.noren2.children; sh.norenMat = kid("noren2").material; } else if (i === 3) sh.noren = [all[0], sh.noren[1], ...all]; else sh.noren = all; });
    N.counter3.add(N.skewer); s.shops[3].counter = N.counter3; s.shops[3].goods = [{ userData: { skewers: [[], [N.skewer], []] } }]; s.shops[1].goods = [N.goods1];
    s.shops[4].backMat = kid("back4").material; s.shops[7].backMat = kid("back7").material;
    const blob = (x, z, sx, sz) => { const b = new THREE.Mesh(BLOB, new THREE.MeshBasicMaterial({ map: blobTex, transparent: true, depthWrite: false })); b.position.set(x, 0.005, z); b.scale.set(sx, 1, sz); return b; };
    s.barrel = N.xbarrel; s.barrel.add(blob(-0.35, -4.6, 1.15, 1.15)); s.extraPillar = N.xpillar; s.extraPillar.add(blob(1.86, meta.pz ?? 3.9, 0.5, 0.6)); s.oddStone = N.xstone;
    [s.barrel, s.extraPillar, s.oddStone].forEach((o) => { o.visible = false; g.add(o); });
    s.puddle.material = PUDDLE; s.puddle.position.y = 0.004;
    s.dust.pts.material.opacity = 0.28; s.lampHalos.forEach((h) => { h.material.opacity = 0.5; h.scale.setScalar(1.25); }); s.lanternHalos.forEach((h) => { h.material.opacity = 0.2; h.scale.setScalar(1.1); });
    s.scene.background.set(0x090605); s.scene.fog = new THREE.Fog(0x0d0907, 12, 34);
    g.traverse((m) => { if (m.isMesh && m.material.isMeshBasicMaterial && m.material.transparent && !m.material.map) m.material.color.set(0x090605); });     // 奥の暗幕も同じ色に
  }
  const BLOB = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2); BLOB.userData.shared = true; const blobTex = cvTex(C.blob);
  const PUDDLE = patch(new THREE.MeshStandardMaterial({ color: 0x0b0a09, roughness: 0.04, envMap: env, transparent: true, opacity: 0.86 }), { floor: true, flat: true }); PUDDLE.userData.shared = true;

  function finish(s, id) {                               // 異変を当てたあとに呼ぶ
    s.skyMat.color.multiplyScalar(1.25); s.lanternMat.color.multiplyScalar(id === "lanterns_red" ? 1.9 : 1.55);
    s.panels.forEach((p) => { const c = p.material.color; if (c.r > 0.3) c.multiplyScalar(1.7); });      // 明るくしすぎると白く飛んで、灯りの色の違いが見えなくなる
    if (id === "wall_red") s.wallR.material.color.lerp(new THREE.Color(1, 1, 1), 0.45);
    if (id === "menu_text") s.shops[7].backMat.map = canvasTex("shopMenuAlt");
    s.shops[4].backMat.color.setScalar(1);
    const A = alt[id]; s.realAlt = A ? A.tex : one; s.lights.forEach((l) => { l.intensity *= 2.2; l.color.lerp(new THREE.Color(1, 1, 1), 0.5); });      // 元の光源は、もちだけを照らす（通路は焼いた明るさ）
    s.scene.traverse((o) => { if (o.isHemisphereLight) o.intensity = 1.7; });
    for (const [m, k] of s.realMeshes) {
      const it = meta.items[k]; if (it.cls === "E") continue;
      if (A && it.cls === "V") { if (!A.g[k]) { const g = A.g[k] = new THREE.BufferGeometry(); Object.assign(g.attributes, m.geometry.attributes, { aAlt: A.v[k] }); g.index = m.geometry.index; g.userData.shared = true; } m.geometry = A.g[k]; m.material = altMat(m.material); }
    }
  }
  const altMats = new WeakMap();
  function altMat(m) { if (!altMats.has(m)) { const o = { ...m.defines, R_ALT: 1 }, c = m.clone(); c.defines = o; c.onBeforeCompile = m.onBeforeCompile; c.customProgramCacheKey = () => "real" + JSON.stringify(o); c.userData.shared = true; altMats.set(m, c); } return altMats.get(m); }

  let mirrorWanted = true;
  const size = new THREE.Vector2(), flip = new THREE.Matrix4().makeScale(1, -1, 1);
  function render(s, camera) {
    for (const [m] of s.realMeshes) { const a = ALT.get(m.material); if (a) a.value = s.realAlt; }      // 材質は通路どうしで共有しているので、描く直前に入れる
    renderer.getDrawingBufferSize(size); U.uRes.value.copy(size); U.uMirrorOn.value = 0;
    if (mirrorWanted) {
      const w = Math.min(1024, Math.round(size.x / 2)), h = Math.min(1024, Math.round(size.y / 2)); if (mirror.width !== w || mirror.height !== h) mirror.setSize(w, h);
      camera.updateMatrixWorld(); mirrorCam.matrixAutoUpdate = false; mirrorCam.projectionMatrix.copy(camera.projectionMatrix);
      // 床（y=0）で上下を返したカメラ。返すと面の裏表も逆になるので、画面の縦にも返して元に戻す（使うときに上下を読み替える）
      mirrorCam.matrixWorld.copy(flip).multiply(camera.matrixWorld).multiply(flip); mirrorCam.matrixWorldInverse.copy(mirrorCam.matrixWorld).invert(); mirrorCam.matrixWorldAutoUpdate = false;
      mirrorCam.projectionMatrixInverse.copy(mirrorCam.projectionMatrix).invert();
      const hide = []; s.scene.traverse((o) => { if (o.visible && (o === s.dust.pts || o.isSprite || (o.isMesh && o.material.defines && o.material.defines.R_FLOOR))) { hide.push(o); o.visible = false; } });
      const tm = renderer.toneMapping, prev = renderer.getRenderTarget(); renderer.toneMapping = THREE.NoToneMapping; renderer.setRenderTarget(mirror); renderer.render(s.scene, mirrorCam); renderer.setRenderTarget(prev); renderer.toneMapping = tm;
      hide.forEach((o) => { o.visible = true; }); U.uMirrorOn.value = 1;
    }
    renderer.render(s.scene, camera);
  }
  return { realize, finish, render, altReady, exposure: 1.0, setMirror: (v) => { mirrorWanted = v; }, get mirror() { return mirrorWanted; } };
}
