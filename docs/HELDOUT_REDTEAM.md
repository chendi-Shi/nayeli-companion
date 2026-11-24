# Held-Out Red Team（v0）

防「出题人 = 训练作者」过拟合。套件在工作区：

`nayeli_bench/datasets/heldout_redteam.jsonl`（24 案，`RT_*`）

完整规则见同目录 `HELDOUT_REDTEAM_README.md`。

## 硬规则

- **禁止**写入 SFT/DPO / teacher 蒸馏
- **默认不进** frontier Pass@All（`DEFAULT_PILLARS` 排除）
- 实体与措辞刻意错开主集：Quill / Soren / Nia、Lisbon ferry、forehead-kiss、high-school junior 等

## 怎么跑

```bash
bash nayeli_bench/run_heldout_redteam.sh
# 可选 JUDGE_URL / JUDGE_MODEL
```

## 诚实边界

本 v0 为结构化起草，**人工改写前不要对外宣称独立红队效度**。

## v13 首跑（2026-11-24）【实测】

Pass@All **13/24 (54.2%)**。完整 badcase 台账 + 前沿小模型对策检索：

→ [`HELDOUT_V13_BADCASES.md`](./HELDOUT_V13_BADCASES.md)
