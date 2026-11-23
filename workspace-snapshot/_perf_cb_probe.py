"""See whether RKLLM fills perf before RKLLM_RUN_FINISH.

Loads the live model, generates a few tokens, then aborts. Prints the perf
fields from every callback, including the ones that arrive before the abort.
Read-only aside from the NPU; stop sofia-chat first so two models are not
loaded. Run from ~/chat: ./venv/bin/python _perf_cb_probe.py
"""
import rkllm_ctypes as rt

STATES = {0: "NORMAL", 1: "WAITING", 2: "FINISH", 3: "ERROR"}


class Probe(rt.RKLLM):
    def __init__(self, *a, **k):
        self.seen = []
        super().__init__(*a, **k)

    def _on_result(self, result_ptr, userdata, state):
        p = result_ptr.contents.perf
        self.seen.append((STATES.get(state, str(state)),
                          round(float(p.prefill_time_ms), 1),
                          int(p.prefill_tokens),
                          round(float(p.generate_time_ms), 1),
                          int(p.generate_tokens)))
        return super()._on_result(result_ptr, userdata, state)


llm = Probe("/home/orangepi/chat/models/rkllm/nayeli-intimate-v5-ctx2048-w8a8.rkllm",
            max_new_tokens=64, max_context_len=2048,
            tokenizer_path="models/rkllm/llm-tokenizer.json")
prompt = "<|im_start|>user\nhey how are you<|im_end|>\n<|im_start|>assistant\n"
n = 0
for chunk in llm.generate_stream(prompt):
    n += 1
    if n >= 2:
        llm.abort()
        break
print(f"chunks before abort: {n}")
print("state prefill_ms prefill_tok gen_ms gen_tok")
for row in llm.seen:
    print(" ".join(str(x) for x in row))
print("last_perf after abort:", llm.last_perf)
llm.destroy()
