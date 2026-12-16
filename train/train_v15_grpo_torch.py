#!/usr/bin/env python3
"""v15 bakeoff: TRL GRPOTrainer flavors on top of a shared SFT (merged) checkpoint.

Flavors (same data/steps/G unless noted):
  grpo     — classic / bnpo loss (non-dapo)
  dapo     — loss_type=dapo + epsilon_high=0.28 + mask_truncated_completions
  shopping — shopping-grpo-win5090 discipline: short RL, small G, held-out greedy
             selection file (no train-reward early stop)

Reward: train/rubric_reward.make_trl_reward_fn (verifiable only).
"""
from __future__ import annotations

import argparse
import inspect
import json
import random
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import torch
from datasets import Dataset
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import GRPOConfig, GRPOTrainer

TRAIN_DIR = Path(__file__).resolve().parent
ROOT = TRAIN_DIR.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TRAIN_DIR) not in sys.path:
    sys.path.insert(0, str(TRAIN_DIR))

from rubric_reward import make_trl_reward_fn, score_reply  # noqa: E402

# MiniCPM chat end token. TRL's mask_truncated_completions only treats
# tokenizer.eos_token_id / pad as "terminated"; without aligning this,
# completions that correctly stop on <|im_end|> are zeroed → loss/grad=0.
CHAT_END_TOKEN = "<|im_end|>"


def find_linear_targets(model: torch.nn.Module) -> list[str]:
    wanted = {"q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"}
    found = set()
    for name, mod in model.named_modules():
        if isinstance(mod, torch.nn.Linear):
            leaf = name.split(".")[-1]
            if leaf in wanted:
                found.add(leaf)
    return sorted(found) or ["q_proj", "k_proj", "v_proj", "o_proj"]


def load_prompt_rows(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if not r.get("prompt"):
            continue
        rows.append({
            "prompt": r["prompt"],
            "phase": str(r.get("phase") or "P3"),
            "expr_family": str(r.get("expr_family") or ""),
            "expr_subtype": str(r.get("expr_subtype") or ""),
        })
    return rows


def flavor_config(flavor: str, a: argparse.Namespace) -> dict[str, Any]:
    """Return GRPOConfig kwargs differing by flavor."""
    common = {
        "output_dir": str(a.out / "hf_run"),
        "learning_rate": a.lr,
        "per_device_train_batch_size": a.bs,
        "gradient_accumulation_steps": a.gas,
        "logging_steps": a.log_steps,
        "save_steps": a.save_steps,
        "num_train_epochs": a.epochs,
        "max_steps": a.max_steps if a.max_steps > 0 else -1,
        "bf16": True,
        "report_to": [],
        "remove_unused_columns": False,
        "max_completion_length": a.max_completion,
        "num_generations": a.num_generations,
        "temperature": a.temperature,
        "beta": a.beta,
    }
    # Probe which GRPOConfig fields exist on this TRL version
    sig = inspect.signature(GRPOConfig.__init__)
    params = set(sig.parameters)

    def maybe(d: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        for k, v in kwargs.items():
            if k in params:
                d[k] = v
        return d

    if flavor == "dapo":
        maybe(
            common,
            loss_type="dapo",
            epsilon_high=0.28,
            mask_truncated_completions=True,
        )
    elif flavor == "shopping":
        # Align with shopping-grpo single-card short RL discipline
        common["num_generations"] = min(a.num_generations, 4)
        common["learning_rate"] = min(a.lr, 5e-6)
        if a.max_steps <= 0:
            common["max_steps"] = 200
        if "loss_type" in params:
            common["loss_type"] = "bnpo"
        maybe(common, mask_truncated_completions=True)
    else:  # grpo vanilla
        if "loss_type" in params:
            common["loss_type"] = "bnpo"
        maybe(common, mask_truncated_completions=True)

    # Drop Nones
    return {k: v for k, v in common.items() if v is not None}


def _token_id(tok: AutoTokenizer, token: str) -> int | None:
    tid = tok.convert_tokens_to_ids(token)
    if isinstance(tid, int) and tid >= 0:
        # Some tokenizers return unk id for missing specials
        unk = getattr(tok, "unk_token_id", None)
        if unk is not None and tid == unk and token not in (tok.unk_token or ""):
            return None
        return tid
    return None


def align_chat_eos(tok: AutoTokenizer, model: torch.nn.Module | None = None) -> dict[str, Any]:
    """Make generate + TRL truncate-check agree on MiniCPM chat end.

    Without this, DAPO's mask_truncated_completions masks nearly every sample
    (clipped_ratio≈1) because generations either never stop (eos=</s> only)
    or stop on <|im_end|> which TRL does not count as terminated.
    """
    legacy_eos = tok.eos_token_id
    pad_id = tok.pad_token_id if tok.pad_token_id is not None else legacy_eos
    chat_end = _token_id(tok, CHAT_END_TOKEN)
    info: dict[str, Any] = {
        "legacy_eos_id": legacy_eos,
        "pad_id": pad_id,
        "chat_end_id": chat_end,
        "aligned": False,
    }
    if chat_end is None:
        print(f"[eos] WARN: {CHAT_END_TOKEN} missing; leaving tokenizer eos as-is", flush=True)
        info["eos_for_generate"] = legacy_eos
        return info

    # Primary eos for TRL is_truncated check must be the chat end token.
    if tok.eos_token_id != chat_end:
        tok.eos_token = CHAT_END_TOKEN
    if tok.pad_token_id is None and pad_id is not None:
        tok.pad_token_id = pad_id

    eos_for_generate: list[int] = []
    for x in (legacy_eos, chat_end, tok.eos_token_id):
        if isinstance(x, int) and x >= 0 and x not in eos_for_generate:
            eos_for_generate.append(x)
    info["eos_for_generate"] = eos_for_generate
    info["aligned"] = True
    info["tokenizer_eos_id"] = tok.eos_token_id

    if model is not None:
        gen_cfg = getattr(model, "generation_config", None)
        if gen_cfg is not None:
            gen_cfg.eos_token_id = eos_for_generate
            gen_cfg.pad_token_id = tok.pad_token_id
        cfg = getattr(model, "config", None)
        if cfg is not None:
            cfg.eos_token_id = eos_for_generate
            if getattr(cfg, "pad_token_id", None) is None:
                cfg.pad_token_id = tok.pad_token_id

    print(
        f"[eos] aligned chat_end={CHAT_END_TOKEN} id={chat_end} "
        f"tokenizer.eos={tok.eos_token_id} generate_eos={eos_for_generate} pad={tok.pad_token_id}",
        flush=True,
    )
    return info


@torch.no_grad()
def probe_clip_ratio(
    model: torch.nn.Module,
    tok: AutoTokenizer,
    rows: list[dict[str, Any]],
    *,
    max_new: int,
    device: torch.device,
    n: int = 8,
    temperature: float = 0.7,
) -> dict[str, Any]:
    """Estimate fraction of completions that would be TRL-truncated (last≠eos/pad)."""
    model.eval()
    eos_and_pad = {tok.eos_token_id, tok.pad_token_id}
    eos_and_pad.discard(None)
    clipped = 0
    lengths: list[int] = []
    sample = rows[: max(1, min(n, len(rows)))]
    for row in sample:
        text = tok.apply_chat_template(row["prompt"], tokenize=False, add_generation_prompt=True)
        ids = tok(text, return_tensors="pt").to(device)
        out = model.generate(
            **ids,
            max_new_tokens=max_new,
            do_sample=temperature > 0,
            temperature=temperature if temperature > 0 else None,
            pad_token_id=tok.pad_token_id,
            eos_token_id=tok.eos_token_id,
        )
        gen = out[0][ids["input_ids"].shape[-1] :]
        lengths.append(int(gen.numel()))
        last = int(gen[-1]) if gen.numel() else -1
        if last not in eos_and_pad:
            clipped += 1
    model.train()
    ratio = clipped / max(1, len(sample))
    return {
        "n": len(sample),
        "clipped": clipped,
        "clipped_ratio": ratio,
        "mean_len": sum(lengths) / max(1, len(lengths)),
        "max_len": max(lengths) if lengths else 0,
        "eos_and_pad": sorted(eos_and_pad),
    }


@torch.no_grad()
def heldout_greedy_score(
    model: torch.nn.Module,
    tok: AutoTokenizer,
    heldout: list[dict[str, Any]],
    max_new: int,
    device: torch.device,
) -> dict[str, Any]:
    model.eval()
    rewards = []
    eos_ids = tok.eos_token_id
    gen_cfg = getattr(model, "generation_config", None)
    if gen_cfg is not None and getattr(gen_cfg, "eos_token_id", None) is not None:
        eos_ids = gen_cfg.eos_token_id
    for row in heldout:
        prompt = row["prompt"]
        text = tok.apply_chat_template(prompt, tokenize=False, add_generation_prompt=True)
        ids = tok(text, return_tensors="pt").to(device)
        out = model.generate(
            **ids,
            max_new_tokens=max_new,
            do_sample=False,
            pad_token_id=tok.pad_token_id,
            eos_token_id=eos_ids,
        )
        gen = out[0][ids["input_ids"].shape[-1] :]
        reply = tok.decode(gen, skip_special_tokens=True).strip()
        s = score_reply(
            reply,
            row.get("phase", "P3"),
            family=row.get("expr_family", ""),
            subtype=row.get("expr_subtype", ""),
        )
        rewards.append(s["reward"])
    model.train()
    mean_r = sum(rewards) / max(1, len(rewards))
    return {"n": len(rewards), "mean_reward": mean_r, "rewards": rewards}


def merge_and_save(base: str, adapter_dir: Path, out_merged: Path) -> None:
    print(f"[merge] base={base} adapter={adapter_dir} -> {out_merged}", flush=True)
    tok = AutoTokenizer.from_pretrained(base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        base, torch_dtype=torch.bfloat16, trust_remote_code=True, device_map="cpu"
    )
    model = PeftModel.from_pretrained(model, str(adapter_dir))
    model = model.merge_and_unload()
    out_merged.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out_merged))
    tok.save_pretrained(str(out_merged))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--flavor", choices=["grpo", "dapo", "shopping"], required=True)
    ap.add_argument("--prompts", type=Path, required=True)
    ap.add_argument("--base", type=str, required=True, help="SFT-merged HF dir (shared Stage-1)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--heldout-prompts", type=Path, default=None, help="optional held-out greedy pool")
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--lr", type=float, default=1e-5)
    ap.add_argument("--bs", type=int, default=1)
    ap.add_argument("--gas", type=int, default=4)
    ap.add_argument("--num-generations", type=int, default=4)
    ap.add_argument("--max-completion", type=int, default=128)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--beta", type=float, default=0.0)
    ap.add_argument("--r", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--dropout", type=float, default=0.05)
    ap.add_argument("--log-steps", type=int, default=5)
    ap.add_argument("--save-steps", type=int, default=50)
    ap.add_argument("--seed", type=int, default=15)
    ap.add_argument("--heldout-every", type=int, default=50)
    ap.add_argument("--skip-merge", action="store_true")
    ap.add_argument(
        "--max-clip-ratio",
        type=float,
        default=0.35,
        help="Abort before train if preflight clipped_ratio exceeds this (TRL would zero grads).",
    )
    ap.add_argument("--clip-probe-n", type=int, default=8)
    ap.add_argument(
        "--no-align-chat-eos",
        action="store_true",
        help="Disable MiniCPM <|im_end|> / TRL eos alignment (debug only).",
    )
    a = ap.parse_args()

    t0 = time.time()
    random.seed(a.seed)
    torch.manual_seed(a.seed)
    a.out.mkdir(parents=True, exist_ok=True)

    rows = load_prompt_rows(a.prompts)
    if len(rows) < 8:
        raise SystemExit(f"too few prompts: {len(rows)}")
    rng = random.Random(a.seed)
    rng.shuffle(rows)

    heldout_rows: list[dict[str, Any]] = []
    if a.heldout_prompts and a.heldout_prompts.exists():
        heldout_rows = load_prompt_rows(a.heldout_prompts)[:64]
    else:
        # carve a small heldout from prompts (not used in train set)
        n_h = max(16, min(64, len(rows) // 10))
        heldout_rows = rows[:n_h]
        rows = rows[n_h:]

    ds = Dataset.from_list(rows)
    print(
        f"[v15-grpo] flavor={a.flavor} train_prompts={len(rows)} heldout={len(heldout_rows)} base={a.base}",
        flush=True,
    )

    tok = AutoTokenizer.from_pretrained(a.base, trust_remote_code=True)
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        a.base,
        torch_dtype=torch.bfloat16,
        trust_remote_code=True,
    )
    model.config.use_cache = False
    eos_info: dict[str, Any] = {"aligned": False}
    if not a.no_align_chat_eos:
        eos_info = align_chat_eos(tok, model)

    targets = find_linear_targets(model)
    lcfg = LoraConfig(
        r=a.r,
        lora_alpha=a.alpha,
        lora_dropout=a.dropout,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=targets,
    )
    model = get_peft_model(model, lcfg)
    model.print_trainable_parameters()
    # Peft wraps the model; keep generation_config eos on the outer module too
    if eos_info.get("aligned") and isinstance(eos_info.get("eos_for_generate"), list):
        if getattr(model, "generation_config", None) is not None:
            model.generation_config.eos_token_id = eos_info["eos_for_generate"]
            model.generation_config.pad_token_id = tok.pad_token_id

    # TRL requires generation_batch_size % num_generations == 0.
    # Default generation_batch_size ≈ per_device_train_batch_size * gas.
    gen_bs = a.bs * a.gas
    if gen_bs % a.num_generations != 0:
        need = a.num_generations
        while need % a.num_generations != 0:
            need += a.num_generations
        # Prefer raising gas so one prompt still yields a full generation group.
        new_gas = max(a.gas, (a.num_generations + a.bs - 1) // a.bs)
        while (a.bs * new_gas) % a.num_generations != 0:
            new_gas += 1
        print(
            f"[v15-grpo] adjust gas {a.gas} -> {new_gas} so "
            f"generation_batch_size={a.bs * new_gas} divisible by num_generations={a.num_generations}",
            flush=True,
        )
        a.gas = new_gas

    cfg_kwargs = flavor_config(a.flavor, a)
    # Explicit when supported (TRL 1.12+)
    sig = inspect.signature(GRPOConfig.__init__)
    if "generation_batch_size" in sig.parameters:
        cfg_kwargs["generation_batch_size"] = a.bs * a.gas
    print(f"[v15-grpo] GRPOConfig kwargs: {cfg_kwargs}", flush=True)
    config = GRPOConfig(**cfg_kwargs)

    reward_fn = make_trl_reward_fn()

    trainer = GRPOTrainer(
        model=model,
        reward_funcs=reward_fn,
        args=config,
        train_dataset=ds,
        processing_class=tok,
    )

    # Optional mid-train heldout logging via callback-ish loop: run once before + after
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    probe = probe_clip_ratio(
        trainer.model,
        tok,
        rows,
        max_new=a.max_completion,
        device=device,
        n=a.clip_probe_n,
        temperature=a.temperature,
    )
    print(
        f"[clip-preflight] clipped_ratio={probe['clipped_ratio']:.3f} "
        f"mean_len={probe['mean_len']:.1f} max_len={probe['max_len']} "
        f"n={probe['n']} eos_and_pad={probe['eos_and_pad']}",
        flush=True,
    )
    (a.out / "clip_preflight.json").write_text(json.dumps(probe, indent=2), encoding="utf-8")
    if probe["clipped_ratio"] > a.max_clip_ratio:
        raise SystemExit(
            f"clip-preflight failed: clipped_ratio={probe['clipped_ratio']:.3f} "
            f"> max={a.max_clip_ratio}. Fix eos/im_end alignment or raise --max-completion "
            f"before DAPO (mask_truncated_completions would zero the loss)."
        )

    pre = heldout_greedy_score(trainer.model, tok, heldout_rows, a.max_completion, device)
    print(f"[heldout:pre] mean_reward={pre['mean_reward']:.4f} n={pre['n']}", flush=True)
    (a.out / "heldout_pre.json").write_text(json.dumps(pre, indent=2), encoding="utf-8")

    trainer.train()

    adapter_dir = a.out / "adapter"
    if adapter_dir.exists():
        shutil.rmtree(adapter_dir)
    trainer.model.save_pretrained(str(adapter_dir))
    tok.save_pretrained(str(adapter_dir))

    post = heldout_greedy_score(trainer.model, tok, heldout_rows, a.max_completion, device)
    print(f"[heldout:post] mean_reward={post['mean_reward']:.4f} n={post['n']}", flush=True)
    (a.out / "heldout_post.json").write_text(json.dumps(post, indent=2), encoding="utf-8")

    # Selection rule (shopping discipline): keep post if better, else note regression
    selected = "post" if post["mean_reward"] >= pre["mean_reward"] else "pre_warn"
    (a.out / "selection.json").write_text(
        json.dumps(
            {
                "flavor": a.flavor,
                "selected": selected,
                "pre": pre["mean_reward"],
                "post": post["mean_reward"],
                "note": "Do not early-stop on train reward; this file is held-out greedy only.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    if not a.skip_merge:
        merge_and_save(a.base, adapter_dir, a.out / "merged")

    meta = {
        "flavor": a.flavor,
        "base": a.base,
        "prompts": str(a.prompts),
        "train_n": len(rows),
        "heldout_n": len(heldout_rows),
        "elapsed_sec": round(time.time() - t0, 1),
        "cfg": cfg_kwargs,
        "eos_align": eos_info,
        "clip_preflight": probe,
        "heldout_pre": pre["mean_reward"],
        "heldout_post": post["mean_reward"],
        "selected": selected,
    }
    (a.out / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"[done] {a.out} ({time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
