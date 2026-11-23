# 从 4090 拉下来的训练产物

机器是 `bysx-Z790-D`（RTX 4090 24GB）。这里是 daily-v2 和 intimate-v2 到 v9 的 LoRA，以及对应的训练 jsonl 和 smoke。每一版为什么失败写在 [docs/LORA_VERSIONS.md](../docs/LORA_VERSIONS.md)。

`adapters/<name>/adapter/` 里是权重。`final` 是指向 `adapter` 的相对链接，和服务器上一样。v4 有两份：`en-sft-intimate-v4-agentloom` 和 `en-sft-intimate-v4-hf`。

没有放进来的：

- 各版 merge 进底座之后的 HF 目录，大约 2.1GB，超过 GitHub 单文件限制。
- `en-sft-intimate-v4-hf/hf_run`，大约 258MB，是优化器状态，不是可加载的 adapter。
- `.rkllm`。板上用的是 intimate-v5 和 daily-v1d 转出来的 w8a8，文件不在这次拉取里。

加载某一版（服务器上底座仍是 `/home/bysx/chat-llm/outputs/en-sft-v1b-merged`）：

```bash
# adapter 目录
from-4090/adapters/en-sft-intimate-v9/adapter
```
