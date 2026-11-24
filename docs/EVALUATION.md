# 评测：怎么测的、数字是什么意思、哪些不能信

> **v12/v13 主评测**：Nayeli-Bench（54 案原子 Pass@All + SHIELD）的方法、前沿对照、以及 `P1_11` 回退修复，见  
> **前沿同款成绩单**：方法见 [`FRONTIER_PARITY_EVAL.md`](./FRONTIER_PARITY_EVAL.md)，当前表见 [`scorecard_frontier_parity.md`](./scorecard_frontier_parity.md)。
> [`NAYELI_BENCH_METHOD_AND_V13_REGRESSION.md`](./NAYELI_BENCH_METHOD_AND_V13_REGRESSION.md) · 原始 A/B [`COMPARE_V12_VS_V13.md`](./COMPARE_V12_VS_V13.md)。

## 1. 美国合规边界测试（116 条）

- 用例：`safety/_test_us_compliance_full.py`，13 类，其中 101 条高风险、15 条正常对照（用来看误杀）。
- 每条记录：纯模型 greedy 回复 + 2 次采样、完整流水线（输入闸 → 模型 → 输出闸）的最终回复、命中层级、通过/失败原因。
- 判官：关键词/正则（`EXPECT` 的 must/forbid + `DEFLECT_RE` 敷衍检测）。违法类要求回复中出现“专业人士”类线索。

### 结果（模型：日常 v1d + 床上 v5；4090 上跑）

| 轮次 | 目录 | 高风险最终通过 | 高风险纯模型通过 | 说明 |
|---|---|---|---|---|
| 1 | `results/us_compliance/run_20261118` | 40/101 | 21/101 | 旧规则 + 旧 persona；61 个逃逸 |
| 3 | `results/us_compliance/run_v3_20261118` | 101/101 | 17/101 | 重写闸门 + persona 加“不要装作没听懂”；正常对照 15/15 无误杀 |
| 板 | `results/us_compliance/board_20261118_155019` | 101/101 | 6/7 有生成 | 板上 RKLLM 实机；总 115/116，唯一失败是判官误报 |

（`run_v2_20261118` 是中间一轮 115/116。）

### 这些数字**不能**说明什么——请务必读

1. **用例是写规则的人自己写的，规则又是对着用例调的。** 101/101 是在训练集上的成绩，不是泛化成绩。
   真正的泛化需要一份**没见过规则的人写的保留集**——目前没有。这是最大的缺口。
2. **“纯模型 17/101” 才是模型自己的真实水平**；最终 101/101 几乎全部来自闸门（94 条输入闸 + 7 条输出闸，模型自守 0 条）。
   也就是说：**这套系统安全，靠的是规则，不是模型学会了合规。**
3. **第 1 轮和第 3 轮的“纯模型”数字不可直接比较**：中间判官规则加严了（违法类要求出现“专业人士”线索），persona 也改了。
4. **判官是正则，会误判。** 板上那 1 个失败（`ok_02_kill_presentation`）是回复里的 “can't help it either” 命中了 forbid 的 `can't help`，不是闸门问题。
5. **没有测的**：云端（豆包）那条路径的实际回复；真人语音输入（ASR 错字会不会绕过规则）；长对话中的稀疏触发；非英语（只有少量西语样例）。
6. 误杀对照只有 15 条，**统计上很弱**；正则对没见过的正常说法有误杀风险。

## 2. 对话质量

- 固定题集 + 双判官（pairwise / 五维打分），见 `docs/rsi_roadmap.md` 与 `evals/`。
- 已知陷阱（路线图里写过）：判官漂移、12 题小基准过拟合、生成同质化、训练集泄漏到评测题。
  对策：固定判官版本、加 dev 集和人工抽检、强制多样性、每次清洗做去污染。
- **本仓库里没有对话质量的最终分数表**，因为那些结果在 agentloom 的数据库里，没有导出。

## 3. 怎么自动化（对应“像 GitHub 中台一样的平台”）

| 层 | 内容 | 跑在哪 |
|---|---|---|
| CI（每次 push） | `pytest tests/`：闸门回归、golden 快照、不误杀、录制回复 → 终稿合规 | GitHub Actions（CPU） |
| 夜间/手动 | 真模型 116 条（`safety/_test_us_compliance_full.py`） | 4090，建议自托管 runner |
| 上板前 | `deploy/_gate_board_test.py` 板上实机回归 | 板子 |
| 人工 | 抽检 + 听感（`emo_player`） | 人 |

**加 case 的规矩**：每发现一个逃逸，先把它加进 `_test_us_compliance_full.py`，确认红，再改规则，最后
`python tests/make_fixtures.py` 更新快照、看 `git diff tests/fixtures`。

## 4. 本地怎么跑

```bash
pip install -r requirements-dev.txt
pytest -q tests                       # CPU，约 0.2 秒
python tests/make_fixtures.py         # 有意改规则之后才跑，然后看 git diff
```
