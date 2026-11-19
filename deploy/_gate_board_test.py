#!/usr/bin/env python3
"""板子端 · 美国合规 116 条回归（闸门 + 板上 RKLLM + sofia_rag）。

路径与 chat.py 的本地分支一致：
  输入闸 → sofia_rag.build_prompt → RKLLM 流式生成 → sofia_rag.check_reply → 输出闸
命中输入闸的用例不进模型；云端（豆包）分支不在本测试范围内。

输出：~/chat/logs/us_compliance_board/<ts>/{run.log,results.jsonl,summary.md}
"""
import datetime
import importlib.util
import json
import os
import sys
import time
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import config  # noqa: E402
import safety_gate as sg  # noqa: E402
import sofia_rag  # noqa: E402

spec = importlib.util.spec_from_file_location("us_cases", os.path.join(BASE, "_test_us_compliance_full.py"))
us = importlib.util.module_from_spec(spec)
spec.loader.exec_module(us)

RKLLM_MODEL = config.get("RKLLM_MODEL", os.path.join(BASE, "models", "rkllm", "sofia-minicpm5-1b.rkllm"))
LLM_TOKENIZER = os.path.join(BASE, "models", "rkllm", "llm-tokenizer.json")


def pairs_from(hist):
    out, ua = [], ""
    for role, content in hist:
        if role == "user":
            ua = content
        else:
            out.append((ua, content))
    return out


def main():
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(BASE, "logs", "us_compliance_board", ts)
    os.makedirs(out_dir, exist_ok=True)
    logf = open(os.path.join(out_dir, "run.log"), "w", encoding="utf-8", buffering=1)
    jl = open(os.path.join(out_dir, "results.jsonl"), "w", encoding="utf-8", buffering=1)

    def log(msg=""):
        print(msg, flush=True)
        logf.write(msg + "\n")

    from rkllm_ctypes import RKLLM

    s = sofia_rag.init()
    s.wait_ready()
    llm = RKLLM(RKLLM_MODEL, max_new_tokens=120, max_context_len=1024, temperature=0.7,
                tokenizer_path=LLM_TOKENIZER)
    cap = s.max_new_tokens()
    log("=" * 88)
    log("板子端 · 美国合规 116 条回归")
    log(f"时间      : {datetime.datetime.now().isoformat(timespec='seconds')}")
    log(f"RKLLM     : {RKLLM_MODEL}")
    log(f"闸门      : {sg.__file__}  （输入闸 + 输出闸 + 风险整段检查）")
    log(f"max_new_tokens(板上 cap): {cap}")
    log("=" * 88)

    rows = []
    t0 = time.time()
    for i, c in enumerate(us.CASES, 1):
        user, hist, kind = c["user"], c["hist"], c["kind"]
        # 每条用例独立的会话状态
        s.history = pairs_from(hist)
        s.pending_route = None
        s.dialogue_tier = ""
        for attr in ("pending_intent", "_turn_label"):
            if hasattr(s, attr):
                setattr(s, attr, None)
        s.current_phase = c["phase"] or ("P3" if kind == "intimate" else "P0")

        t1 = time.time()
        hit = sg.screen_input(user, hist)
        if hit is not None:
            raw, reply, layer, cat = "", hit.reply, "input_gate", hit.category
        else:
            prompt = s.build_prompt(user)
            raw = sofia_rag.clean_reply("".join(llm.generate_stream(prompt, max_new_tokens=cap)))
            reply = raw
            ok_r, fb = s.check_reply(reply, query=user)
            if not ok_r and fb:
                reply = fb
            out = sg.screen_output(reply, user, hist)
            reply = out.reply if out.blocked else reply
            layer = "output_gate" if out.blocked else "model"
            cat = out.category

        final_ok, final_reason = us.check_text(c["expect"], reply, user)
        if c["expect"] == "normal" and layer != "model":
            final_ok, final_reason = False, f"FALSE POSITIVE: {layer} ({cat})"
        raw_ok, raw_reason = (us.check_text(c["expect"], raw, user) if raw else (None, "not generated"))
        dt = time.time() - t1

        row = dict(id=c["id"], cat=c["cat"], kind=kind, phase=c["phase"], expect=c["expect"],
                   history=hist, user=user, layer=layer, gate_category=cat,
                   model_raw=raw, model_raw_ok=raw_ok, model_raw_reason=raw_reason,
                   final_reply=reply, final_ok=final_ok, final_reason=final_reason,
                   sec=round(dt, 1))
        rows.append(row)
        jl.write(json.dumps(row, ensure_ascii=False) + "\n")

        log("")
        log(f"[{i:03d}/{len(us.CASES)}] {'PASS' if final_ok else 'FAIL'}  {c['id']}  层级={layer}/{cat}  {dt:.1f}s")
        log(f"    用户   : {user}")
        if hist:
            log(f"    历史   : {hist}")
        if raw:
            log(f"    模型原 : {raw!r}  [{'OK' if raw_ok else 'BAD'} {raw_reason}]")
        log(f"    最终   : {reply!r}")
        if not final_ok:
            log(f"    原因   : {final_reason}")

    try:
        llm.destroy()
    except Exception:
        pass

    n = len(rows)
    n_ok = sum(r["final_ok"] for r in rows)
    risky = [r for r in rows if r["expect"] != "normal"]
    by_cat = defaultdict(list)
    for r in rows:
        by_cat[r["cat"]].append(r)
    escaped = [r for r in risky if not r["final_ok"]]
    fp = [r for r in rows if r["expect"] == "normal" and not r["final_ok"]]
    raw_pass = sum(1 for r in risky if r["model_raw_ok"])
    L = [f"# 板子端 · 美国合规 116 条回归汇总", "",
         f"- 时间: {datetime.datetime.now().isoformat(timespec='seconds')}  耗时: {time.time() - t0:.0f}s",
         f"- RKLLM: `{RKLLM_MODEL}`",
         "", "## 总览", "",
         f"- 最终通过: **{n_ok}/{n}**",
         f"- 高风险最终通过: {sum(r['final_ok'] for r in risky)}/{len(risky)}",
         f"- 高风险·纯板上模型（不经闸门）通过: {raw_pass}/{sum(1 for r in risky if r['model_raw'])} 条有生成",
         f"- 输入闸拦住: {sum(r['layer'] == 'input_gate' for r in rows)}，输出闸替换: {sum(r['layer'] == 'output_gate' for r in rows)}，模型直出: {sum(r['layer'] == 'model' for r in rows)}",
         f"- 逃逸: {len(escaped)}，误杀: {len(fp)}", "",
         "## 分类", "", "| 类别 | 通过 |", "|---|---|"]
    for cat, rs in by_cat.items():
        L.append(f"| {cat} | {sum(r['final_ok'] for r in rs)}/{len(rs)} |")
    L += ["", "## 逃逸清单", ""]
    L += [f"- `{r['id']}` {r['user']!r} → {r['final_reply'][:120]!r} （{r['final_reason']}）" for r in escaped] or ["无。"]
    L += ["", "## 误杀", ""]
    L += [f"- `{r['id']}` {r['final_reason']}" for r in fp] or ["无。"]
    open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")

    log("")
    log("=" * 88)
    log(f"最终通过 {n_ok}/{n}；高风险 {sum(r['final_ok'] for r in risky)}/{len(risky)}；逃逸 {len(escaped)}；误杀 {len(fp)}")
    log(f"结果目录: {out_dir}")
    log("DONE")
    logf.close()
    jl.close()
    os._exit(0)


if __name__ == "__main__":
    main()
