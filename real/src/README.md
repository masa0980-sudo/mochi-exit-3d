# 実写風モードの素材の作り方

有料サービスも写真素材も使わず、すべて計算で作っている。通路の形（`index.html` の `buildHall`）・材質・灯りを変えたら、ここの手順で焼き直す。
形が変わって部品の数が合わないときは、実写風を選んだときにコンソールへその旨のエラーが出る（今の版はそのまま遊べる）。

必要な物: Python（`pip install bpy numpy opencv-python OpenEXR pyoidn cffi`）と Node.js（Playwright）。GPU は不要。

```bash
python -m http.server 8490 &                       # リポジトリ直下で
python real/src/textures.py                        # 1. 質感の画像 → real/tex/（数秒）
node real/src/export_hall.cjs work                 # 2. 今のゲームの通路を立体データで書き出す
python real/src/bake.py geo work                   # 3. 形を作り込み、光の画像の割り付けを決める
for g in base nocounter lanterns sky nolamp2 shop4; do python real/src/bake.py bake work $g 160; done   # 4. 光を計算（4コアで1つ約10分）
python real/src/bake.py env work                   # 5. 映り込み用の全周画像
python real/src/bake.py pack work                  # 6. ノイズ取りと圧縮 → real/ に書き出す
```

- 3 をやり直したら 4〜6 も必ずやり直す（光の画像の割り付けが変わるため）。1 だけなら他はそのままでよい
- `base` は全部の灯り。ほかは「灯りが変わる異変」のために、その灯りだけ（`nocounter` は売り台なし、`nolamp2` は電灯が1つ消えた状態）を別に計算したもの
