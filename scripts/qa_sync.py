#!/usr/bin/env python3
"""
clbs-youtube-edit / 出荷前QA
final.mp4 を機械検証し qa_report.md を出力する。exit 1 = 出荷不可。

検証項目:
 A) 尺ドリフト: final.mp4 の実尺 vs timing_plan の total_jetcut（旧スキルの
    「テロップ先行・音声遅れ」はここが数秒ズレることで起きていた）
 B) 境界同期: 各ジェットカット境界で、実音声の喋り出し（silence_end）が
    「境界 + keep_lead」に一致しているか（許容±tolerance-frames）
 C) テロップ品質: 行長超過 / 表示時間過短 / タグ混入（[ 【 で始まる字幕）/ 禁則辞書語の行またぎ
 D) 先頭カード契約: 各セグメント最初のカードの開始 == カット境界
"""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent


def ff() -> str:
    env = os.environ.get("FFMPEG_PATH")
    if env and Path(env).exists():
        return env
    return shutil.which("ffmpeg") or "ffmpeg"


def ffprobe_bin() -> str | None:
    cand = Path(ff()).resolve().parent / "ffprobe"
    return str(cand) if cand.exists() else shutil.which("ffprobe")


def stream_durations(path: Path) -> dict:
    fp = ffprobe_bin()
    if fp:
        proc = subprocess.run(
            [fp, "-v", "error", "-show_entries",
             "stream=codec_type,duration:format=duration", "-of", "json", str(path)],
            text=True, capture_output=True)
        try:
            data = json.loads(proc.stdout or "{}")
            out = {"format": float(data.get("format", {}).get("duration", 0) or 0)}
            for st in data.get("streams", []):
                d = st.get("duration")
                if d is not None:
                    out[st.get("codec_type", "?")] = float(d)
            if out["format"] > 0:
                return out
        except (ValueError, KeyError):
            pass
    # フォールバック: ffmpeg -i stderr の Duration（コンテナ尺のみ）
    proc = subprocess.run([ff(), "-i", str(path)], text=True, capture_output=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    d = (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 0.0
    return {"format": d}


def region_max_volume(video: Path, start: float, dur: float) -> float | None:
    """指定区間の max_volume (dB)。取得失敗時 None。"""
    proc = subprocess.run(
        [ff(), "-ss", f"{max(start, 0):.3f}", "-i", str(video), "-t", f"{dur:.3f}",
         "-map", "a:0", "-af", "volumedetect", "-f", "null", "-"],
        text=True, capture_output=True)
    m = re.search(r"max_volume:\s*(-?[\d.]+)\s*dB", proc.stderr)
    return float(m.group(1)) if m else None


def detect_speech_onsets(video: Path, noise_db: float, min_d: float) -> list[float]:
    proc = subprocess.run(
        [ff(), "-i", str(video), "-map", "a:0",
         "-af", f"silencedetect=noise={noise_db}dB:d={min_d}", "-f", "null", "-"],
        text=True, capture_output=True)
    return [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", proc.stderr)]


def load_no_break_words(pdir: Path) -> list[str]:
    words: set[str] = set()
    paths = [SKILL_DIR / "assets" / "no_break_words.txt", pdir / "no_break_words.txt"]
    _envp = os.environ.get("CLBS_NO_BREAK_FILE", os.environ.get("TAKUMI_NO_BREAK_FILE"))
    if _envp:
        paths.append(Path(_envp))
    for p in paths:
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                w = line.split("#", 1)[0].strip()
                if len(w) >= 2:
                    words.add(w)
    return sorted(words, key=len, reverse=True)


def _vis_len(line: str) -> float:
    """視覚幅: ASCII/半角=0.5、全角=1.0（英字混在テロップの誤検出防止）"""
    return sum(0.5 if ord(ch) < 0x3000 and ch != "\u3000" else 1.0 for ch in line)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project_dir")
    ap.add_argument("--tolerance-frames", type=float, default=2.0,
                    help="境界同期の許容ズレ（フレーム数）")
    ap.add_argument("--noise-db", type=float, default=-32.0)
    ap.add_argument("--max-line-chars", type=int, default=17)
    ap.add_argument("--min-card-dur", type=float, default=0.55,
                    help="これ未満の表示時間のカードを警告")
    ap.add_argument("--face-only-fail", type=float, default=5.0,
                    help="メインカメラだけの区間がこの秒数以上ならFAIL（CTA・挨拶は除外）")
    ap.add_argument("--face-only-warn", type=float, default=2.5,
                    help="メインカメラだけの区間がこの秒数以上ならWARN")
    ap.add_argument("--face-only-severity", choices=["warn", "fail"],
                    default=os.environ.get("CLBS_FACE_ONLY", "warn"),
                    help="メインカメラだけの区間（--face-only-fail 秒以上）の扱い。既定 warn=警告のみ／fail=出荷NG"
                         "（環境変数 CLBS_FACE_ONLY でも指定可。図解を必ず足す運用の案件だけ fail にする）")
    args = ap.parse_args(argv)

    pdir = Path(args.project_dir).expanduser().resolve()
    final = pdir / "final.mp4"
    jet = json.loads((pdir / "jetcut_plan.json").read_text(encoding="utf-8"))
    caps = json.loads((pdir / "telop_jetcut.json").read_text(encoding="utf-8"))
    if not final.exists():
        print(f"ERROR: missing {final}", file=sys.stderr)
        return 1

    fps = float(jet.get("fps", 30.0))
    tol = args.tolerance_frames / fps
    total_jc = float(jet["total_jetcut"])
    keep_lead = float(jet["params"].get("keep_lead", 0.08))
    kept = jet["kept_chunks"]
    seg_bounds = jet.get("seg_bounds")
    if not seg_bounds:
        seg_bounds = [0.0]
        acc = 0
        for c in kept:
            acc += int(round((c["end"] - c["start"]) * fps))
            seg_bounds.append(acc / fps)

    hard_fails: list[str] = []
    warns: list[str] = []
    lines = ["# clbs-youtube-edit QA Report", ""]

    # A) 尺ドリフト
    durs = stream_durations(final)
    v_dur = durs.get("video", durs["format"])
    a_dur = durs.get("audio", durs["format"])
    dv = v_dur - total_jc
    da = a_dur - total_jc
    lines += ["## A. 尺ドリフト", "",
              f"- plan total_jetcut: {total_jc:.3f}s",
              f"- final video: {v_dur:.3f}s (drift {dv*1000:+.0f}ms)",
              f"- final audio: {a_dur:.3f}s (drift {da*1000:+.0f}ms)", ""]
    # 音声はAACプライミング等で数十ms長くなるため映像より緩く見る
    if abs(dv) > max(tol, 1.5 / fps):
        hard_fails.append(f"映像尺ドリフト {dv*1000:+.0f}ms（許容 {tol*1000:.0f}ms）")
    if abs(da) > max(tol, 1.5 / fps) + 0.10:
        hard_fails.append(f"音声尺ドリフト {da*1000:+.0f}ms")

    # B) 境界同期（喋り出し = 境界 + keep_lead）
    # word_safe_cuts 有効時は、語端クランプされた境界の喋り出しが「境界ちょうど」に
    # 来るのが正しい（keep_leadが消費される）。クランプ有無は plan に残らないため、
    # 合格域を [境界-tol, 境界+keep_lead+tol] とし、音声が映像境界より先行する
    # （rel < -tol）場合のみハードFAIL、遅すぎる onset はWARNに落とす。
    word_safe = bool(jet["params"].get("word_safe_cuts"))
    onsets = detect_speech_onsets(final, args.noise_db, 0.15)
    lines += ["## B. カット境界の音声同期", ""]
    deltas = []
    fail_b = 0
    late_b = 0
    unverifiable = 0
    for b in seg_bounds[1:-1]:
        expected = b + keep_lead
        if not onsets:
            break
        # 期待位置の近傍ウィンドウ内のonsetのみ採用（遠方onsetとの偽比較を防ぐ）
        cand = [x for x in onsets if b - 0.25 <= x <= expected + 0.6]
        if not cand:
            unverifiable += 1
            continue
        nearest = min(cand, key=lambda x: abs(x - expected))
        d = nearest - expected
        deltas.append(d)
        if word_safe:
            rel = nearest - b
            if rel < -tol:
                # 先行音の実レベルを検証: loudnorm後の息継ぎ（吸気）はピーク-24〜-30dB、
                # 語音の子音立ち上がりは-16dB以上（長尺回の波形実測）。
                # 語音級(≥-20dB)のみFAIL。息レベルはWARNで許容。
                mv = region_max_volume(final, nearest, b - nearest)
                if mv is not None and mv < -20.0:
                    lines.append(f"- WARN boundary {b:.3f}s: 先行音は息レベル "
                                 f"(max {mv:.1f}dB, {-rel*1000:.0f}ms先行) → 許容")
                    late_b += 0  # 記録のみ
                else:
                    fail_b += 1
                    lines.append(f"- NG boundary {b:.3f}s: onset {nearest:.3f}s "
                                 f"(音声が境界より{-rel*1000:.0f}ms先行"
                                 f"{'' if mv is None else f', max {mv:.1f}dB'})")
            elif rel > keep_lead + tol:
                late_b += 1
        else:
            if abs(d) > tol:
                fail_b += 1
                lines.append(f"- NG boundary {b:.3f}s: onset {nearest:.3f}s (Δ{d*1000:+.0f}ms)")
    if deltas:
        lines.append(f"- 検証不可(近傍onsetなし)={unverifiable}")
        mx = max(abs(d) for d in deltas)
        avg = sum(deltas) / len(deltas)
        lines += ["", f"- boundaries={len(deltas)} maxΔ={mx*1000:.0f}ms meanΔ={avg*1000:+.0f}ms "
                  f"NG={fail_b} late(WARN)={late_b} (tol ±{tol*1000:.0f}ms, word_safe={'on' if word_safe else 'off'})", ""]
        if fail_b:
            hard_fails.append(f"境界同期NG {fail_b}箇所（maxΔ {mx*1000:.0f}ms）")
        if late_b:
            warns.append(f"喋り出しが keep_lead+tol より遅い境界 {late_b}箇所（クランプ由来の頭サイレンス）")
    else:
        lines += ["- （カット境界なし or 音声検出不可）", ""]
        if len(seg_bounds) > 2:
            warns.append("境界同期を検証できなかった（onset検出0件）")

    # C) テロップ品質
    lines += ["## C. テロップ品質", ""]
    words = load_no_break_words(pdir)
    n_long = n_short = n_tag = n_split = 0
    for i, c in enumerate(caps, 1):
        text = c["text"]
        cls = text.split("\n")
        for ln in cls:
            if _vis_len(ln) > args.max_line_chars + 1:
                n_long += 1
                lines.append(f"- 行長超過 #{i}「{ln}」({_vis_len(ln):.1f}字)")
        if (c["end"] - c["start"]) < args.min_card_dur:
            n_short += 1
            lines.append(f"- 表示過短 #{i} {c['end']-c['start']:.2f}s「{cls[0][:12]}…」")
        if re.match(r"^\s*[\[【]", text):
            n_tag += 1
            lines.append(f"- タグ混入 #{i}「{text[:20]}」")
        if len(cls) == 2:
            joined = "".join(cls)
            for w in words:
                p = joined.find(w)
                while p >= 0:
                    if p < len(cls[0]) < p + len(w):
                        n_split += 1
                        lines.append(f"- 禁則語の行またぎ #{i}「{w}」")
                        break
                    p = joined.find(w, p + 1)
    # C-2) 数・語の途中の改行／カード切替（実例: 「8 / 000」・「12, / 000件」・
    #      47:25「と / いう」・48:40「デューク / 大学」）
    n_num = 0
    def _bad_break(a: str, b: str) -> str | None:
        if re.search(r"[0-9０-９][,，.．]?$", a) and re.match(r"^[,，.．]?[0-9０-９]", b):
            return "数の途中"
        if a.endswith("と") and b.startswith("いう"):
            return "「という」の途中"
        if re.search(r"[ァ-ヴー・]$", a) and re.match(r"^(大学|研究所)", b):
            return "固有名の途中"
        if re.search(r"[A-Za-z]$", a) and re.match(r"^[A-Za-z]", b):
            return "英単語の途中"
        return None
    for i, c in enumerate(caps, 1):
        cls = c["text"].split("\n")
        for a_, b_ in zip(cls, cls[1:]):
            why = _bad_break(a_, b_)
            if why:
                n_num += 1
                lines.append(f"- 改行が{why} #{i}「{a_}／{b_}」")
        if i < len(caps):
            nxt = caps[i]["text"].split("\n")[0]
            why = _bad_break(cls[-1], nxt)
            if why and abs(caps[i]["start"] - c["end"]) < 0.05:
                n_num += 1
                lines.append(f"- カード切替が{why} #{i}→#{i+1}「{cls[-1]}｜{nxt}」")
        if len(c["text"].replace("\n", "")) <= 1:
            n_num += 1
            lines.append(f"- 1文字カード #{i}「{c['text']}」")
    # C-3) 台本の文字がテロップから落ちていないか（実例: 「時々」→「時」・中点・「」が消えていた）
    n_drop = 0
    script_p = pdir / "script.txt"
    if script_p.exists():
        import difflib as _dl, unicodedata as _ud
        body = []
        for ln in script_p.read_text(encoding="utf-8").splitlines():
            ln = re.sub(r"<break[^>]*/>|\[\s*long\s*pause\s*\]|<#[\d.]+#>", "", ln, flags=re.I).strip()
            if not ln or ln.startswith("["):
                continue
            body.append(ln)
        exp = re.sub(r"[\s、。！？!?]", "", _ud.normalize("NFKC", "".join(body)))
        exp = re.sub(r"(?<=[^0-9]),|,(?=[^0-9])", "", exp)
        got = re.sub(r"\s", "", _ud.normalize("NFKC", "".join(c["text"] for c in sorted(caps, key=lambda x: x["start"]))))
        sm = _dl.SequenceMatcher(None, exp, got, autojunk=False)
        for op, a1, a2, b1, b2 in sm.get_opcodes():
            if op in ("delete", "replace") and exp[a1:a2].strip():
                n_drop += 1
                if n_drop <= 30:
                    lines.append(f"- テロップ欠落「{exp[max(0,a1-6):a1]}［{exp[a1:a2]}］{exp[a2:a2+6]}」→「{got[b1:b2]}」")
    # C-4) 文末の短い断片だけのカード（実例: 「んです」だけ溢れて次のテロップ表示になる・
    #      「と主張してき／ました」「ということでした」0.56秒）: 文の末尾に当たる4文字以下のカード、または0.8秒未満・8文字以下のカード
    n_orph = 0
    if script_p.exists():
        import unicodedata as _ud2
        _nz = lambda t: re.sub(r"[\s、。！？!?『』「」]", "", _ud2.normalize("NFKC", t))
        sents = []
        for ln in script_p.read_text(encoding="utf-8").splitlines():
            ln = re.sub(r"<break[^>]*/>|\[\s*long\s*pause\s*\]|<#[\d.]+#>", "", ln, flags=re.I).strip()
            if ln and not ln.startswith("["):
                sents += [x for x in re.split(r"(?<=[。！？!?])", ln) if x.strip()]
        tails = [_nz(x) for x in sents]
        for i, c in enumerate(caps, 1):
            t = _nz(c["text"]); d = c["end"] - c["start"]
            if not t or i == 1:
                continue
            if any(len(x) > len(t) and x.endswith(t) for x in tails) and (len(t) <= 4 or (len(t) <= 8 and d < 0.8)):
                n_orph += 1
                lines.append(f"- 文末の断片だけのカード #{i} {d:.2f}s「{c['text']}」")
    # C-5) 文末の語尾で切れていないか（語の終わり〜カット位置が0.08秒未満。実例: 「ということでした」の語尾が言い切れていない）
    n_tail = 0
    jp_p, tr_p = pdir / "jetcut_plan.json", pdir / "transcript.json"
    if jp_p.exists() and tr_p.exists():
        try:
            kept = json.loads(jp_p.read_text(encoding="utf-8"))["kept_chunks"]
            trj = json.loads(tr_p.read_text(encoding="utf-8"))
            ws = [w for sg in (trj.get("segments", []) if isinstance(trj, dict) else []) for w in sg.get("words", [])]
            ends = sorted((w["end"], w.get("word", "")) for w in ws if re.search(r"[。！？!?]\s*$", w.get("word", "")))
            for k in kept[:-1]:
                for we, wt in ends:
                    if k["end"] - 0.6 < we <= k["end"] + 0.02 and k["end"] - we < 0.08:
                        # 時刻合わせは語の終わりを実際の音より遅く付けることがある → 実際の音（-45dB）で確かめる
                        _r = subprocess.run([ff(), "-v", "info", "-ss", f"{max(0, k['end'] - 1.0):.3f}", "-t", "1.0", "-i", str(pdir / "video.mp4"),
                                             "-vn", "-af", "silencedetect=noise=-45dB:d=0.06", "-f", "null", "-"], capture_output=True, text=True).stderr
                        _st = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", _r)]
                        _en = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", _r)]
                        # 最後の無音がカット位置まで続いていて（終わりが無いか 0.97秒以降）、0.08秒以上前に始まっていれば余韻あり
                        if _st and (1.0 - _st[-1]) >= 0.08 and (len(_en) < len(_st) or _en[-1] >= 0.97):
                            continue
                        n_tail += 1
                        lines.append(f"- 文末の余韻不足 src {we:.2f}s「{wt.strip()}」→カット {k['end']:.2f}s（{(k['end']-we)*1000:.0f}ms）")
                        break
        except Exception as ex:
            warns.append(f"文末の余韻の検査ができなかった: {ex}")
    lines += ["", f"- 行長超過={n_long} 表示過短={n_short} タグ混入={n_tag} 禁則またぎ={n_split} 数・語の途中の分割={n_num} 台本文字の欠落={n_drop} 文末の断片カード={n_orph} 文末の余韻不足={n_tail}", ""]
    if n_orph:
        hard_fails.append(f"文末の短い断片だけのテロップカード {n_orph}件")
    if n_tail:
        hard_fails.append(f"文末の語尾ぎりぎりでのカット {n_tail}箇所")
    if n_num:
        hard_fails.append(f"数・語の途中でのテロップ改行/切替/1文字カード {n_num}件")
    if n_drop:
        hard_fails.append(f"台本の文字がテロップから欠落 {n_drop}箇所")
    if n_tag:
        hard_fails.append(f"テロップにタグ混入 {n_tag}件")
    if n_long:
        hard_fails.append(f"行長超過 {n_long}件")
    if n_split:
        warns.append(f"禁則語の行またぎ {n_split}件")
    if n_short:
        warns.append(f"表示時間過短 {n_short}件")

    # D) 先頭カード契約（各セグメント最初のカード開始 == 境界）
    lines += ["## D. 先頭カード契約", ""]
    fail_d = 0
    starts = sorted(c["start"] for c in caps)
    for si in range(len(seg_bounds) - 1):
        b, nb = seg_bounds[si], seg_bounds[si + 1]
        seg_caps = [s for s in starts if b - 1e-3 <= s < nb - 1e-3]
        if not seg_caps:
            continue
        if abs(seg_caps[0] - b) > 2e-3:
            fail_d += 1
            lines.append(f"- NG seg{si}: 先頭カード {seg_caps[0]:.3f}s ≠ 境界 {b:.3f}s")
    lines += ["", f"- NG={fail_d}", ""]
    if fail_d:
        hard_fails.append(f"先頭カードが境界に固定されていない {fail_d}セグメント")

    # E) フラッシュ検査（実例あり）: 全画面素材の切替時に
    # メイン映像等が数フレームだけ露出する「サブリミナル露出」を全編走査で検出。
    #  - 静的スライドの表示区間内では原則シーンカットが起きないはず → 区間内カット=FAIL
    #  - 4フレーム以内のカット対（フラッシュ形状）が全画面イベント境界±0.3sにある=FAIL
    #  - Bロール区間内の高モーション由来のカットは許容（ホワイトリスト）
    lines += ["## E. フラッシュ検査", ""]
    tp_path = pdir / "timing_plan.json"
    if tp_path.exists():
        tplan = json.loads(tp_path.read_text(encoding="utf-8"))
        slides_iv = [(e["jc_start"], e["jc_end"]) for e in tplan["events"]
                     if e["type"] == "slide" and "jc_end" in e]
        # モーション（全画面静止画＋パン）はBロールと同じく高モーション許容。
        # crop が毎フレーム動くのでシーン検出が反応する。
        brolls_iv = [(e["jc_start"], e["jc_end"]) for e in tplan["events"]
                     if e["type"] in ("broll", "motion", "chalk", "model3d") and "jc_end" in e]
        fs_bounds = sorted({round(x, 3) for iv in slides_iv + brolls_iv for x in iv})
        proc = subprocess.run(
            [ff(), "-i", str(final),
             "-vf", "scale=160:90,select='gt(scene,0.25)',metadata=print",
             "-an", "-f", "null", "-"], text=True, capture_output=True)
        cuts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", proc.stderr)]
        fail_e = 0
        FR = 1.0 / 30.0
        def inside(t, ivs, m):
            return any(s + m < t < e - m for s, e in ivs)
        for c in cuts:
            if inside(c, brolls_iv, 0.10):
                continue  # Bロール実写の高モーションは許容
            if inside(c, slides_iv, 0.10):
                fail_e += 1
                lines.append(f"- NG {c:.3f}s: スライド表示区間内のシーンカット（露出/ちらつき疑い）")
        for a, b2 in zip(cuts, cuts[1:]):
            if 0 < b2 - a <= 4 * FR + 1e-3:
                if inside(a, brolls_iv, 0.10) and inside(b2, brolls_iv, 0.10):
                    continue
                if any(abs(a - x) <= 0.3 or abs(b2 - x) <= 0.3 for x in fs_bounds):
                    fail_e += 1
                    lines.append(f"- NG {a:.3f}s→{b2:.3f}s: 境界近傍の{(b2-a)*30:.0f}フレーム・フラッシュ")
        lines += ["", f"- シーンカット総数={len(cuts)} フラッシュNG={fail_e}", ""]
        if fail_e:
            hard_fails.append(f"フラッシュ露出 {fail_e}箇所")
    else:
        lines += ["- timing_plan.json なし（スキップ）", ""]

    # F) メインカメラだけの区間（CTA・挨拶以外には作らない運用の目安）
    # 図解（スライド・ボード・ピクチャー・Bロール・モーション）が出ていない区間を拾う。
    # 見出しバーだけの区間はメインカメラ扱い。テロップにCTA・挨拶の語がある区間は除外して一覧に残す。
    lines += ["## F. メインカメラだけの区間", ""]
    if tp_path.exists():
        T = float(tplan.get("total_jetcut") or 0)
        cov = sorted((e["jc_start"], e["jc_end"]) for e in tplan["events"]
                     if e["type"] not in ("heading", "cam_return") and "jc_end" in e)
        gaps, t = [], 0.0
        for a_, b_ in cov:
            if a_ > t + 0.05:
                gaps.append((t, a_))
            t = max(t, b_)
        if T > t + 0.05:
            gaps.append((t, T))
        CTA = re.compile(r"チャンネル登録|高評価|概要欄|LINE|ライン登録|コメント欄|最後までご覧|ご覧ください|"
                         r"ありがとうございました|また次回|次の動画|プレゼント|受け取って|リンク|お申し込み|お知らせ")
        fail_f = warn_f = 0
        longest = 0.0
        for a_, b_ in gaps:
            d_ = b_ - a_
            if d_ < args.face_only_warn:
                continue
            txt = "".join(c.get("text", "") for c in caps
                          if c.get("start", 0) < b_ and c.get("end", 0) > a_).replace("\n", "")
            head = txt[:40] + ("…" if len(txt) > 40 else "")
            if CTA.search(txt):
                lines.append(f"- 除外(CTA・挨拶) {a_:.1f}-{b_:.1f}s（{d_:.1f}秒）「{head}」")
                continue
            longest = max(longest, d_)
            if d_ >= args.face_only_fail:
                fail_f += 1
                lines.append(f"- {'NG' if args.face_only_severity == 'fail' else 'WARN(長い)'} {a_:.1f}-{b_:.1f}s（{d_:.1f}秒）「{head}」→ ボード・スライド等を足す")
            else:
                warn_f += 1
                lines.append(f"- WARN {a_:.1f}-{b_:.1f}s（{d_:.1f}秒）「{head}」")
        lines += ["", f"- NG(≥{args.face_only_fail:g}秒)={fail_f} WARN(≥{args.face_only_warn:g}秒)={warn_f} 最長={longest:.1f}秒（CTA・挨拶を除く）", ""]
        if fail_f and args.face_only_severity == "fail":
            hard_fails.append(f"メインカメラだけの区間 {fail_f}箇所（{args.face_only_fail:g}秒以上・CTA/挨拶を除く）")
        elif fail_f:
            warns.append(f"メインカメラだけの長い区間 {fail_f}箇所（{args.face_only_fail:g}秒以上・CTA/挨拶を除く。図解を足すか、意図どおりなら無視）")
        if warn_f:
            warns.append(f"メインカメラだけの短い区間 {warn_f}箇所（{args.face_only_warn:g}〜{args.face_only_fail:g}秒）")
    else:
        lines += ["- timing_plan.json なし（スキップ）", ""]

    # まとめ
    verdict = "PASS" if not hard_fails else "FAIL"
    summary = [f"## 判定: {verdict}", ""]
    for f_ in hard_fails:
        summary.append(f"- FAIL: {f_}")
    for w_ in warns:
        summary.append(f"- WARN: {w_}")
    if not hard_fails and not warns:
        summary.append("- 問題なし")
    report = "\n".join(lines[:2] + summary + [""] + lines[2:]) + "\n"
    (pdir / "qa_report.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"- {pdir / 'qa_report.md'}")
    return 1 if hard_fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
