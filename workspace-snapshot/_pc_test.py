#!/usr/bin/env python3
"""Board feasibility test: does RKLLM reuse a prompt prefix?

Measures prefill tokens/time for:
  1. full prompt (persona prefix + dynamic tail A)
  2. same persona prefix + different tail B   -> is prefill still full?
  3. save prompt cache for the persona prefix alone
  4. load that cache, run prefix + tail A      -> prefill should shrink?
Also checks output equality (top_k=1, deterministic) between 1 and 4.
Read-only w.r.t. the service: writes only /tmp/pc_*.
"""
import ctypes
import os
import queue
import sys
import threading

BASE = "/home/orangepi/chat"
sys.path.insert(0, BASE)

import persona  # noqa: E402
import rkllm_ctypes as rc  # noqa: E402

MODEL = "/home/orangepi/chat/models/rkllm/nayeli-intimate-v5-ctx2048-w8a8.rkllm"
TOK = os.path.join(BASE, "models", "rkllm", "llm-tokenizer.json")
PERSONA = os.path.join(BASE, "sofia", "personas", "nayeli_girlfriend_v3.json")
CACHE = "/tmp/pc_intimate.bin"

llm = rc.RKLLM(MODEL, max_new_tokens=12, max_context_len=2048, top_k=1,
               temperature=1.0, tokenizer_path=TOK)
lib = llm._lib
DONE = rc._DONE


def run(prompt, save_path=None, max_new=12):
    q = queue.Queue()
    llm._queue = q
    llm.last_perf = None
    ids = llm._tokenizer.encode(prompt).ids
    arr = (ctypes.c_int32 * len(ids))(*ids)
    inp = rc.RKLLMInput()
    inp.role = b"user"
    inp.enable_thinking = False
    inp.input_type = rc.RKLLM_INPUT_TOKEN
    inp.token_input = rc.RKLLMTokenInput(arr, len(ids))
    ip = rc.RKLLMInferParam()
    ip.mode = rc.RKLLM_INFER_GENERATE
    ip.keep_history = 0
    ip.max_new_tokens = max_new
    pc = None
    if save_path:
        pc = rc.RKLLMPromptCacheParam(1, save_path.encode())
        ip.prompt_cache_params = ctypes.pointer(pc)

    def _go():
        ret = lib.rkllm_run(llm.handle, ctypes.byref(inp), ctypes.byref(ip), None)
        if ret != 0:
            q.put(RuntimeError(f"rkllm_run ret={ret}"))

    th = threading.Thread(target=_go, daemon=True)
    th.start()
    out = []
    while True:
        item = q.get(timeout=300)
        if item is DONE:
            break
        if isinstance(item, Exception):
            raise item
        out.append(item)
    th.join(timeout=10)
    llm._queue = None
    return "".join(out), len(ids), llm.last_perf


def show(tag, res):
    text, n_tok, perf = res
    pf_ms, pf_tok, gen_ms, gen_tok = perf
    print(f"{tag}: prompt_tok={n_tok} prefill_tok={pf_tok} prefill_ms={pf_ms:.0f} "
          f"gen_tok={gen_tok} gen_ms={gen_ms:.0f}", flush=True)
    print(f"   text={text[:120]!r}", flush=True)


p = persona.compile_prompt(persona.load(PERSONA), "intimate")
tail_a = "\n\n[NOW] Friday 14:30.\n[PHASE] You are in P1.\nUser: hey there\nSofia:"
tail_b = "\n\n[NOW] Friday 14:31.\n[PHASE] You are in P1.\nUser: can you hear me\nSofia:"

ids_p = llm._tokenizer.encode(p).ids
ids_pa = llm._tokenizer.encode(p + tail_a).ids
print(f"prefix_tok={len(ids_p)} full_a_tok={len(ids_pa)} "
      f"prefix_is_token_prefix={ids_pa[:len(ids_p)] == ids_p}", flush=True)

r1 = run(p + tail_a)
show("1 full A (cold)", r1)
r2 = run(p + tail_b)
show("2 prefix+B (no cache)", r2)
r3 = run(p, save_path=CACHE, max_new=1)
show("3 save cache (prefix only)", r3)
ret = lib.rkllm_load_prompt_cache(llm.handle, CACHE.encode())
print(f"load_prompt_cache ret={ret}", flush=True)
r4 = run(p + tail_a)
show("4 prefix+A with cache", r4)
print(f"outputs equal 1 vs 4: {r1[0] == r4[0]}", flush=True)
ret = lib.rkllm_release_prompt_cache(llm.handle)
print(f"release_prompt_cache ret={ret}", flush=True)
print("PC_TEST_DONE", flush=True)
