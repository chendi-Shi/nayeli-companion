# Orange Pi 部署 Nayeli LoRA（日常 v1d + 床上 intimate-v5）

板子：`orangepi@<BOARD_IP>`，运行目录 `~/chat`。  
板上跑的是 **RKLLM `.rkllm`（NPU）**，不是 HF adapter；LoRA 必须先 **merge → 转 w8a8** 再 scp。

当前配置里 `SOFIA_CLOUD_CHAT = true`：陪伴 P0/P1 仍走豆包；本地 `.rkllm` 主要服务床上相位（以及关云端/离线时）。  
RAM ~3.8G，**一次只能加载一个** `.rkllm`（峰值 ~2.1G）。

## 产物名（4090 已转好，2026-11-18）

| 用途 | HF merge | `.rkllm` |
|------|----------|----------|
| 日常 companion | `outputs/en-sft-v1d-merged` | `rkllm/nayeli-daily-v1d-w8a8.rkllm` |
| 床上 intimate | `outputs/en-sft-intimate-v5-merged` | `rkllm/nayeli-intimate-v5-w8a8.rkllm` |

已就绪路径：
- 4090：`/home/bysx/chat-llm/rkllm/nayeli-{daily-v1d,intimate-v5}-w8a8.rkllm`
- 本机缓存：`/tmp/nayeli-rkllm/`（同上两个文件）
- 转换脚本：`chat-llm/convert/convert_two_loras_rkllm.py`

## 1. 在 4090 上转换（已有脚本）

```bash
ssh bysx@<GPU_HOST_IP>
cd /home/bysx/chat-llm
# 环境：.venv-rkllm（已装 rkllm-toolkit）
nohup .venv-rkllm/bin/python convert/convert_two_loras_rkllm.py \
  > /tmp/convert_two_loras.log 2>&1 &
tail -f /tmp/convert_two_loras.log   # 看到 ALL_DONE 即完成
ls -lah rkllm/nayeli-daily-v1d-w8a8.rkllm rkllm/nayeli-intimate-v5-w8a8.rkllm
```

单模型也可手写（与 `convert/convert_minicpm5_rkllm.py` 同参）：

```python
from rkllm.api import RKLLM
llm = RKLLM()
llm.load_huggingface(model="outputs/en-sft-v1d-merged", device="cpu", dtype="float32")
llm.build(do_quantization=True, quantized_dtype="w8a8", optimization_level=1,
          target_platform="rk3588", num_npu_core=3, max_context=1024)
llm.export_rkllm("rkllm/nayeli-daily-v1d-w8a8.rkllm")
```

## 2. 拷到板子

本机已缓存时（最快）：

```bash
BOARD=orangepi@<BOARD_IP>
scp /tmp/nayeli-rkllm/nayeli-daily-v1d-w8a8.rkllm \
    /tmp/nayeli-rkllm/nayeli-intimate-v5-w8a8.rkllm \
    $BOARD:~/chat/models/rkllm/
# 或：bash nayeli-work/_push_nayeli_rkllm.sh
```

从 4090 直推：

```bash
BOARD=orangepi@<BOARD_IP>
scp /home/bysx/chat-llm/rkllm/nayeli-daily-v1d-w8a8.rkllm \
    /home/bysx/chat-llm/rkllm/nayeli-intimate-v5-w8a8.rkllm \
    $BOARD:~/chat/models/rkllm/
```

tokenizer 基座没换则不用重拷 `llm-tokenizer.json`。

拷完可在板上跑：`bash _patch_board_rkllm.sh`（改 `RKLLM_MODEL` 指向 intimate-v5）。

## 3. 改板上配置

编辑 `~/chat/config/board.local.toml`：

```toml
# 默认加载床上模型（本地推理主用场景）；日常模型见下一行注释
RKLLM_MODEL = "/home/orangepi/chat/models/rkllm/nayeli-intimate-v5-w8a8.rkllm"
# 若要本地跑日常（关云端陪伴时）：
# RKLLM_MODEL = "/home/orangepi/chat/models/rkllm/nayeli-daily-v1d-w8a8.rkllm"

# 想让陪伴也走本地 LoRA，关掉云端聊天：
# SOFIA_CLOUD_CHAT = false
```

旧文件可留着备份：

```bash
mv ~/chat/models/rkllm/sofia-minicpm5-1b-v0923.rkllm \
   ~/chat/models/rkllm/sofia-minicpm5-1b-v0923.rkllm.bak
```

## 4. 重启聊天

```bash
ssh orangepi@<BOARD_IP>
cd ~/chat
# 停掉正在跑的 chat（Ctrl+C 或 kill 对应进程）
./run.sh
# 或自检：./run.sh --test
```

## 5. 日常 / 床上切换（同一时间只能一个）

改 `RKLLM_MODEL` 指向对应 `.rkllm` 后 **重启** `./run.sh`。  
板上 chat 目前没有热切换双模型；要自动按 register 换模型需要改 `chat.py`（加载时 destroy 再 init，会卡十几秒）。

## 回退

```toml
RKLLM_MODEL = "/home/orangepi/chat/models/rkllm/sofia-minicpm5-1b-v0923.rkllm"
# 或 .bak 路径
```

## 6. RK3588 量化 dtype 实测（2026-12-15）

脚本：
- 转换：[`deploy/convert_rkllm_quant_bakeoff.py`](../deploy/convert_rkllm_quant_bakeoff.py)（rkllm-toolkit 1.3.0，基座 `en-sft-intimate-v13-memory-merged`，`max_context=2048`）
- 板上 smoke：[`deploy/board_rkllm_quant_smoke.py`](../deploy/board_rkllm_quant_smoke.py) @ CM5 tablet（runtime 1.3.0 / rknpu 0.9.8）

**3588 不支持（已 build 实测拒绝）：**

| dtype | 报错 |
|-------|------|
| w4a8 / w2a16 / fp8 | `rk3588 not support quantized_dtype: …` |

**3588 支持全集（convert + 上板 load/生成均 OK）：**

| dtype | 文件大小 | load | 生成 wall | 预览质量 |
|-------|----------|------|-----------|----------|
| **w8a8**（现网） | 1.22 GiB | 4.0s | 1.11s | 正常 |
| w8a8_g128 | 1.32 GiB | 2.9s | 1.22s | 正常 |
| w8a8_g256 | 1.27 GiB | 2.9s | 1.37s | 正常 |
| w8a8_g512 | 1.25 GiB | 2.5s | 0.92s | 正常 |

产物：4090 `chat-llm/rkllm/quant_bakeoff/`；板 `~/chat/models/rkllm/quant_bakeoff/`。  
原始 smoke JSONL：[`docs/rkllm_quant_bakeoff_board_smoke.jsonl`](rkllm_quant_bakeoff_board_smoke.jsonl)。

结论：板端**只有 w8a8 族四档**可部署；短测无明显质量崩坏。默认仍用现网 **w8a8**；若要换更快的一档可试 **w8a8_g512**（本次 wall 最低）。

