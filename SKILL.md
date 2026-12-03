---
name: clbs-youtube-edit
version: 2.0.0
description: 顔出しHeyGenアバター動画（VSL・ウェビナー・YouTube本編）を、無発音タグ付き台本から自動編集して「Premiere Pro XML」と「ほぼ完成形のMP4（テロップ・見出し焼き込み済み）」を一気に書き出すスキル。文間の沈黙を非対称ジェットカット（喋り終わりに余韻を残す）し、stable-ts強制アライメント（無ければWhisper×台本のdifflib照合）で無発音タグ（見出し/スライド/ピクチャー/モーション/Bロール/ボード/カムリターン）の位置を逆算、スライド＋右上角丸ワイプ・左ピクチャー・全画面Bロール/モーション・左上見出しバー・下端デザインテロップを自動合成し、出荷前QA（qa_sync.py）まで行う。「YouTube動画編集」「顔出し動画を編集」「アバター動画編集」「HeyGen動画編集」「ジェットカット」「完成MP4まで書き出し」「テロップ焼き込み」「見出しバー」「Premiere XML」などで使用。台本作成は clbs-youtube-script-pro、英語版は clbs-video-edit-en を使う。
---

# clbs-youtube-edit

顔出しアバター動画（HeyGen等）＋無発音タグ付き台本から、**ジェットカット → 素材自動配置 → テロップ/見出し焼き込み → 出荷前QA** まで実行し、**Premiere Pro XML** と **ほぼ完成形の final.mp4** を同時に書き出す。

## 起動時のバージョン確認（1回だけ・止まらない）

このスキルを使い始めるとき、最初に1回だけ次を実行する。ネットワークに繋がらない・取得できない場合は何も言わずに作業へ進む（作業を止めない）。

```bash
SK="$HOME/.claude/skills/clbs-youtube-edit"
LOCAL=$(grep -m1 '^version:' "$SK/SKILL.md" | awk '{print $2}')
REMOTE=$(curl -fsS --max-time 5 https://raw.githubusercontent.com/conlab-clbs/clbs-youtube-edit/main/SKILL.md 2>/dev/null | grep -m1 '^version:' | awk '{print $2}')
echo "local=$LOCAL remote=${REMOTE:-取得できず}"
```

`REMOTE` が取れて `LOCAL` より新しい（例: 2.0.0 → 2.1.0）ときだけ、「clbs-youtube-edit に新しいバージョン（$REMOTE）があります。`git -C $SK pull` で更新できます。更新しますか？」と1行で伝える。本人が「更新して」と言ったら `git -C "$SK" pull` を実行する（勝手には更新しない）。同じか古い・取得できないときは何も言わない。

## 進め方

- **止まってユーザーの判断を待つのは次の4つだけ**。それ以外（analyze → XML → render → qa）は完走する。
  1. HeyGenの再生成・アバター再生成（クレジット消費）
  2. `script.txt`・素材フォルダの上書きや削除（本人の入力物を壊す操作）
  3. 赤入れの解釈が割れ、直し方で成果物が変わるとき
  4. qa_sync.py が FAIL のまま直せないとき（FAILの中身を報告して止まる。黙って納品しない）
- 各ステップの完了時に1行（何をした・次に何をする）。最後の報告は qa_report.md の要約と成果物パスだけで状況が分かる形にする。
- 頼まれていない改善（パラメータの独自変更・スクリプト修正・サムネ作成等）は実行せず、報告の末尾に提案として書く。
- 完成後の修正は該当区間の再レンダと一文差し替えだけ。全再生成・パート丸ごと再生成は提案もしない。
- 台本の `##` 見出し行を地の文に残さない（タイミング・テロップ崩壊の原因）。スライド・ピクチャーは内容と表示位置を一致させる。

## 設計思想

- **タグは無発音**：台本の `[見出し：◯◯] / [スライドN] / [ピクチャーN] / [モーションN] / [BロールN] / [ボードN] / [カムリターン]` はアバターに読み上げさせない。位置決めは **stable-ts による台本テキストの強制アライメント**（無ければ Whisper 文字起こし × difflib 照合）で逆算する。
- **沈黙ジェットカット**：HeyGenの `<break time="0.8s" />` で作った文間の沈黙を切って編集点を増やし、「カメラ目線で淀みなく喋り続ける不気味さ」を回避する。
- **非対称カット**：喋り終わりに余韻を残し、喋り出しはキビキビ。語尾は最低 0.25 秒は必ず残す（語尾切れ防止）。
- **完成MP4まで出す**：テロップ・見出しを焼き込んだ完成形MP4と、手仕上げ用の Premiere XML の両方。
- **出荷前QAが門番**：qa_sync.py の判定が PASS になるまで本人確認に回さない。

## 入力フォルダ

```
プロジェクト/
├── video.mp4               # 必須。HeyGenアバター動画（無発音タグ／breakは沈黙）
├── script.txt              # 必須。無発音タグ＋<break time="0.8s" /> 付き台本
├── スライド/slide_001.png    # 任意（[スライドN]・16:9・下20%は無地でテロップ確保）
├── ピクチャー/picture_01.png # 任意（[ピクチャーN]・4:3 or 1:1）
├── モーション/motion01.png   # 任意（[モーションN]・全画面の静止画。16:9・高解像度）
├── broll/broll01.mp4       # 任意（[BロールN]・セリフより長い尺）
├── チョーク/Board1.png       # 任意（[ボードN]・人物左に置く透過PNG）
├── opening_heading.txt     # 任意。冒頭から出す見出し（1行。通常はタイトルの前半）
├── side_title.txt          # 任意。右肩のサイドタイトル（1行目=タイトル・2行目=札の文字 例「前編」）
└── no_break_words.txt      # 任意。この案件だけの禁則語（1行1語。#でコメント）
```

台本タグ仕様・素材生成は `clbs-youtube-script-pro`（台本執筆スキル）と1対1で対応する。

## 初回セットアップ（このスキルだけで完結・他のスキルのvenvは使わない）

```bash
SK="$HOME/.claude/skills/clbs-youtube-edit"
python3 -m venv "$SK/.venv"            # Python 3.10〜3.12 を推奨（torch の対応のため）
source "$SK/.venv/bin/activate"
pip install -r "$SK/requirements.txt"  # stable-ts / openai-whisper / torch / budoux / Pillow ほか
# ffmpeg が無ければ: brew install ffmpeg （Linux: apt-get install ffmpeg fonts-noto-cjk）
```

- **stable-ts が入っていることが前提**（強制アライメントの精度の核。未インストールだと自動で Whisper+difflib に落ち、タイミング精度が下がる）。
- 初回実行時に Whisper モデル（small 既定）が自動ダウンロードされる。
- 以降は毎回 `source "$SK/.venv/bin/activate"` してから実行する。

## 実行手順（4ステップ）

```bash
SK="$HOME/.claude/skills/clbs-youtube-edit"
source "$SK/.venv/bin/activate"
P="/path/to/プロジェクト"
# 1) 解析: フレーム量子化ジェットカット＋強制アライメント＋階層テロップ
python3 "$SK/scripts/analyze_pro.py" "$P" --model small
# 2) Premiere XML（手仕上げ用）
python3 "$SK/scripts/export_premiere_pro.py" "$P"
# 3) 完成MP4（テロップ・見出し焼き込み＋loudnorm）
python3 "$SK/scripts/render_pro.py" "$P"
# 4) 出荷前QA（必須。FAILなら本人確認に回さない）
python3 "$SK/scripts/qa_sync.py" "$P"
```

出力：`final.mp4`（完成形）／`project_premiere.xml`／`telop_jetcut.srt`／`timing_plan.json`／`qa_report.md` ほか。

### 主なパラメータ（analyze_pro.py）

| 引数 | 既定 | 説明 |
|---|---|---|
| `--model` | small | Whisperモデル（強制アライメントでも使う） |
| `--min-silence` | 0.30 | これ以上の沈黙を切る対象に |
| `--keep-tail` | 0.40 | 文末に残す余韻（大きいほど落ち着く／中高年向け） |
| `--keep-tail-mid` | 未指定（=`--keep-tail`） | 文の途中の沈黙だけ余韻を短くして間を詰める（例 0.2）。文末（。！？の後）は `--keep-tail` のまま |
| `--min-word-tail` | 0.25 | 語の終わり（実際に音が消える点）から必ず残す秒数。語尾切れ防止 |
| `--keep-lead` | 0.08 | 次の喋り出し前に残す間（小さいほどキビキビ） |
| `--word-safe-cuts` | **ON** | 語区間に食い込む無音カットを語端でクランプ。無効化は `--no-word-safe-cuts`（通常は使わない） |
| `--telop-lead` | 0.0 | 強制アライメント前提のため先行表示は不要 |
| `--telop-min-dur` | 1.0 | この秒数未満のカードは同じ文の隣接カードへ統合 |
| `--max-line-chars` | 17 | テロップ1行の最大文字数（半角=0.5文字で数える） |
| `--align` | auto | auto=stable-tsがあれば強制アライメント／stable=必須／whisper=旧方式 |
| `--extra-cuts` | - | 強制カット区間 'start-end,start-end'（srcタイムライン秒・区間削除用） |
| `--timestamps-json` | - | HeyGen TTS等の単語タイムスタンプJSON（指定時ASR不要） |
| `--language` | ja | en=英語動画モード（レガシーエンジン `analyze_pro_legacy.py` へ自動委譲・挙動不変） |

素材・見出しの切替位置の近くにカットが無いときは、語の手前の無音に1フレームの切れ目を自動で入れて、必ずカット境界で切り替える（切替が数秒先のカットへずれるのを防ぐ）。

### 禁則辞書（テロップの泣き別れ防止）

`assets/no_break_words.txt`（スキル同梱・汎用語）＋ プロジェクト直下の `no_break_words.txt` ＋ 環境変数 `CLBS_NO_BREAK_FILE` の和集合。ここにある語は行・カードの途中で割らない。案件固有の専門用語・人名は**プロジェクト直下の `no_break_words.txt`** に足す（スキル同梱ファイルは触らない）。加えて「数字の途中（8,000）／数字と助数詞／という／英単語／カタカナ名／々・中点・」の前後」は辞書なしでも割らない。

### レンダ環境変数（render_pro.py）

旧名 `TAKUMI_*` も同じ意味で読む（後方互換）。

| 環境変数 | 既定 | 説明 |
|---|---|---|
| `CLBS_PRESET` / `CLBS_CRF` | veryfast / 21 | x264。本番は `veryfast`/`20`、確認は `ultrafast`/`24` |
| `CLBS_VCODEC` / `CLBS_VBITRATE` | libx264 | `h264_videotoolbox`＋`12M` で Apple Silicon HWエンコード |
| `CLBS_FONT` / `CLBS_FONT_NAME` | 自動解決 | テロップ・見出しのフォント（macOSヒラギノ→Linux Noto→Windows游ゴ） |
| `CLBS_WIPE_CROP` | `760:760:910:170` | ワイプ切り抜き `w:h:x:y`（顔＋肩・中央） |
| `CLBS_FS_SNAP` | 0.6 | 全画面素材（スライド/モーション/Bロール）の隙間がこの秒数以下なら、前の素材を延ばして埋める（メインカメラが一瞬映るのを防ぐ）。0で無効 |
| `CLBS_LOUDNORM` | 1 | 0でラウドネス正規化を無効（既定 -14 LUFS 2パス） |
| `CLBS_PUNCHIN` / `CLBS_PUNCHIN_ZOOM` | 0 / 1.04 | 交互パンチイン（カットごとに100%/104%）。既定オフ（アバターの倍率は固定） |
| `CLBS_MOTION_DIRS` / `CLBS_MOTION_H` | `0,1,2,3` / 1188 | モーションのパン向き（0=左→右 1=右→左 2=上→下 3=下→上・循環）と拡大高さ |
| `CLBS_HEADING_THEME` / `_SIZE` / `_FONT` / `CLBS_HEADING_POS` | dark_gold / - / - / `40:40` | 見出しバー。テーマ=`dark_gold`（紺地×金枠×白字・既定）/`light`/`plain_white`/`red_frame` |
| `CLBS_TELOP_OUTLINE` / `_COLOR` / `_OUTLINE_W` / `_SHADOW` / `_SIZE` / `CLBS_TELOP_Y` / `CLBS_TELOP_STYLE=box` | 紺 `233B6C` / 白 / 6 / 2 / 90 | テロップの縁色・文字色・縁幅・影・大きさ・位置・半透明黒帯スタイル |
| `CLBS_LINE_BANNER=1` / `CLBS_BANNER_PNG` / `CLBS_BANNER_POS` | 非表示 | 右上の告知バナー（LINE登録バナーの組み込み or 任意のPNG） |
| `CLBS_BOARD_SCALE` / `_X` / `_Y` | 0.52 / 490 / 540 | ボード（人物左のチョーク画像）の大きさと位置 |
| `CLBS_OPENING_HEADING` | - | opening_heading.txt の代わりに冒頭見出しを環境変数で渡す |

- `--language en` はレガシーエンジン（`render_pro_legacy.py`）へ自動委譲される。

## 台本タグ（無発音）

| タグ | 画面 |
|---|---|
| `[見出し：◯◯]` | 左上の見出しバー（次の見出しまで継続・全画面素材中は非表示） |
| `[スライドN]` | スライド全画面＋右上ワイプ |
| `[ピクチャーN]` | アバター＋左ピクチャー |
| `[モーションN]` | 全画面の静止画＋ゆっくりパン（Bロール動画の代替。向きは4種を自動循環・本人は消える） |
| `[BロールN]` | Bロール動画（全画面・声のみ継続・ループさせない） |
| `[ボードN]` | アバター左のチョーク画像（`チョーク/Board1.png` 透過PNG） |
| `[カムリターン]` | 素材を終了しアバターに戻す |

`[long pause]` と `<#0.8#>` は沈黙マーカーとして扱い、テロップに出さない。

## レイアウト契約（不変）

| トラック/レイヤー | 内容 |
|---|---|
| V1 | メイン動画（ジェットカット済みアバター） |
| V2 | ピクチャー（左寄せ・高さ608） |
| V3 | スライド（全画面・下20%テロップ余白） |
| V4 | Bロール＋モーション（全画面） |
| V5 | ワイプ（スライド中のみ・右上・252×252角丸・顔センター） |
| V6 | ボード（人物左のチョーク画像） |
| A1/A2 | 音声 左ch/右ch（ステレオ） |
| 焼き込み | 見出しバー（左上・全画面素材中は非表示）＋サイドタイトル（任意）＋テロップ（下端・90px・紺縁取り） |

**同期保証**：全カット境界はフレームグリッド上にあり、映像=半開区間select・音声=asplit+atrim（サンプル精度）で計画と実レンダが恒等。素材・見出し・各セグメント先頭テロップ・音声は同一フレームで切り替わり、**前のテロップがカット点を越えて表示されることはない**。qa_sync.py がこの契約を機械検証する。

## 出荷前QA（qa_sync.py）

`qa_report.md` の判定が PASS であることが出荷条件。FAIL は直して再実行（以前の版の PASS で代用しない）。

| 区分 | 内容 |
|---|---|
| A | 尺ドリフト（final.mp4 の実尺 vs 計画） |
| B | カット境界の音声同期（語音級の先行はFAIL、息継ぎ程度は許容） |
| C | テロップ品質: 行長超過／タグ混入／禁則語またぎ／数・語の途中の改行／1文字カード／台本文字の欠落／文末の短い断片カード／文末の余韻不足 |
| D | 先頭カード契約（各セグメント先頭のカード開始＝カット境界） |
| E | フラッシュ検査（全画面素材の切替で本編が数フレーム露出していないか） |
| F | メインカメラだけの区間（図解が出ていない長い区間）。**既定は警告のみ**。図解を必ず足す運用の案件だけ `--face-only-severity fail`（または `CLBS_FACE_ONLY=fail`）で出荷NGにできる |

## 効果音・BGM・環境音

素材を探すときは **Openverse（https://openverse.org）** のライセンス絞り込みで **CC0 / パブリックドメイン / CC BY** のものから選ぶ。CC BY は概要欄にクレジット（作者・タイトル・ライセンス・URL）を必ず記載する。配布元のライセンス表記を確認できないものは使わない。BGM は声が聞こえにくくならない音量（声の -18〜-24 dB 目安）にする。

## 必要環境

- Python 3.10+ / ffmpeg
- 依存は `requirements.txt` のみ（上の「初回セットアップ」の自前 venv）
- 日本語太ゴシックフォント（macOSは標準、Linuxは `fonts-noto-cjk`）

## 関連スキル

- 台本執筆（上流）：`clbs-youtube-script-pro`（無発音タグ＋break＋見出しタグ＋media_list.yaml）
- 素材生成：Higgsfield（スライド/ピクチャー=Nano Banana 2、Bロール=Veo3）
- 英語版：`clbs-video-edit-en`
