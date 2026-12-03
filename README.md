# clbs-youtube-edit

**バージョン 2.0.0**（更新履歴は [CHANGELOG.md](CHANGELOG.md)）

顔出しAIアバター動画（HeyGen等）を、**無発音タグ付き台本**から自動編集し、**Premiere Pro XML** と **ほぼ完成形のMP4（テロップ・見出し焼き込み済み）** を一気に書き出す [Claude Code](https://claude.com/claude-code) スキルです。

VSL・ウェビナー・YouTube本編など、顔出し解説動画の編集を自動化します。

---

## 特徴

- **無発音タグ方式** — 台本の `[見出し：◯◯] / [スライドN] / [ピクチャーN] / [モーションN] / [BロールN] / [ボードN] / [カムリターン]` はアバターに読ませない。**stable-ts による台本の強制アライメント**（無ければ Whisper 文字起こし × 台本本文の difflib 照合）でタグ位置を逆算するので、VADのタグ誤検出に依存せず堅牢。
- **沈黙ジェットカット** — HeyGenの `<break time="0.8s" />` で作った文間の沈黙を切って編集点を増やし、「カメラ目線で淀みなく喋り続ける不気味さ」を回避。
- **非対称カット** — 喋り終わりに余韻を残し（中高年でも追える）、喋り出しはキビキビ。`--keep-tail` / `--keep-lead` で調整可能。
- **完成MP4まで自動生成** — スライド＋右上角丸ワイプ・左ピクチャー・全画面Bロール/モーション（静止画＋パン）・左上見出しバー・下端デザインテロップを合成し焼き込み。
- **出荷前QA** — `qa_sync.py` が尺ドリフト・音声とカットの同期・テロップ品質（数字や語の途中の改行、台本文字の欠落、文末の断片カードなど）・素材切替のちらつきを機械検査。
- **完全同期** — 素材・見出し・テロップの出現/消去がジェットカット境界にスナップされ、常に同一フレームで切り替わる。
- **Premiere XMLも同時出力** — 手仕上げしたい場合はXMEMLを読み込み（V1-V5＋A1/A2のトラック分離）。

## デモ（処理の流れ）

```
script.txt（無発音タグ＋<break>）＋ video.mp4
  │
  ├─ analyze_pro.py        無音ジェットカット ＋ 強制アライメント ＋ テロップ ＋ 見出しサプレッション
  ├─ export_premiere_pro.py  Premiere XML（V1-V6 ＋ A1/A2）
  ├─ render_pro.py         全合成MP4（テロップ・見出し焼き込み）
  └─ qa_sync.py            出荷前QA（PASS が出荷条件）
        ↓
   final.mp4 ＋ project_premiere.xml ＋ telop_jetcut.srt ＋ qa_report.md
```

## 技術スタック（How it works）

各工程と使用ライブラリ。意図的に「軽量で再現性の高い」構成にしています。

| 工程 | 使用ツール | 役割 |
|---|---|---|
| 沈黙ジェットカット | **ffmpeg `silencedetect`** | 文間の無音区間を検出。Silero VAD等のNNモデルは使わず、依存を最小化＆環境差をなくす |
| 語タイミング | **stable-ts**（Whisper small 既定） | 台本テキストを音声へ強制アライメント。語ごとのタイムスタンプが高精度 |
| 台本との照合 | **difflib.SequenceMatcher**（標準ライブラリ） | 台本本文とアライメント結果をアンカー照合し、無発音タグの時刻を逆算（stable-ts が無いときは Whisper 文字起こしで代替） |
| テロップ改行 | **BudouX** | 日本語の文節を解析し、意味の切れ目で自然に改行（DP最適化で2行に均す） |
| 見出しバー・ワイプ角丸 | **Pillow** | 見出しPNG・角丸マスク・枠線を動的生成 |
| テロップ焼き込み | **ffmpeg `subtitles`（libass）** | ASS字幕を本体へ合成。色・縁取り・位置を制御 |
| 全合成・連結 | **ffmpeg filter_complex** | ジェットカット連結＋スライド/ピクチャー/Bロール/ワイプ/見出し/テロップを1パスで合成 |
| PDF→スライド画像 | **PyMuPDF**（任意） | `slides.pdf` がある場合のみページを画像化 |

> **設計メモ**: 旧 `clbs-video-edit` は Silero VAD（torch依存）＋ Levenshtein を使っていましたが、
> 本スキルは **ffmpeg silencedetect ＋ stable-ts/Whisper ＋ 標準difflib** で、カット境界はフレームグリッド上に揃えています。

---

## 必要環境

- Python 3.10+
- [ffmpeg](https://ffmpeg.org/)（`ffmpeg` がPATHにあること。または環境変数 `FFMPEG_PATH`）
- 日本語の太ゴシックフォント（macOSは標準のヒラギノ／Linuxは `fonts-noto-cjk` を推奨）

このスキル専用の仮想環境を作ります（他のスキルの venv は使いません）。

```bash
SK="$HOME/.claude/skills/clbs-youtube-edit"
python3 -m venv "$SK/.venv"            # Python 3.10〜3.12 を推奨
source "$SK/.venv/bin/activate"
pip install -r "$SK/requirements.txt"  # stable-ts / openai-whisper / torch ほか
# Linux で日本語フォントが無い場合:
#   sudo apt-get install fonts-noto-cjk
```

> **stable-ts は必須扱い**です。入っていないと自動で Whisper+difflib の旧方式に落ち、テロップと素材切替の精度が下がります。

## 使い方

プロジェクトフォルダを用意します（最小構成は `video.mp4` と `script.txt`）。

```
プロジェクト/
├── video.mp4              # HeyGenアバター動画（タグは無発音／<break>は沈黙）
├── script.txt            # 無発音タグ＋<break time="0.8s" /> 付き台本
├── スライド/slide_001.png  # 任意（16:9・下20%は無地でテロップ確保）
├── ピクチャー/picture_01.png# 任意（4:3 or 1:1）
├── モーション/motion01.png # 任意（全画面の静止画。ゆっくりパンして見せる）
├── broll/broll01.mp4      # 任意（セリフより長い尺）
├── opening_heading.txt    # 任意（冒頭から出す見出し）
└── no_break_words.txt     # 任意（この案件だけの禁則語。1行1語）
```

実行：

```bash
P="/path/to/プロジェクト"
python3 scripts/analyze_pro.py "$P" --model small   # 1) 解析
python3 scripts/export_premiere_pro.py "$P"         # 2) Premiere XML
python3 scripts/render_pro.py "$P"                  # 3) 完成MP4
python3 scripts/qa_sync.py "$P"                     # 4) 出荷前QA（PASS を確認）
```

Claude Code からは「このフォルダのYouTube動画を編集して」と話しかけるだけで一連が実行されます。

## 台本タグ仕様

| タグ | 用途 | 画面 | 発音 |
|---|---|---|---|
| `[見出し：◯◯]` | 左上見出しバー（次の見出しまで継続。スライド/Bロール中は非表示） | アバター/ピクチャー時のみ表示 | しない |
| `[スライドN]` | 重要ノウハウ・図解 | スライド全画面＋右上ワイプ | しない |
| `[ピクチャーN]` | 感情的イメージ・具体物 | アバター＋左ポップアップ | しない |
| `[モーションN]` | 静止画で見せたい図・写真 | 全画面の静止画＋ゆっくりパン（向きは自動循環） | しない |
| `[BロールN]` | シネマティック演出 | Bロール全画面（声のみ継続） | しない |
| `[ボードN]` | 人物の横に補足を出す | アバター左に透過PNG | しない |
| `[カムリターン]` | 素材を終了しアバターに戻す | カメラ復帰 | しない |
| `<break time="0.8s" />` | 沈黙ポーズ（ジェットカット対象） | 沈黙 | 沈黙 |

台本は姉妹スキル **clbs-youtube-script-pro** で執筆できます（`examples/` にサンプルあり）。

## 主なオプション

| 引数 (analyze_pro.py) | 既定 | 説明 |
|---|---|---|
| `--model` | small | Whisperモデル（tiny/base/small/medium…） |
| `--min-silence` | 0.30 | これ以上の沈黙を切る対象に |
| `--keep-tail` | 0.40 | 文末に残す余韻（大きいほど落ち着く） |
| `--keep-tail-mid` | 未指定 | 文の途中の沈黙だけ余韻を短くして詰める（例 0.2） |
| `--min-word-tail` | 0.25 | 語の終わりから必ず残す秒数（語尾切れ防止） |
| `--keep-lead` | 0.08 | 喋り出し前に残す間（小さいほどキビキビ） |
| `--no-word-safe-cuts` | （語端クランプは既定ON） | 語端クランプを無効にする（通常は使わない） |
| `--telop-lead` | 0.0 | テロップ先行表示の秒数（強制アライメント前提なので0） |

| 環境変数 (render_pro.py) | 既定 | 説明 |
|---|---|---|
| `CLBS_PRESET` | veryfast | x264プリセット（確認は ultrafast） |
| `CLBS_CRF` | 21 | 画質（小さいほど高画質。本番20前後） |
| `CLBS_FONT` | 自動解決 | テロップ/見出しフォント |
| `CLBS_WIPE_CROP` | 760:760:910:170 | ワイプ切り抜き `w:h:x:y` |
| `CLBS_FS_SNAP` | 0.6 | 全画面素材の隙間（秒）がこれ以下なら前の素材を延ばして埋める |

その他の環境変数（見出し・テロップの色/縁/位置、バナー、モーションの向きなど）は [SKILL.md](SKILL.md) の表を参照してください。旧名 `TAKUMI_*` も同じ意味で読みます。

## トラック構成（Premiere XML）

```
V1 メイン動画（ジェットカット済み）  V2 ピクチャー  V3 スライド
V4 Bロール＋モーション  V5 ワイプ（右上・角丸）  V6 ボード  A1/A2 音声L/R
```

## バージョン確認

このスキルは GitHub で更新されます。いま入っているバージョンと、更新があるかを確認できます。

**ローカルのバージョンを見る**

```bash
head -5 ~/.claude/skills/clbs-youtube-edit/SKILL.md      # version: の行が現在のバージョン
# または
grep -m1 '^version:' ~/.claude/skills/clbs-youtube-edit/SKILL.md
```

**最新版かどうかを確認して更新する（Claude Code にそのまま頼めます）**

「clbs-youtube-edit のバージョンを確認して、古ければ更新して」と頼むか、次の手順を実行します。

1. `https://raw.githubusercontent.com/conlab-clbs/clbs-youtube-edit/main/SKILL.md` を取得し、先頭の `version:` を読む（これが最新版）。
2. ローカルの `~/.claude/skills/clbs-youtube-edit/SKILL.md` の `version:` と比べる。
3. 最新版のほうが新しければ、次を実行して更新する。

```bash
git -C ~/.claude/skills/clbs-youtube-edit pull
```

シェルで1コマンドにまとめるなら:

```bash
SK=~/.claude/skills/clbs-youtube-edit
L=$(grep -m1 '^version:' "$SK/SKILL.md" | awk '{print $2}')
R=$(curl -fsS --max-time 5 https://raw.githubusercontent.com/conlab-clbs/clbs-youtube-edit/main/SKILL.md | grep -m1 '^version:' | awk '{print $2}')
echo "local=$L latest=$R"; [ -n "$R" ] && [ "$L" != "$R" ] && git -C "$SK" pull
```

- スキルのファイルを自分で書き換えている場合は、`git pull` が止まることがあります（`git status` で確認）。
- 更新後は `pip install -r requirements.txt` を一度実行してください（依存が増えることがあります）。
- Claude Code でこのスキルを使い始めるときも、最新版の有無を1回だけ自動で確認します（通信できないときは何も言わずに進みます）。

## ライセンス

[MIT](LICENSE)

## 関連

- 台本執筆スキル: clbs-youtube-script-pro
- 素材生成: [Higgsfield](https://higgsfield.ai)（スライド/ピクチャー=Nano Banana 2、Bロール=Veo3）
