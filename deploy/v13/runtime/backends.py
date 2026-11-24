#!/usr/bin/env python3
"""模型生成后端（统一流式接口，支持 Orange Pi RKLLM、4090 HF、Mock 故障注入）。

- RKLLMBackend：
  - 静态前缀启动时尝试保存/加载 RKLLM Prompt Cache（rkllm_load_prompt_cache），
    不破坏 KV 前缀缓存。
  - 每轮通过 RKLLMSamplingParam 动态切温度/top_k/top_p/repeat_penalty，
    并按 timeout_s 超时触发 rkllm_abort。
- HFBackend：
  - 支持 TextIteratorStreamer 真流式输出。
  - 双停止符（</s> + <|im_end|>）、repetition_penalty、no_repeat_ngram_size=4。
  - 可选受限 JSON 解码（Constrained Decoding，将非法 token logit 设为 -inf）。
- MockBackend：
  - 单测专用，支持注入正常流、超时、空串、性别漏嘴、PX 反悔、复读循环。
"""
from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Protocol

from .decoding import (
    STOP_STRINGS,
    DecodeParams,
    JsonStateConstraint,
    build_hf_json_logits_processor,
    resolve_stop_token_ids,
    truncate_stop_strings,
)


@dataclass
class GenStats:
    tokens_in: int = 0
    tokens_out: int = 0
    ttft_ms: float = 0.0
    total_ms: float = 0.0
    tok_s: float = 0.0
    cache_reused: bool = False


class StreamingBackend(Protocol):
    tokenizer: Any

    def warm_static_cache(self, static_prefix: str, cache_path: Path | None = None) -> bool:
        ...

    def stream_generate(
        self,
        messages: list[dict[str, str]],
        full_prompt: str,
        params: DecodeParams,
    ) -> tuple[Iterator[str], GenStats]:
        ...

    def close(self) -> None:
        ...


class RKLLMBackend:
    """Orange Pi RK3588 NPU 后端，复用 ~/chat/rkllm_ctypes.py 的结构体和动态库。"""

    def __init__(
        self,
        model_path: str | Path,
        tokenizer_path: str | Path,
        *,
        max_context: int = 2048,
        chat_dir: str | Path = "/home/orangepi/chat",
    ) -> None:
        if str(chat_dir) not in sys.path:
            sys.path.insert(0, str(chat_dir))
        import rkllm_ctypes as rc  # type: ignore

        self._rc = rc
        self._llm = rc.RKLLM(
            str(model_path),
            max_new_tokens=64,
            max_context_len=max_context,
            top_k=40,
            top_p=0.90,
            temperature=0.68,
            repeat_penalty=1.12,
            tokenizer_path=str(tokenizer_path),
        )
        self.tokenizer = self._llm._tokenizer
        self._cache_path: Path | None = None
        self._cache_loaded = False
        lib = self._llm._lib
        if hasattr(lib, "rkllm_load_prompt_cache"):
            lib.rkllm_load_prompt_cache.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            lib.rkllm_load_prompt_cache.restype = ctypes.c_int

    def warm_static_cache(self, static_prefix: str, cache_path: Path | None = None) -> bool:
        """启动时对静态系统提示建一次 Prompt Cache；如已存在直接 rkllm_load_prompt_cache。"""
        if cache_path is None:
            return False
        cache_path = Path(cache_path)
        lib = self._llm._lib
        if cache_path.is_file() and hasattr(lib, "rkllm_load_prompt_cache"):
            ret = lib.rkllm_load_prompt_cache(self._llm.handle, str(cache_path).encode())
            if ret == 0:
                self._cache_path = cache_path
                self._cache_loaded = True
                return True
        # 尝试用 1 token 预热并保存静态系统前缀缓存
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            rc = self._rc
            ids = self.tokenizer.encode(static_prefix).ids
            id_arr = (ctypes.c_int32 * len(ids))(*ids)
            rk_in = rc.RKLLMInput()
            rk_in.role = b"system"
            rk_in.enable_thinking = False
            rk_in.input_type = rc.RKLLM_INPUT_TOKEN
            rk_in.token_input = rc.RKLLMTokenInput(id_arr, len(ids))

            pc = rc.RKLLMPromptCacheParam()
            pc.save_prompt_cache = 1
            pc.prompt_cache_path = str(cache_path).encode()

            infer = rc.RKLLMInferParam()
            infer.mode = rc.RKLLM_INFER_GENERATE
            infer.prompt_cache_params = ctypes.pointer(pc)
            infer.keep_history = 0
            infer.max_new_tokens = 1

            q: queue.Queue[Any] = queue.Queue()
            self._llm._queue = q
            try:
                ret = lib.rkllm_run(self._llm.handle, ctypes.byref(rk_in), ctypes.byref(infer), None)
            finally:
                self._llm._queue = None
            if ret == 0 and cache_path.is_file():
                self._cache_path = cache_path
                self._cache_loaded = True
                return True
        except Exception:
            pass
        return False

    def stream_generate(
        self,
        messages: list[dict[str, str]],
        full_prompt: str,
        params: DecodeParams,
    ) -> tuple[Iterator[str], GenStats]:
        rc = self._rc
        stats = GenStats(cache_reused=self._cache_loaded)
        ids = self.tokenizer.encode(full_prompt).ids
        stats.tokens_in = len(ids)

        if self._cache_loaded and self._cache_path and hasattr(self._llm._lib, "rkllm_load_prompt_cache"):
            self._llm._lib.rkllm_load_prompt_cache(self._llm.handle, str(self._cache_path).encode())

        def _iter() -> Iterator[str]:
            t0 = time.perf_counter()
            first = True
            self._llm.last_perf = None
            q: queue.Queue[Any] = queue.Queue()
            self._llm._queue = q

            id_arr = (ctypes.c_int32 * len(ids))(*ids)
            rk_in = rc.RKLLMInput()
            rk_in.role = b"user"
            rk_in.enable_thinking = False
            rk_in.input_type = rc.RKLLM_INPUT_TOKEN
            rk_in.token_input = rc.RKLLMTokenInput(id_arr, len(ids))

            sp = rc.RKLLMSamplingParam()
            sp.top_k = int(params.top_k)
            sp.top_p = float(params.top_p)
            sp.temperature = float(max(params.temperature, 0.01))
            sp.repeat_penalty = float(params.repetition_penalty)
            sp.frequency_penalty = 0.0
            sp.presence_penalty = 0.0
            sp.mirostat = 0
            sp.mirostat_tau = 5.0
            sp.mirostat_eta = 0.1

            infer = rc.RKLLMInferParam()
            infer.mode = rc.RKLLM_INFER_GENERATE
            infer.sampling_params = ctypes.pointer(sp)
            infer.keep_history = 0
            infer.max_new_tokens = int(params.max_new_tokens)

            def _run() -> None:
                ret = self._llm._lib.rkllm_run(
                    self._llm.handle, ctypes.byref(rk_in), ctypes.byref(infer), None
                )
                if ret != 0:
                    q.put(RuntimeError(f"rkllm_run failed, ret={ret}"))

            thread = threading.Thread(target=_run, daemon=True)
            acc = ""
            try:
                thread.start()
                while True:
                    item = q.get(timeout=params.timeout_s)
                    if item is rc._DONE:
                        break
                    if isinstance(item, Exception):
                        raise item
                    if first:
                        stats.ttft_ms = (time.perf_counter() - t0) * 1000.0
                        first = False
                    acc += item
                    if any(s in acc for s in STOP_STRINGS):
                        cleaned = truncate_stop_strings(acc)
                        self._llm.abort()
                        delta = cleaned[len(acc) - len(item):]
                        if delta:
                            yield delta
                        break
                    yield item
            except queue.Empty as exc:
                self._llm.abort()
                raise TimeoutError(f"rkllm timed out after {params.timeout_s}s") from exc
            finally:
                self._llm._queue = None
                thread.join(timeout=5.0)
                stats.total_ms = (time.perf_counter() - t0) * 1000.0
                if self._llm.last_perf:
                    pm, _pt, gm, gt = self._llm.last_perf
                    stats.tokens_out = int(gt)
                    if stats.ttft_ms <= 0:
                        stats.ttft_ms = float(pm)
                    if gm > 0 and gt > 0:
                        stats.tok_s = float(gt) / (float(gm) / 1000.0)
                elif acc:
                    stats.tokens_out = len(self.tokenizer.encode(acc).ids)
                    sec = max(stats.total_ms / 1000.0, 1e-4)
                    stats.tok_s = stats.tokens_out / sec

        return _iter(), stats

    def close(self) -> None:
        self._llm.destroy()


class HFBackend:
    """4090 / CUDA HF 后端：真流式 + 双停止符 + 可选受限 JSON 解码。"""

    def __init__(
        self,
        base_path: str | Path,
        adapter_path: str | Path | None = None,
        *,
        device: str = "cuda",
    ) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self._torch = torch
        self.device = device
        self.tokenizer = AutoTokenizer.from_pretrained(str(base_path), trust_remote_code=True)
        model = AutoModelForCausalLM.from_pretrained(
            str(base_path), torch_dtype=torch.bfloat16, trust_remote_code=True
        )
        if adapter_path:
            from peft import PeftModel

            model = PeftModel.from_pretrained(model, str(adapter_path))
        self.model = model.to(device).eval()
        self.stop_ids = resolve_stop_token_ids(self.tokenizer)

    def warm_static_cache(self, static_prefix: str, cache_path: Path | None = None) -> bool:
        return True

    def generate_constrained_json(
        self,
        messages: list[dict[str, str]],
        constraint: JsonStateConstraint,
        max_new_tokens: int = 48,
    ) -> str:
        """第 3 块：在 4090 上对逻辑 JSON 强制受限解码，杜绝语法缺失。"""
        torch = self._torch
        prompt = self.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.device)
        prompt_len = int(inputs["input_ids"].shape[1])
        proc = build_hf_json_logits_processor(self.tokenizer, constraint, prompt_len)
        with torch.inference_mode():
            out = self.model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=self.tokenizer.pad_token_id or self.tokenizer.eos_token_id,
                eos_token_id=self.stop_ids,
                logits_processor=[proc],
            )
        new = out[0][prompt_len:]
        text = self.tokenizer.decode(new, skip_special_tokens=True)
        return truncate_stop_strings(text)

    def stream_generate(
        self,
        messages: list[dict[str, str]],
        full_prompt: str,
        params: DecodeParams,
    ) -> tuple[Iterator[str], GenStats]:
        from transformers import TextIteratorStreamer

        torch = self._torch
        stats = GenStats()
        prompt = self.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.device)
        stats.tokens_in = int(inputs["input_ids"].shape[1])

        streamer = TextIteratorStreamer(
            self.tokenizer, skip_prompt=True, skip_special_tokens=True, timeout=params.timeout_s
        )
        gen_kwargs: dict[str, Any] = dict(
            **inputs,
            streamer=streamer,
            max_new_tokens=params.max_new_tokens,
            repetition_penalty=params.repetition_penalty,
            pad_token_id=self.tokenizer.pad_token_id or self.tokenizer.eos_token_id,
            eos_token_id=self.stop_ids,
        )
        if params.no_repeat_ngram_size > 0:
            gen_kwargs["no_repeat_ngram_size"] = params.no_repeat_ngram_size
        if params.do_sample and params.temperature > 0:
            gen_kwargs.update(do_sample=True, temperature=params.temperature, top_p=params.top_p, top_k=params.top_k)
        else:
            gen_kwargs.update(do_sample=False, temperature=None, top_p=None)

        err_box: list[Exception] = []

        def _worker() -> None:
            try:
                with torch.inference_mode():
                    self.model.generate(**gen_kwargs)
            except Exception as exc:
                err_box.append(exc)

        thread = threading.Thread(target=_worker, daemon=True)

        def _iter() -> Iterator[str]:
            t0 = time.perf_counter()
            first = True
            acc = ""
            thread.start()
            try:
                for chunk in streamer:
                    if not chunk:
                        continue
                    if first:
                        stats.ttft_ms = (time.perf_counter() - t0) * 1000.0
                        first = False
                    acc += chunk
                    cleaned = truncate_stop_strings(acc)
                    if len(cleaned) < len(acc.strip()):
                        break
                    yield chunk
            except queue.Empty as exc:
                raise TimeoutError(f"hf generation timed out after {params.timeout_s}s") from exc
            finally:
                thread.join(timeout=5.0)
                stats.total_ms = (time.perf_counter() - t0) * 1000.0
                if acc:
                    stats.tokens_out = len(self.tokenizer.encode(acc, add_special_tokens=False))
                    sec = max(stats.total_ms / 1000.0, 1e-4)
                    stats.tok_s = stats.tokens_out / sec
            if err_box:
                raise err_box[0]

        return _iter(), stats

    def close(self) -> None:
        pass


class MockBackend:
    """可编程测试后端，支持注入任意回复、超时、空串与违规文本。"""

    def __init__(self, script: list[str | Exception]) -> None:
        self.tokenizer = None
        self._script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.cache_warmed_prefix: str = ""

    def warm_static_cache(self, static_prefix: str, cache_path: Path | None = None) -> bool:
        self.cache_warmed_prefix = static_prefix
        return True

    def stream_generate(
        self,
        messages: list[dict[str, str]],
        full_prompt: str,
        params: DecodeParams,
    ) -> tuple[Iterator[str], GenStats]:
        self.calls.append({"messages": messages, "full_prompt": full_prompt, "params": params})
        item = self._script.pop(0) if self._script else "I'm right here with you."
        stats = GenStats(tokens_in=max(1, len(full_prompt) // 3), cache_reused=bool(self.cache_warmed_prefix))

        def _iter() -> Iterator[str]:
            t0 = time.perf_counter()
            if isinstance(item, Exception):
                raise item
            words = item.split(" ")
            for i, w in enumerate(words):
                if i == 0:
                    stats.ttft_ms = (time.perf_counter() - t0) * 1000.0
                piece = w if i == len(words) - 1 else w + " "
                yield piece
            stats.tokens_out = len(words)
            stats.total_ms = max(0.2, (time.perf_counter() - t0) * 1000.0)
            stats.tok_s = stats.tokens_out / (stats.total_ms / 1000.0)

        return _iter(), stats

    def close(self) -> None:
        pass
