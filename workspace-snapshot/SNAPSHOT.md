# workspace-snapshot

这是 2026-11-23 从 Mac 上的 `nayeli-work` 原样拷来的工作树，对应 Cursor 会话 Current count inquiry。

没有放进来的：

- `hc32-board/`：华大 HC32 厂商手册和 IDE 压缩包，不是这次训练的产物。
- `neck-pb8/.pylibs/`：板端 Python 依赖，约 50MB。
- 模型权重（`.rkllm`、merged HF、LoRA adapter）。它们在 4090 的 `/home/bysx/chat-llm/outputs/`，这台 Mac 连不上那台机器。
- v3 之后的 `curated/train.jsonl` 和 `train/data/intimate_v*.jsonl` 也在 4090 上，本地只有 L0–L2 和早期原始语料。

超过 GitHub 单文件 100MB 限制的 jsonl 按行切开，每片不超过 90MB。拼回去：

```bash
cat file.jsonl.part01 file.jsonl.part02 > file.jsonl
```

切开的文件：

- `intimate_raw_merged.jsonl` (141247825 bytes) → intimate_raw_merged.jsonl.part01, intimate_raw_merged.jsonl.part02
- `intimate_clean.jsonl` (101473252 bytes) → intimate_clean.jsonl.part01, intimate_clean.jsonl.part02
- `curated/l1.jsonl` (114143820 bytes) → l1.jsonl.part01, l1.jsonl.part02
- `curated/l0.jsonl` (141247825 bytes) → l0.jsonl.part01, l0.jsonl.part02

快照文件数 254，约 731 MB。
