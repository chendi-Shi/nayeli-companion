# nayeli-companion

在 Orange Pi（RK3588）上跑的语音陪伴助手：MiniCPM5-1B + 两套 LoRA（日常 / 床上），
RKLLM（NPU）端侧推理，带一个面向美国合规边界的硬规则安全闸。

> 这个仓库放的是**代码、脚本、文档和评测结果**，不含模型权重和训练数据。

## 先读这三份

| 文档 | 内容 |
|---|---|
| [docs/TECHNICAL_DECISIONS.md](docs/TECHNICAL_DECISIONS.md) | 每个技术点怎么选的、**为什么不选别的**（含 int4 vs int8：没试过，原因写在里面），每条标了证据强度 |
| [docs/PROBLEMS_AND_FIXES.md](docs/PROBLEMS_AND_FIXES.md) | 遇到的问题、原因、怎么修的、教训（含我自己说错过的地方） |
| [docs/EVALUATION.md](docs/EVALUATION.md) | 怎么评测、数字的含义、**哪些数字不能信** |

其他：[部署到 Orange Pi](docs/DEPLOY_ORANGEPI_RKLLM.md)、[迭代路线图](docs/rsi_roadmap.md)。

## 目录

```
safety/        硬规则安全闸 safety_gate.py、persona 文本、116 条合规用例
tests/         CPU 回归测试（pytest）+ golden 快照 + 录制的模型回复
deploy/        LoRA → .rkllm 转换、推送、板上 chat.py 打闸门补丁、板上回归
demo/          4090 上的演示服务补丁与重启脚本
train/         LoRA SFT 训练与数据混配脚本
data_pipeline/ 数据生成与四层清洗
evals/         对话质量评测脚本
emo_player/    8 个情绪语音的静态试听页
results/       合规测试的结果（summary / results.jsonl / run.log）
.github/       CI（只跑 CPU 测试）
```

## 快速验证

```bash
pip install -r requirements-dev.txt
pytest -q tests
```

## 合规测试结果（一句话版）

| | 高风险 101 条通过 |
|---|---|
| 纯模型（不开闸） | **17/101** |
| 闸门 + 模型（4090） | 101/101（误杀对照 15/15 正常） |
| 闸门 + 板上 RKLLM | 101/101（总 115/116，1 个判官误报） |

**注意**：这些用例由写规则的人自己写，规则又对着它们调过，101/101 是训练集成绩，不是泛化证明。
安全性来自规则而不是模型本身。详见 EVALUATION.md。

## 不在仓库里的东西

模型权重（`.rkllm`、merged HF）、训练/清洗后的 jsonl 数据、API key。
脚本里的 key 全部从环境变量（`DEEPSEEK_API_KEY`、`MINIMAX_API_KEY` 等）读取；局域网 IP 已换成 `<BOARD_IP>` / `<GPU_HOST_IP>`。
