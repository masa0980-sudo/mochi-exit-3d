// 実写風モード: 通路の部品を「どの単位で描くか」に分ける（書き出し export_hall.cjs と、ゲーム中の real.js の両方が使う）。
// 異変が触る部品だけを別の単位にし、残りは "static" にまとめて少ない回数で描く。
//   keep  … 元のまま描く（奥の暗幕・出口の番号など）    drop … 実写風では描かない（にせの影など）
//   @name … 位置や向きを異変が変えるので、元の部品の中の座標のまま1つずつ置き換える
export function tagUnits(s, tag, C) {
  const map = (m) => m.material && m.material.map && m.material.map.image;
  s.group.traverse((m) => {
    if (!m.isMesh) return;
    if (m.material.isMeshBasicMaterial && m.material.transparent) tag(m, map(m) === C.shade ? "drop" : "keep");
    else if (m.material === s.skyMat) tag(m, "sky"); else if (m.material === s.lanternMat) tag(m, "lantern");
  });
  tag(s.wallR, "wallR");
  s.shops.forEach((sh, i) => {
    sh.noren.forEach((m, k) => tag(m, i === 3 && k === 1 ? "@noren3" : i === 2 ? "noren2" : "noren")); tag(sh.pole, "noren");
    if (i === 4 || i === 7) tag(sh.backMat && s.group.children.find((m) => m.material === sh.backMat), "back" + i);
  });
  tag(s.shops[3].counter, "counter3"); s.shops[1].goods.forEach((g) => tag(g, "goods1"));
  s.shops[3].goods.find((g) => g.userData.skewers).userData.skewers[1].forEach((m) => tag(m, "skewer"));
  s.posters.forEach((p, i) => { if (i < 2) tag(p, "@poster" + i); });
  tag(s.doors[0], "@door0"); tag(s.doorKnobs[1], "@knob1");
  s.panels.forEach((m, i) => tag(m, "@panel" + i));
  s.furin.forEach((f, i) => tag(f, "@furin" + i));                 // 風で揺れる
  tag(s.extraLantern, "xlantern"); tag(s.extraPillar, "xpillar"); tag(s.oddStone, "xstone"); tag(s.barrel, "xbarrel");
  [s.mochi, s.mochi2, s.puddle].forEach((o) => tag(o, "keep"));
  s.sign.traverse((m) => { if (m.isMesh && m.material === s.signMat) tag(m, "keep"); });
}
