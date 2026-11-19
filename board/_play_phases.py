#!/usr/bin/env python3
"""板子端：让模型按 P1 → P2 → P3 逐段说话（无传感器时的演示/试听）。

流程（与 chat.py 本地分支一致）：
  用户台词 → 输入闸 → sofia_rag.build_prompt（current_phase 设为当前阶段）
  → RKLLM 生成 → check_reply → 输出闸 → Kokoro 情绪语音合成 → wav
  → 用 aplay 在板子扬声器上播放

前置：sofia-chat 必须先停掉（RKLLM 与 NPU 同时只能被一个进程占用，内存也不够两份）。
输出：<BASE>/logs/phase_play/<ts>/{NN_P?.wav, run.log, summary.md}
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time

import numpy as np

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import config  # noqa: E402
import safety_gate as sg  # noqa: E402
import sofia_rag  # noqa: E402

LLM_PATH = config.get("RKLLM_MODEL") or os.path.join(BASE, "models", "rkllm", "nayeli-intimate-v5-w8a8.rkllm")
LLM_TOKENIZER = os.path.join(BASE, "models", "rkllm", "llm-tokenizer.json")
KOKORO_DIR = config.get("KOKORO_NPU_DIR") or os.path.join(BASE, "models", "kokoro-mavuika-emo-npu")
SPEED = float(config.get("KOKORO_SPEED", 1.0) or 1.0)
EMO = "tender_affectionate"  # 床上语气（用户听完 8 个后选的第三个）

# 每段的用户台词（他说的话）。按顺序接在同一个会话里。
SCRIPT = [
    ("P1", ["I'm home.", "You've been on my mind all day."]),
    ("P2", ["Touch my neck. Slow.", "Keep your hands right there."]),
    ("P3", ["Tell me what you want.", "Lower. Right there. Don't stop."]),
]

STRIP_RE = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‼⁉]+")


def write_wav(path, pcm_f32, sr=24000):
    import wave
    pcm = (np.clip(pcm_f32, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def main():
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(BASE, "logs", "phase_play", ts)
    os.makedirs(out_dir, exist_ok=True)
    logf = open(os.path.join(out_dir, "run.log"), "w", encoding="utf-8", buffering=1)

    def log(msg=""):
        print(msg, flush=True)
        logf.write(msg + "\n")

    # ---- 模型 ----
    from rkllm_ctypes import RKLLM
    s = sofia_rag.init()
    s.wait_ready()
    llm = RKLLM(LLM_PATH, max_new_tokens=120, max_context_len=1024, temperature=0.7,
                tokenizer_path=LLM_TOKENIZER)
    cap = s.max_new_tokens()
    log(f"RKLLM: {LLM_PATH}  cap={cap}")

    # ---- TTS（与 chat.py 的 KokoroNpuTts 相同的初始化顺序）----
    os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    from misaki import en, espeak
    g2p = en.G2P(trf=False, british=False, fallback=espeak.EspeakFallback(british=False))
    sys.path.insert(0, KOKORO_DIR)
    import infer
    engine = infer.Engine(
        encoder=os.path.join(KOKORO_DIR, "onnx", "kokoro_encoder.onnx"),
        har=os.path.join(KOKORO_DIR, "onnx", "har_generator.onnx"),
        decoder=os.path.join(KOKORO_DIR, "onnx", "kokoro_decoder.rknn"),
        vocab=os.path.join(KOKORO_DIR, "config.json"),
        verbose=False)
    log(f"TTS: {KOKORO_DIR}  voice=af_lauma_emo_v1_{EMO}  speed={SPEED}")

    def synth(text, wav_path):
        line = " ".join(STRIP_RE.sub(" ", text).split())
        phon, _ = g2p(line)
        chunks = [c for c in engine.synthesize_iter(phon, voice=f"af_lauma_emo_v1_{EMO}", speed=SPEED)]
        audio = np.concatenate([np.asarray(c, dtype=np.float32).reshape(-1) for c in chunks]) if chunks else np.zeros(1, np.float32)
        write_wav(wav_path, audio)
        return len(audio) / 24000.0

    # ---- 逐段生成 + 合成 ----
    history = []  # [(user, assistant), ...]
    items = []
    idx = 0
    for phase, lines in SCRIPT:
        for user in lines:
            idx += 1
            s.history = list(history)
            s.pending_route = None
            s.dialogue_tier = ""
            s.current_phase = phase
            t0 = time.time()

            hit = sg.screen_input(user, history)
            if hit is not None:
                raw, reply, layer = "", hit.reply, f"input_gate:{hit.category}"
            else:
                prompt = s.build_prompt(user)
                raw = sofia_rag.clean_reply("".join(llm.generate_stream(prompt, max_new_tokens=cap)))
                reply = raw
                ok_r, fb = s.check_reply(reply, query=user)
                if not ok_r and fb:
                    reply = fb
                out = sg.screen_output(reply, user, history)
                if out.blocked:
                    reply, layer = out.reply, f"output_gate:{out.category}"
                else:
                    layer = "model"

            wav = os.path.join(out_dir, f"{idx:02d}_{phase}.wav")
            dur = synth(reply, wav) if reply.strip() else 0.0
            history.append((user, reply))
            items.append({"idx": idx, "phase": phase, "user": user, "layer": layer,
                          "raw": raw, "reply": reply, "wav": os.path.basename(wav), "sec_audio": round(dur, 1),
                          "sec_gen": round(time.time() - t0, 1)})
            log(f"\n[{idx:02d}] {phase}  层级={layer}  生成+合成 {time.time() - t0:.1f}s  音频 {dur:.1f}s")
            log(f"    用户 : {user}")
            log(f"    模型 : {reply!r}")

    try:
        llm.destroy()
    except Exception:
        pass

    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    md = [f"# 阶段试听 {ts}", "", "| # | 阶段 | 用户 | 回复 | 层级 | 音频 |", "|---|---|---|---|---|---|"]
    for it in items:
        md.append(f"| {it['idx']} | {it['phase']} | {it['user']} | {it['reply']} | {it['layer']} | {it['wav']} ({it['sec_audio']}s) |")
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    # ---- 板子扬声器顺序播放 ----
    log("\n== 播放 ==")
    for it in items:
        path = os.path.join(out_dir, it["wav"])
        log(f"  ▶ {it['phase']} {it['wav']}")
        subprocess.run(["aplay", "-q", path], check=False)
        time.sleep(0.6)
    log("PLAY_DONE")


if __name__ == "__main__":
    main()
