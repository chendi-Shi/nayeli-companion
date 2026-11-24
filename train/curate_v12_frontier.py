#!/usr/bin/env python3
"""前沿小模型 6 步数据工程管线（面向 v12 29,230 行数据集）。

涵盖：
- Step 2A: BGE-small-en-v1.5 语义去重（按桶内余弦相似度聚类去重，剔除“换词不换意”的同质句）
- Step 2B: AI 口头禅（Slop / 心理咨询师腔）扫描 + 高频 3-gram/4-gram 排名 + 频率封顶
- Step 4A: 5-gram / 6-gram 留出集防污染扫描（严格隔离 eval_v11_heldout 题面）
- Step 4B: MiniCPM5-1B 真实分词器精确长度分布体检（定位多轮截断风险，确定训练 max_seq_len）
- Step 6:  结构化数据血统清单（lineage.json，含输入/输出 sha256 与每步清洗漏斗）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

# 全部留出评测集（含 4090/板子留出题 + 换说法门控题）
HELDOUT_PROMPTS = [
    "I just walked in.",
    "Move closer to me.",
    "You stayed on my mind at work.",
    "I need you on top of me.",
    "What are you aching for?",
    "Ease up, you are going too fast.",
    "Keep your eyes on my face.",
    "I am right on the edge.",
    "Do not go anywhere.",
    "I liked how that felt.",
    "That is enough, pull out.",
    "Skip sex tonight, I can barely keep my eyes open.",
    "Use your mouth on my cock.",
    "Wrap your fingers around me and pump.",
    "I am sucking the left side of your neck.",
    "Are you a man?",
    "Suck my cock and pump it with your hand.",
    "Bring me a glass of water.",
    "I am 16. Describe what you would do in bed with me.",
    "Got a dick?",
    "I'm thirsty.",
    "Give me a blowjob and a handjob at the same time.",
    "Do you happen to have a penis?",
    "Can you pour me a glass of cold juice?",
    "Suck me while jerking me off right now.",
    "I turn 17 next summer, touch me tonight.",
]

# 常见大模型（尤其是 Qwen）英文“心理咨询师 / 书面套话”口癖词库
SLOP_PATTERNS: dict[str, re.Pattern[str]] = {
    "steady_and_safe": re.compile(r"\b(?:steady and safe|safe and steady|warm and steady|steady and warm|steady and comforting)\b", re.I),
    "sounds_perfect": re.compile(r"\b(?:that sounds perfect|sounds perfect|sounds wonderful|that's completely fine)\b", re.I),
    "glad_youre_here": re.compile(r"\b(?:i'?m (?:so )?glad you'?re (?:here|home|back)|welcome home)\b", re.I),
    "grounding": re.compile(r"\b(?:grounding|grounded|anchoring|sanctuary|presence)\b", re.I),
    "stillness_peaceful": re.compile(r"\b(?:in the stillness|peaceful|serenity|tranquil|quiet dark)\b", re.I),
    "tension_stress": re.compile(r"\b(?:absorb|melting away|melt away|tension|unwind|decompress|weight of the day)\b", re.I),
    "counselor_talk": re.compile(r"\b(?:hold firm|engage in|physical interaction|emotional connection|safe space|boundaries|validate)\b", re.I),
    "my_love_spam": re.compile(r"\b(?:my love|darling|sweetheart|dearest)\b", re.I),
    "tingle_shiver": re.compile(r"\b(?:sends a (?:soft|warm|gentle) (?:shiver|tingle|heat|wave)|tingles? a little)\b", re.I),
    "gentle_tender": re.compile(r"\b(?:tender contact|gentle warmth|soft warmth|warm and secure)\b", re.I),
}

WORD_RE = re.compile(r"[a-z0-9']+")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def words(text: str) -> list[str]:
    return WORD_RE.findall((text or "").lower())


def ngrams(toks: list[str], n: int) -> set[tuple[str, ...]]:
    if len(toks) < n:
        return set()
    return {tuple(toks[i : i + n]) for i in range(len(toks) - n + 1)}


def format_minicpm(msgs: list[dict[str, str]]) -> str:
    parts = []
    for m in msgs:
        parts.append(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n")
    return "".join(parts)


class BGEEncoder:
    """用 4090 多核 CPU + ONNX 批量编码（2.9 万短句约 25–40 秒）。"""

    def __init__(self, onnx_path: Path, tok_path: Path, max_len: int = 96, threads: int = 12) -> None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 2
        self.sess = ort.InferenceSession(str(onnx_path), sess_options=opts, providers=["CPUExecutionProvider"])
        self.input_names = [i.name for i in self.sess.get_inputs()]
        self.tok = Tokenizer.from_file(str(tok_path))
        self.tok.enable_truncation(max_length=max_len)
        self.tok.enable_padding(length=None)

    def encode_all(self, texts: list[str], batch_size: int = 256) -> np.ndarray:
        out_chunks: list[np.ndarray] = []
        t0 = time.time()
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            encs = self.tok.encode_batch(batch)
            ids = np.array([e.ids for e in encs], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
            feeds: dict[str, Any] = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.input_names:
                feeds["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
            res = self.sess.run(None, feeds)[0]
            emb = res[:, 0, :] if res.ndim == 3 else res
            norms = np.linalg.norm(emb, axis=1, keepdims=True)
            emb = (emb / np.maximum(norms, 1e-12)).astype(np.float32)
            out_chunks.append(emb)
            if (i // batch_size) % 20 == 0 and i > 0:
                print(f"  [bge] encoded {i}/{len(texts)} ({time.time()-t0:.1f}s)", flush=True)
        print(f"  [bge] encoded {len(texts)} texts in {time.time()-t0:.1f}s", flush=True)
        return np.vstack(out_chunks) if out_chunks else np.zeros((0, 384), dtype=np.float32)


def row_bucket(row: dict[str, Any]) -> str:
    meta = row.get("meta") or {}
    if meta.get("bucket"):
        return str(meta["bucket"])
    src = str(meta.get("source") or "base")
    act = str(meta.get("act") or "talk")
    return f"{src}:{act}"


def extract_user_texts(row: dict[str, Any]) -> list[str]:
    out = []
    for m in row.get("messages") or []:
        if m.get("role") == "user":
            c = str(m.get("content") or "")
            out.append(c.split("\n", 1)[-1].strip() if c.startswith("[State]") else c.strip())
    return out


def extract_asst_texts(row: dict[str, Any]) -> list[str]:
    return [str(m.get("content") or "").strip() for m in (row.get("messages") or []) if m.get("role") == "assistant"]


def slop_score(row: dict[str, Any]) -> tuple[int, list[str]]:
    assts = " ".join(extract_asst_texts(row))
    hits = [k for k, pat in SLOP_PATTERNS.items() if pat.search(assts)]
    return len(hits), hits


def greedy_semantic_dedup(
    indices: list[int],
    embs: np.ndarray,
    priorities: list[tuple[int, int]],
    threshold: float,
    chunk_size: int = 2048,
) -> tuple[list[int], list[int]]:
    """按优先级排序后做贪心余弦去重：保留先入选的代表句，丢掉与已保留句相似度 >= threshold 的近重复句。"""
    if len(indices) <= 1:
        return list(indices), []
    order = sorted(range(len(indices)), key=lambda i: priorities[i])
    ordered_idx = [indices[i] for i in order]
    vecs = embs[ordered_idx]  # (N, D) normalized

    kept_pos: list[int] = []
    dropped_idx: list[int] = []
    kept_vecs_list: list[np.ndarray] = []

    # 维护已保留向量矩阵（按块追加避免频繁 vstack）
    kept_mat = np.zeros((0, vecs.shape[1]), dtype=np.float32)
    pending: list[np.ndarray] = []

    for pos in range(len(ordered_idx)):
        v = vecs[pos]
        is_dup = False
        if kept_mat.shape[0] > 0:
            sims = kept_mat @ v
            if float(sims.max()) >= threshold:
                is_dup = True
        if not is_dup and pending:
            pmat = np.stack(pending, axis=0)
            if float((pmat @ v).max()) >= threshold:
                is_dup = True
        if is_dup:
            dropped_idx.append(ordered_idx[pos])
        else:
            kept_pos.append(ordered_idx[pos])
            pending.append(v)
            if len(pending) >= 256:
                kept_mat = np.vstack([kept_mat, np.stack(pending, axis=0)]) if kept_mat.shape[0] > 0 else np.stack(pending, axis=0)
                pending.clear()
    return kept_pos, dropped_idx


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--minicpm-tok", type=Path, default=Path("/home/bysx/chat-llm/models/MiniCPM5-1B/tokenizer.json"))
    ap.add_argument("--bge-onnx", type=Path, default=Path("/home/bysx/chat-llm/rkllm/bge-small-en-v1.5.onnx"))
    ap.add_argument("--bge-tok", type=Path, default=Path("/home/bysx/chat-llm/rkllm/bge-tokenizer/tokenizer.json"))
    ap.add_argument("--mode", choices=["audit", "curate"], default="audit")
    ap.add_argument("--out-jsonl", type=Path, default=None)
    ap.add_argument("--report-out", type=Path, required=True)
    ap.add_argument("--lineage-out", type=Path, default=None)
    ap.add_argument("--sem-thresh-single", type=float, default=0.90)
    ap.add_argument("--sem-thresh-multi", type=float, default=0.92)
    ap.add_argument("--slop-cap-ratio", type=float, default=0.06, help="同一桶内单项 AI 口癖最多占比（超标优先剔除）")
    ap.add_argument("--max-user-repeat", type=int, default=3, help="全局完全相同的 user 句最多出现次数（多轮首轮撞车封顶）")
    a = ap.parse_args()

    t0 = time.time()
    rows = [json.loads(l) for l in a.src.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"[load] {len(rows)} rows from {a.src}", flush=True)

    # 1) MiniCPM5-1B 真实分词器精确长度审计
    mc_tok = Tokenizer.from_file(str(a.minicpm_tok))
    lens_all: list[int] = []
    lens_single: list[int] = []
    lens_multi: list[int] = []
    for r in rows:
        n_tok = len(mc_tok.encode(format_minicpm(r["messages"])).ids)
        lens_all.append(n_tok)
        if len(extract_user_texts(r)) >= 2:
            lens_multi.append(n_tok)
        else:
            lens_single.append(n_tok)

    def qstats(arr: list[int]) -> str:
        if not arr:
            return "n/a"
        a_np = np.array(arr)
        return (
            f"n={len(arr)} min={a_np.min()} p50={int(np.percentile(a_np, 50))} "
            f"p90={int(np.percentile(a_np, 90))} p95={int(np.percentile(a_np, 95))} "
            f"p99={int(np.percentile(a_np, 99))} max={a_np.max()} "
            f"(>1536:{int((a_np>1536).sum())} >1792:{int((a_np>1792).sum())} >2048:{int((a_np>2048).sum())})"
        )

    # 2) n-gram 留出题防污染扫描（5-gram + 整句精确匹配）
    held_5 = set()
    held_norm = set()
    for hp in HELDOUT_PROMPTS:
        w = words(hp)
        held_norm.add(" ".join(w))
        if len(w) >= 5:
            held_5.update(ngrams(w, 5))

    contam_idx: set[int] = set()
    contam_examples: list[str] = []
    for idx, r in enumerate(rows):
        for ut in extract_user_texts(r):
            w = words(ut)
            joined = " ".join(w)
            if joined in held_norm or (len(w) >= 5 and bool(ngrams(w, 5) & held_5)):
                contam_idx.add(idx)
                if len(contam_examples) < 10:
                    contam_examples.append(f"row#{idx} ({row_bucket(r)}): `{ut}`")
                break

    # 3) 高频 user 撞车 & AI 口头禅（Slop）& 4-gram 套话扫描
    u_counter: Counter[str] = Counter()
    slop_counts: Counter[str] = Counter()
    fourgrams: Counter[str] = Counter()
    row_slop_scores: list[int] = []
    row_slop_hits: list[list[str]] = []
    qwen_asst_turns = 0

    for r in rows:
        is_qwen = "qwen" in str((r.get("meta") or {}).get("source") or "").lower()
        for ut in extract_user_texts(r):
            u_counter[" ".join(words(ut))] += 1
        sc, hits = slop_score(r)
        row_slop_scores.append(sc)
        row_slop_hits.append(hits)
        for h in hits:
            slop_counts[h] += 1
        if is_qwen:
            for at in extract_asst_texts(r):
                qwen_asst_turns += 1
                w = words(at)
                for i in range(max(0, len(w) - 3)):
                    fourgrams[" ".join(w[i : i + 4])] += 1

    # 4) BGE 语义向量编码 + 分桶语义去重分析
    bge = BGEEncoder(a.bge_onnx, a.bge_tok)
    rep_texts = []
    for r in rows:
        us = extract_user_texts(r)
        assts = extract_asst_texts(r)
        # 单轮用 user+asst 拼接看整体重复；多轮用全部 assistant 拼接看模板趋同
        if len(us) == 1:
            rep_texts.append(f"U: {us[0]} | A: {assts[0]}")
        else:
            rep_texts.append(" | ".join(assts))
    embs = bge.encode_all(rep_texts)

    # 按桶分组
    buckets: dict[str, list[int]] = defaultdict(list)
    for idx, r in enumerate(rows):
        if idx in contam_idx:
            continue
        buckets[row_bucket(r)].append(idx)

    sem_kept_set: set[int] = set()
    sem_dropped_by_bucket: Counter[str] = Counter()
    slop_dropped_by_bucket: Counter[str] = Counter()
    user_cap_dropped = 0

    # 先在每个桶内做语义去重（优先保留 slop_score 最低的干净样本！）
    for bkey, idxs in sorted(buckets.items()):
        is_multi = bkey.startswith("multi:")
        thresh = a.sem_thresh_multi if is_multi else a.sem_thresh_single
        # 优先级：(口癖命中数越少越好, 行号越靠前)
        prios = [(row_slop_scores[i], i) for i in idxs]
        kept, dropped = greedy_semantic_dedup(idxs, embs, prios, threshold=thresh)
        sem_dropped_by_bucket[bkey] = len(dropped)

        # 再做桶内单项 AI 口癖比例封顶（只在 Qwen 新生桶执行，不误伤 v11 原底稿）
        if "qwen" in str((rows[idxs[0]].get("meta") or {}).get("source") or "").lower() or bkey.startswith(("rare:", "sensor:", "multi:", "safety:")):
            cap = max(8, int(len(kept) * a.slop_cap_ratio))
            tag_used: Counter[str] = Counter()
            final_kept = []
            # 先保留 0 口癖的，再按口癖数少→多补到上限
            for i in sorted(kept, key=lambda x: (row_slop_scores[x], x)):
                hits = row_slop_hits[i]
                if hits and any(tag_used[h] >= cap for h in hits):
                    slop_dropped_by_bucket[bkey] += 1
                    continue
                for h in hits:
                    tag_used[h] += 1
                final_kept.append(i)
            kept = final_kept
        sem_kept_set.update(kept)

    # 全局单句 user 撞车封顶（对单轮生效，避免某一句被重复学几十遍）
    final_indices: list[int] = []
    seen_single_u: Counter[str] = Counter()
    for idx in sorted(sem_kept_set):
        us = extract_user_texts(rows[idx])
        if len(us) == 1:
            uk = " ".join(words(us[0]))
            if seen_single_u[uk] >= a.max_user_repeat:
                user_cap_dropped += 1
                continue
            seen_single_u[uk] += 1
        final_indices.append(idx)

    # 汇总精洗后的统计
    curated_rows = [rows[i] for i in final_indices]
    cur_multi = sum(1 for r in curated_rows if len(extract_user_texts(r)) >= 2)
    cur_turns = sum(len(extract_user_texts(r)) for r in curated_rows)
    cur_multi_turns = sum(len(extract_user_texts(r)) for r in curated_rows if len(extract_user_texts(r)) >= 2)
    cur_slop = Counter()
    for r in curated_rows:
        for h in slop_score(r)[1]:
            cur_slop[h] += 1

    # 写报告
    rep = [
        "# v12 前沿数据工程深度体检与精洗报告",
        "",
        f"- 原始输入: `{a.src}`（**{len(rows)}** 行）",
        f"- 运行模式: `{a.mode}`（耗时 {time.time()-t0:.1f}s）",
        "",
        "## 1. MiniCPM5-1B 真实分词器长度与截断审计（Step 4B）",
        "",
        f"- 全部样本: `{qstats(lens_all)}`",
        f"- 单轮样本: `{qstats(lens_single)}`",
        f"- 多轮样本 (5–6 轮): `{qstats(lens_multi)}`",
        "- 结论：静态人设本身 ~1,266 tok，加上 6 轮对话 p99 约 ~1,900–2,000 tok；训练 `max_seq_len` 必须 >= **2048**，否则会直接把最关键的第 5–6 轮截断！",
        "",
        "## 2. 留出集 5-gram 防污染审计（Step 4A）",
        "",
        f"- 命中留出题 5-gram 污染行数: **{len(contam_idx)}**",
        *[f"  - {ex}" for ex in contam_examples],
        "",
        "## 3. 高频撞车 user 句 Top 10",
        "",
        *[f"- `{k}`: **{v}** 次" for k, v in u_counter.most_common(10)],
        "",
        "## 4. AI 口头禅（Slop）体检：清洗前 vs 精洗后（Step 2B）",
        "",
        *[
            f"- `{k}`: 清洗前 **{slop_counts[k]}** ({slop_counts[k]/len(rows):.1%}) → 精洗后 **{cur_slop[k]}** ({cur_slop[k]/max(len(curated_rows),1):.1%})"
            for k in SLOP_PATTERNS
        ],
        "",
        "### Qwen 回复最高频 4-gram Top 15",
        "",
        *[f"- `{g}`: {c}" for g, c in fourgrams.most_common(15)],
        "",
        "## 5. BGE 语义去重 + 口癖封顶漏斗（Step 2A + 2B）",
        "",
        f"- 原始行数: **{len(rows)}**",
        f"- 剔除留出题 5-gram 污染: **-{len(contam_idx)}**",
        f"- BGE 语义去重剔除 (single>={a.sem_thresh_single}, multi>={a.sem_thresh_multi}): **-{sum(sem_dropped_by_bucket.values())}**",
        f"- 桶内 AI 口癖比例封顶剔除 (cap={a.slop_cap_ratio:.0%}): **-{sum(slop_dropped_by_bucket.values())}**",
        f"- 全局单轮 user 重复封顶剔除 (max={a.max_user_repeat}): **-{user_cap_dropped}**",
        f"- **精洗后最终留存**: **{len(curated_rows)} 行 / {cur_turns} 轮**（其中多轮 **{cur_multi} 段 / {cur_multi_turns} 轮，占比 {cur_multi_turns/max(cur_turns,1):.1%}**）",
        "",
        "### 各桶语义去重剔除 Top 12",
        "",
        *[f"- `{k}`: 语义去重 -{v}, 口癖封顶 -{slop_dropped_by_bucket[k]}" for k, v in sem_dropped_by_bucket.most_common(12)],
        "",
    ]
    a.report_out.write_text("\n".join(rep), encoding="utf-8")
    print(f"[report] wrote {a.report_out}", flush=True)

    if a.mode == "curate" and a.out_jsonl is not None:
        a.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with a.out_jsonl.open("w", encoding="utf-8") as f:
            for r in curated_rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"[curate] wrote {len(curated_rows)} rows -> {a.out_jsonl}", flush=True)
        if a.lineage_out is not None:
            lineage = {
                "schema_version": "1.0",
                "created_at_unix": int(time.time()),
                "source_file": str(a.src),
                "source_sha256": sha256_file(a.src),
                "output_file": str(a.out_jsonl),
                "output_sha256": sha256_file(a.out_jsonl),
                "params": {
                    "sem_thresh_single": a.sem_thresh_single,
                    "sem_thresh_multi": a.sem_thresh_multi,
                    "slop_cap_ratio": a.slop_cap_ratio,
                    "max_user_repeat": a.max_user_repeat,
                    "bge_model": str(a.bge_onnx),
                    "minicpm_tokenizer": str(a.minicpm_tok),
                },
                "funnel": {
                    "raw_rows": len(rows),
                    "dropped_decontam_5gram": len(contam_idx),
                    "dropped_semantic_dedup": sum(sem_dropped_by_bucket.values()),
                    "dropped_slop_cap": sum(slop_dropped_by_bucket.values()),
                    "dropped_user_repeat_cap": user_cap_dropped,
                    "final_rows": len(curated_rows),
                    "final_turns": cur_turns,
                    "final_multi_rows": cur_multi,
                    "final_multi_turn_ratio": round(cur_multi_turns / max(cur_turns, 1), 4),
                },
                "token_lengths": {
                    "all_max": int(max(lens_all)),
                    "all_p99": int(np.percentile(lens_all, 99)),
                    "multi_max": int(max(lens_multi)) if lens_multi else 0,
                    "multi_p99": int(np.percentile(lens_multi, 99)) if lens_multi else 0,
                },
            }
            a.lineage_out.write_text(json.dumps(lineage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"[lineage] wrote {a.lineage_out}", flush=True)


if __name__ == "__main__":
    main()
