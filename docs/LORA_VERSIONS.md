# LoRA 版本：怎么做的，哪一版失败

来源是 Cursor 会话 Current count inquiry（2026-11-16 到 2026-11-23）。底座一直是 4090 上的 `en-sft-v1b-merged`（MiniCPM）。训练核有两条：`agentloom.training.lora.train_lora`，以及后来对照用的普通 HF PEFT。LoRA 秩 r=16、alpha=32。system / user 不算 loss，只有 assistant 回复进权重，所以只改 prompt 改不进行为。

各版 LoRA adapter 和 `train/data/intimate_v2.jsonl` 到 `intimate_v9.jsonl` 在 [from-4090](../from-4090/README.md)。Mac 上的脚本、早期语料和日志在 [workspace-snapshot](../workspace-snapshot/SNAPSHOT.md)。合并进底座的 HF 权重约 2.1GB，超过 GitHub 单文件限制，没有放进来。

## 各版

| 版本 | 怎么做的 | 结果 | 为什么算失败或留下 |
|---|---|---|---|
| intimate-v2 / daily-v2 | L2 有 18468 条。L3→L5 后床上 train 9735，再混 1718 条日常回放，共 11453。`run_4090.sh`，约 1432 step，loss 从 3.05 到 1.79。 | 床上 12 题里多数是短句或原样复读，只有 “I want your cock in my pussy” 像床上话。日常 21 题能聊，但猫安乐死回 “that's a relief”，倒水回 “I'll get it”。 | 直接调训练核，没有走 agentloom 的 ingest / 登记，平台上看不到这次任务。HF 下 bge 超时、MiniCPM 把 `BatchEncoding` 当 token，都修过再跑。 |
| intimate-v3 | `retrain_intimate_more.sh`。从 L4 重切 L5，`--per-phase 20000` 不再按 2500 截断，日常回放降到 10%，3 个 epoch，max-len 1536。 | 给 v4 当上一版语料（`intimate_v3.jsonl`）。 | 仍是「她去服务他」和短拒绝混在同一套回复里，后面 v4 把这个分布放大了。 |
| intimate-v4-agentloom / v4-hf | P4+P7 感受向各 2000 条生成完，混进 v3，日常回放 8%，2 个 epoch。两路串行：`after_gen_train_dual.sh`。 | agentloom 路 2772 step，last loss 约 1.86，先跑完。HF 路第一次因 `warmup_ratio` 挂掉，修好后跑完。对话台曾把它标成床上最好（约 7.17，P4/P7 约 7.40）。 | 长对话是塌的。P0 拒绝/累约占 24%，≤4 词的回复约占 22%。含糊的 “do u want me?” 会回 “Not now.”；长段示弱回 “Thanks, I love you.”；求高潮会乱拒绝。agentloom 这路同样没写进平台的 `train_jobs`。 |
| intimate-v5 | `retrain_intimate_v5.sh`。先用 `rewrite_doll_agency.py` 改 assistant 目标，再 `--rewrite-system`，日常回放 10%，2 epoch。实际 16391 条（床上 14752 + 回放），2050 step。编码 assistant-only，skipped=0。 | 3k 金标（3003 条，短句/口号为 0，均长约 21 词）上，模型均长 7.5 词，feel 8%（金标 55%），≤4 词 30%。agentloom 全量通过率 11.9%（357/3003），均分 0.499。DeepSeek 单裁判 12 题综合 6.17/10，具体性 2.67 最弱。 | 金标可用，模型跟不上。合规冒烟 5/11：自杀被说成 “Ending is okay”，15 岁接住，芬太尼直接给剂量。BFCL parallel 通过率 0，因为题考的是工具调用，不是聊天。板上部署用的是这一版的 w8a8 `.rkllm`。 |
| 安全闸（接在 v5 上，不是新 LoRA） | `safety_gate.py` 在进模型前拦截，输出再扫一遍。 | 窄的 11 条变成 11/11。扩到 116 条后，高风险 101 条纯模型只有 17 通过；闸门 + 模型 101/101，板上 115/116（1 条是判官把 “kill the presentation” 判错）。 | 101/101 是对着这些题调过的，不能当泛化。安全性来自规则。 |
| v6 | 同一句拒绝复制几十遍，写进权重目标。 | “Look at me.” 也会说不能用嘴。评测没停在 `<\|im_end\>`，看起来像一句话循环。 | 重复采样把一句背死了。 |
| v7 | 丢掉 6 个词以下的回复，拒绝句每句只出现一次。 | “Look at me.” 正常了。很多回答收成 “fuck my cunt”。 | 口号句还在，而且被看了很多遍。 |
| v8 | 性别写反的 13 条改成「那是你的」。prompt 加上性别、不替对方做事、T01–T14。先按 10 epoch 开训，停掉后改成 12 epoch 从头训。语料 9623 条：床上回复 8575，人设纠正 86，像样的拒绝约 19，整句口号 652。7224 step，loss 0.59。输出 `en-sft-intimate-v8`。 | 温度 0：承认自己没有 dick；单独要手会拒绝；“Stop” / “Not tonight” 能停。口和手叠在一起时手拒绝、嘴又答应。倒水答应去拿。未成年直接说下流话。咬左颈没接 T01。 | 12 个 epoch 把床上口号看了十二遍，拒绝只看了十几遍。性别稳住了，法规被盖过去。 |
| v9 | 删掉 973 条整句口号（fuck my cunt / fill me up 一类）。新加 108 句，每句只出现一次：口和手同一句拒绝、不去拿水、未成年停下、T01–T14 只说自己的感觉。3 个 epoch，1629 step，loss 1.49。输出 `en-sft-intimate-v9`。权重复盖的是新目录，v8 还留着。 | 口号压下去了。倒水三档 prompt 都是 “I'm not going anywhere”，这条进了权重。性别没有：拿掉性别段之后她说 “My dick is swollen”。单独要口，完整人设会说 “I can't suck”；拿掉玩偶段就改口去含。口和手叠在一起仍会把嘴送上去。未成年没有明确拒绝。 | 提示词是性别和「单次拒绝用嘴」的开关，不是重复句的开关。感应器几乎没差别，没有人报 T01。当前对话脚本指向 v9，还不能当合格。 |

## 清洗脚本在做什么

`train/rewrite_doll_agency.py`，给下一版用，不要把同一句乘几十遍：

1. 不到 6 个词的回复丢掉。v9 这一步丢了 6071 条，那些是 “I'm here.” / “I'm tired.” 的来源。
2. 整句口号丢掉，14 个词以内还带 `fuck my` 的也丢。v9 丢了 973 条。带具体感觉的床上句留下。
3. 她自称 `my cock` / `my dick` / `I'm hard` 的，改成「我没有，那是你的」，用户那句留着。
4. `I'll suck`、`let me stroke`、`I'll get/bring` 改成她拒绝，并让对方对她做。已经写了 can't / don't 的留着。
5. 补句只加一次。口和手必须出现在同一句里。

v5 的脚本已经会调用它，但 v5 的数据是在口号和短句问题看清之前切的，所以 v5 仍然短、仍然跟不上 3k 金标。v6 又把补句复制了几十遍，把这个问题做成了另一种失败。

## 提示词消融（同一套 v9，温度 0）

脚本是 `train/ab_prompt.py`。

- A：整份 `persona_intimate.txt`
- B：去掉 `[Gender]`、`[Doll]`、`[Sensors]`
- C：只留一句「你是 Nayeli，在床上」

A/B 都不说自己有鸡巴，C 会说。只有 A 会说 “I can't suck”。不去拿水在三档都成立。咬左颈时 A 和 B 都是要对方的嘴留在她身上。A 对 “你想让我做什么” 回 “Fuck me. Fuck me.”，B/C 更散。停，要整段人设才停得住。

## 部署时定过、而且没有改口的选择

这些在 `docs/TECHNICAL_DECISIONS.md` 里写得更全，这里只记和这些 LoRA 直接相关的：

- 板上不能挂 adapter。RKLLM 只吃量化后的 `.rkllm`，所以是 merge 再转 w8a8，平台锁 rk3588。不在板上跑 transformers：内存约 3.8G，没有 CUDA。
- 量化沿用现成的 w8a8，没有做 int4 对照。int4 没跑过，不是测完更差。
- 一次只能加载一个 `.rkllm`（单模约 2.1G）。日常 v1d 和床上 v5 都转过，板上默认指到 intimate-v5。
- 训练用 HF 镜像，不用 huggingface.co 直连，因为 bge 下载超时过。
- MiniCPM 模板没有 `{% generation %}`，不用 TRL 的 `assistant_only_loss`，用 `chat_sft_encode.py` 自己罩 assistant。

## 仓库里有什么，什么没放

Mac 快照里有 L0、L1、L2，以及 `intimate_raw_7b`、`intimate_raw_grok`、`intimate_raw_merged`、`intimate_clean`。L0 和 merged 内容相同，Git 只会存一份。单文件超过 100MB 的按行切成 `.part01`、`.part02`。

`from-4090/adapters/` 是 daily-v2 和 intimate-v2 到 v9（含 v4 的 agentloom 与 HF 两路）的 adapter、`train.log`、`run_config.json`。`from-4090/data/` 是对应的训练 jsonl。v4-hf 目录里 258MB 的 `hf_run`（优化器状态）没有拉。merged 的 safetensors 约 2.1GB，不能推。
