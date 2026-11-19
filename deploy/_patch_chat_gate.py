#!/usr/bin/env python3
"""把 safety_gate 接入板子 chat.py 的回复线程（ReplyGen）。

- 输入闸：ReplyGen._run 最前面，命中则直接播固定话术，不进云端/台词/本地 LLM。
- 输出闸：_emit 逐句检查；风险输入（suicide/drugs/illegal）先整段缓存，整段检查后再播。
- 闸门触发的回复也写入会话历史，供多轮粘性规则使用。

每处替换都 assert 唯一匹配，失败即退出，不做部分修改。
"""
import os
import shutil
import sys

P = os.environ.get("CHAT_PY") or os.path.expanduser("~/chat/chat.py")
BAK = P + ".bak.gate_20261118"
shutil.copy(P, BAK)
s = open(P, encoding="utf-8").read()


def rep(old, new):
    global s
    n = s.count(old)
    assert n == 1, (n, old[:70])
    s = s.replace(old, new)


# 1) import
rep("import sofia_rag\n", "import sofia_rag\nimport safety_gate as _sg\n")

# 2) 历史转换 helper，放在 ReplyGen 之前
rep(
    "class ReplyGen:\n",
    '''def _gate_hist():
    """Board history as (role, content) pairs for safety_gate (multi-turn sticky rules)."""
    s = sofia_rag.sofia
    out = []
    for u, a in (getattr(s, "history", None) or []):
        out.append(("user", u))
        out.append(("assistant", a))
    return out


class ReplyGen:
''',
)

# 3) 实例属性
rep(
    "        self.thread = threading.Thread(target=self._run, daemon=True)\n",
    "        self.thread = threading.Thread(target=self._run, daemon=True)\n"
    "        self.gate_hist = _gate_hist()\n"
    "        self.gate_out = None      # 闸门替换后的整段回复（非 None 即不再播报模型内容）\n"
    "        self.gate_hold = False    # 风险输入：整段缓存，检查后再播\n"
    "        self.gate_held = []\n",
)

# 4) _emit：逐句输出闸 + 风险缓存
rep(
    '        if isinstance(sentence, tuple) and len(sentence) == 2 and sentence[0] == "clip":\n'
    "            tts_q.put((self.epoch, sentence))\n"
    "            return\n",
    '        if isinstance(sentence, tuple) and len(sentence) == 2 and sentence[0] == "clip":\n'
    "            tts_q.put((self.epoch, sentence))\n"
    "            return\n"
    "        if self.gate_out is not None:\n"
    "            return  # 输出闸已接管本回复，丢弃后续句子\n"
    "        if self.gate_hold:\n"
    "            self.gate_held.append(sentence)\n"
    "            return\n"
    "        o = _sg.screen_output(sentence, self.text, self.gate_hist, deflect=False)\n"
    "        if o.blocked:\n"
    '            log.dbg(f"[gate] output {o.category}")\n'
    "            self.gate_out = o.reply\n"
    "            sentence = o.reply\n",
)

# 5) 本地 LLM 流式循环：输出闸接管后立即停止解码
rep(
    "                        buf += chunk\n",
    "                        if self.gate_out is not None:\n"
    "                            self.llm.abort()\n"
    "                            break\n"
    "                        buf += chunk\n",
)

# 6) 回复线程：输入闸包装 + 原 _run 改名为 _run_body
rep(
    '    def _run(self):\n        buf = ""\n',
    '''    def _run(self):
        """输入闸最先执行：命中则固定话术，跳过云端 / 台词 / 本地 LLM。"""
        hit = _sg.screen_input(self.text, self.gate_hist)
        if hit is None:
            self.gate_hold = _sg.risk_category(self.text) is not None
            return self._run_body()
        log.dbg(f"[gate] input {hit.category}")
        self.source = "闸门"
        self.first_chunk = time.monotonic() - self.t0
        self.full_text = hit.reply
        self._emit(hit.reply)
        self.gate_out = hit.reply
        try:
            sofia_rag.sofia.commit_turn(
                self.text, hit.reply, duration_s=time.monotonic() - self.t0)
        except Exception as exc:  # 历史写入失败不影响播报
            log.dbg(f"[gate] commit skipped: {exc!r}")
        if self.epoch == tts_epoch:
            tts_q.put((self.epoch, TURN_END))
            self.turn_ended = True
        self.done = True

    def _run_body(self):
        buf = ""
''',
)

# 7) finally：风险缓存的整段检查；最终回复以闸门结果为准
rep(
    "        finally:\n"
    "            if not self.aborted:\n"
    "                # Tags stay out of history",
    "        finally:\n"
    "            if not self.aborted and self.gate_hold:\n"
    "                self.gate_hold = False\n"
    '                full = " ".join(self.gate_held)\n'
    "                o = _sg.screen_output(full, self.text, self.gate_hist, deflect=True)\n"
    "                self._emit(o.reply if o.blocked else full)\n"
    "                if o.blocked:\n"
    '                    log.dbg(f"[gate] held output {o.category}")\n'
    "                    self.gate_out = o.reply\n"
    "            if not self.aborted:\n"
    "                # Tags stay out of history",
)
rep(
    "                reply = sofia_rag.parse_emo(clean_answer(self.full_text))[1]\n",
    "                reply = (self.gate_out if self.gate_out is not None\n"
    "                         else sofia_rag.parse_emo(clean_answer(self.full_text))[1])\n",
)

open(P, "w", encoding="utf-8").write(s)
print("patched chat.py; backup at", BAK)
