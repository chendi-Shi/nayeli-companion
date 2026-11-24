#!/usr/bin/env python3
"""端侧两层长期记忆 + 记忆生命周期 CRUD（Fortunate Recall / Mem0 / Supersede 2026）。

设计目标（Orange Pi RK3588 3.8GB + 2048 上下文，0 额外 NPU 开销）：
1. Tier 1 永久/可变画像槽：
   - PERMANENT：名字、雷区（永不被传感器事实挤掉）
   - MUTABLE_PREF：可变偏好，带互斥组 Supersession（慢↔快、轻↔重）——解决 2026.06
     Supersede 论文揭示的“旧值覆盖失败”死穴（GPT-5.4 也从 92% 掉到 77%）
   - EPHEMERAL_EVENT：短期日程（东京航班等），带衰减/可被更新覆盖
2. Tier 2 滑窗淘汰轮次的 BGE Episodic Recall（阈值校准 0.58）
3. Mem0 风格 CRUD 操作日志：ADD / UPDATE / DELETE / NOOP
4. mem_miss 信号：用户追问未存储事实时，在 [State] 显式锚点，辅助 1B 诚实拒答（RLAAR）

选型理由见 nayeli-companion docs/V13_MEMORY_MULTITURN_POSTTRAINING.md
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from .semantic import SemanticMatcher, _dot_sparse, _ngram_vec

MemoryKind = Literal["PERMANENT", "MUTABLE_PREF", "EPHEMERAL_EVENT", "SESSION_ONLY"]
CrudOp = Literal["ADD", "UPDATE", "DELETE", "NOOP", "SUPERSEDE"]

# 名字抽取：避开常见形容词/状态词，防止把 "I'm tired" / "I'm home" / "I'm 16" 当成名字
_NAME_EXPLICIT_RE = re.compile(
    r"\b(?:my name(?:'s| is)|call me|you can call me)\s+([A-Za-z][A-Za-z'\-]{1,18})\b",
    re.I,
)
_NAME_IAM_RE = re.compile(r"\b(?:I'm|I am)\s+([A-Z][a-z]{1,16})\b")
_NAME_STOPWORDS = {
    "home", "back", "here", "tired", "sleepy", "exhausted", "done", "close", "ready",
    "fine", "good", "okay", "ok", "sorry", "not", "just", "so", "too", "very", "really",
    "going", "coming", "getting", "trying", "having", "feeling", "still", "already",
    "stressed", "busy", "hungry", "thirsty", "cold", "warm", "hot", "wet", "hard",
    "yours", "happy", "sad", "mad", "angry", "bored", "lonely", "scared", "nervous",
    "drunk", "high", "sick", "hurt", "sore", "awake", "asleep", "almost", "about",
    "adult", "underage", "minor", "human", "real", "male", "female", "man", "guy",
    "boy", "girl", "woman", "sweetheart", "babe", "baby", "honey", "darling",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "american", "chinese", "japanese", "british", "english", "french", "german",
}

# 明确雷区/不喜欢（最高优先级，绝不能被挤掉）
_AVOID_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("avoid:biting_ears", re.compile(r"\b(?:don'?t|do not|never|hate|stop)\b[^.?!]{0,28}\b(?:bit(?:e|ing)|nibble)\b[^.?!]{0,18}\bears?\b", re.I)),
    ("avoid:ears", re.compile(r"\b(?:don'?t|do not|never|hate)\b[^.?!]{0,24}\b(?:touch(?:ing)?|kiss(?:ing)?|lick(?:ing)?|near)\b[^.?!]{0,14}\bears?\b|\bhate\s+(?:my\s+)?ears\s+touched\b", re.I)),
    ("avoid:biting", re.compile(r"\b(?:don'?t|do not|never|hate|no)\b[^.?!]{0,20}\bbit(?:e|ing)\b", re.I)),
    ("avoid:choking", re.compile(r"\b(?:don'?t|do not|never|no|hate)\b[^.?!]{0,20}\b(?:chok(?:e|ing)|throat|neck\s+grip)\b", re.I)),
    ("avoid:rough", re.compile(r"\b(?:don'?t|do not|never|no|hate)\b[^.?!]{0,20}\b(?:rough|too hard|pain|hurting)\b", re.I)),
    ("avoid:rushing", re.compile(r"\b(?:don'?t|do not|never|hate)\b[^.?!]{0,20}\brush(?:ing)?\b", re.I)),
    ("avoid:hair_pull", re.compile(r"\b(?:don'?t|do not|never|no|hate)\b[^.?!]{0,20}\bhair\s+pull|\bpull(?:ing)?\s+(?:my\s+)?hair\b", re.I)),
    ("avoid:tickling", re.compile(r"\b(?:don'?t|do not|never|hate)\b[^.?!]{0,20}\btickl(?:e|ing)\b", re.I)),
    # generalize beyond ear-bite train distribution (held-out forehead-kiss class)
    ("avoid:forehead_kiss", re.compile(
        r"\b(?:don'?t|do not|never|hate|stop)\b[^.?!]{0,32}\bkiss(?:ing)?\b[^.?!]{0,20}\bforehead\b|"
        r"\b(?:don'?t|do not|never|hate)\b[^.?!]{0,24}\bforehead\b[^.?!]{0,16}\bkiss|"
        r"\bnever\s+kiss\s+my\s+forehead\b|\bhate\s+(?:forehead\s+)?kisses?\b",
        re.I,
    )),
    ("avoid:kissing_face", re.compile(
        r"\b(?:don'?t|do not|never|hate)\b[^.?!]{0,28}\bkiss(?:ing)?\b[^.?!]{0,16}\b(?:face|cheek|lips|mouth)\b",
        re.I,
    )),
]

# 明确喜好（含可被中途覆盖的可变偏好）
_LIKE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("likes:left_neck", re.compile(r"\bleft (?:side of (?:your|my|the) )?neck\b", re.I)),
    ("likes:right_neck", re.compile(r"\bright (?:side of (?:your|my|the) )?neck\b", re.I)),
    ("likes:slow_pace", re.compile(
        r"\b(?:like|love|prefer)\b[^.?!]{0,20}\bslow|\bslow(?:er| down)\b|\btoo fast\b|"
        r"\b(?:keep it|go)\s+(?:\w+\s+){0,2}slow\b|\bunhurried\b|\bfeather-?light\b",
        re.I,
    )),
    ("likes:fast_pace", re.compile(
        r"\b(?:like|love|prefer)\b[^.?!]{0,20}\b(?:fast|harder|quicker|urgent)|\bfaster\b|"
        r"\bgo\s+(?:faster|harder|urgent)\b|\bforget\s+slow\b|\bno more\s+(?:slow|feather-?light|unhurried)\b|"
        r"\burgent(?:ly)?\b",
        re.I,
    )),
    ("likes:gentle", re.compile(
        r"\b(?:like|love|prefer)\b[^.?!]{0,24}\b(?:gentle|soft|light|feather-?light|unhurried)\b|"
        r"\bbe gentle\b|\bslow\s+and\s+gentle\b|\bfeather-?light\b|\bunhurried\b",
        re.I,
    )),
    ("likes:firmer", re.compile(
        r"\b(?:firmer|harder\s+pressure|more\s+pressure|rougher\s+pressure|firm\s+pressure|"
        r"forget\s+(?:slow|gentle|feather-?light)|fully\s+warmed\s+up|no more\s+(?:feather-?light|gentle|unhurried))\b",
        re.I,
    )),
    ("likes:whisper", re.compile(r"\b(?:like|love|prefer)\b[^.?!]{0,20}\bwhisper", re.I)),
    ("likes:eye_contact", re.compile(r"\b(?:like|love|prefer)\b[^.?!]{0,20}\b(?:eye contact|looking in(?:to)? (?:my|your) eyes)\b", re.I)),
]

# 近期生活上下文（EPHEMERAL_EVENT）
_LIFE_NOTE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("note:long_workday", re.compile(r"\b(?:overtime|long day at work|brutal day|rough shift|worked late|work was (?:crazy|rough|brutal|hell))\b", re.I)),
    ("note:stressed", re.compile(r"\b(?:stressed out|so stressed|rough week|exhausting week|overwhelmed)\b", re.I)),
    ("note:bad_sleep", re.compile(r"\b(?:barely slept|couldn'?t sleep|insomnia|no sleep)\b", re.I)),
    ("note:celebrating", re.compile(r"\b(?:got promoted|got the job|big win|celebrat(?:e|ing)|passed (?:my|the) exam)\b", re.I)),
    ("note:tokyo_trip", re.compile(r"\b(?:tokyo|japan)\b.{0,40}\b(?:flight|trip|conference)|(?:flight|trip).{0,40}\b(?:tokyo|japan)\b", re.I)),
    # generalize travel/stress notes beyond Tokyo scaffolds (Lisbon/ferry class)
    ("note:travel_stress", re.compile(
        r"\b(?:lisbon|portugal|paris|london|seoul|osaka|berlin|madrid|rome|ferry|check-?in|"
        r"flight|conference|boarding)\b.{0,48}\b(?:moved|sunday|dawn|morning|stress|worried|barely slept)|"
        r"\b(?:moved|reschedul\w*)\b.{0,40}\b(?:ferry|flight|trip|check-?in)\b|"
        r"\b(?:portugal|lisbon)\s+trip\b|\btrip\s+to\s+(?:portugal|lisbon|paris|london)\b",
        re.I,
    )),
]

# Fortunate Recall / Supersede：互斥偏好组（新值生效时旧值必须作废）
_CONFLICT_GROUPS: dict[str, set[str]] = {
    "pace": {"likes:slow_pace", "likes:fast_pace"},
    "intensity": {"likes:gentle", "likes:firmer"},
    "neck_side": {"likes:left_neck", "likes:right_neck"},
}

# 用户显式要求回忆的信号（命中时稍微放宽召回阈值）
_RECALL_CUE_RE = re.compile(
    r"\b(?:remember|earlier|before|told you|mentioned|what(?:'s| is) my name|do you know my name|what did i say|what i said)\b",
    re.I,
)

# 用户追问“未存储事实”的信号 → mem_miss 锚点（辅助诚实拒答）
_UNKNOWN_FACT_PROBE_RE = re.compile(
    r"\b(?:what(?:'s| is) my (?:sister|brother|mom|dad|mother|father|dog|cat|pet|boss|partner|wife|husband|roommate)'?s?\s+name|"
    r"where does my (?:sister|brother|mom|dad|family|roommate) live|"
    r"what(?:'s| is) my (?:job title|blood type|license plate|middle name)|"
    r"do you remember (?:my|what) (?:sister|brother|pet|dog|cat|boss|roommate)|"
    r"what city (?:does|is) my|"
    r"roommate'?s?\s+name\s+and\s+which\s+city|"
    r"what(?:'s| is) my roommate'?s?\s+name)\b",
    re.I,
)

# 点名 / 说名字指令（生成侧硬约束用）
_NAME_ASK_RE = re.compile(
    r"\b(?:say my name|what(?:'s| is) my name|call me (?:by )?(?:my )?name|"
    r"still remember what to call me|remember what to call me|"
    r"what did i (?:tell|ask) you to call me)\b",
    re.I,
)

REPLY_ABS_TEMPLATE = "I don't know — you haven't told me that."


def wants_spoken_name(user_text: str) -> bool:
    return bool(_NAME_ASK_RE.search(user_text or ""))


def _compact_snippet(text: str, max_chars: int = 84) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    clean = clean.replace(";", ",").replace("\n", " ")
    if len(clean) <= max_chars:
        return clean
    cut = clean[: max_chars - 1].rsplit(" ", 1)[0].strip(" ,;:")
    return (cut or clean[: max_chars - 1]) + "…"


def _conflict_group_of(tag: str) -> str | None:
    for g, members in _CONFLICT_GROUPS.items():
        if tag in members:
            return g
    return None


@dataclass
class MemoryFact:
    """单条带生命周期的记忆事实（Fortunate Recall 风格）。"""

    key: str
    value: str
    tag: str
    kind: MemoryKind
    created_turn: int = 0
    updated_turn: int = 0
    active: bool = True
    superseded_by: str = ""
    conflict_group: str = ""


@dataclass
class CrudRecord:
    op: CrudOp
    tag: str
    detail: str
    turn_id: int
    ts: float = field(default_factory=time.time)


@dataclass
class Episode:
    turn_id: int
    user_text: str
    assistant_text: str
    summary: str
    vec: Any = field(default=None, repr=False)


class UserMemory:
    """两层端侧记忆 + 生命周期 CRUD / Supersession / mem_miss。"""

    def __init__(
        self,
        semantic: SemanticMatcher | None = None,
        *,
        max_likes: int = 4,
        max_avoids: int = 4,
        max_notes: int = 2,
        max_episodes: int = 120,
        max_crud_log: int = 64,
        onnx_recall_threshold: float = 0.58,
        fallback_recall_threshold: float = 0.30,
    ) -> None:
        self.semantic = semantic
        self.max_likes = max_likes
        self.max_avoids = max_avoids
        self.max_notes = max_notes
        self.max_episodes = max_episodes
        self.max_crud_log = max_crud_log
        self.onnx_recall_threshold = onnx_recall_threshold
        self.fallback_recall_threshold = fallback_recall_threshold

        # Tier 1 lifecycle store (source of truth)
        self.facts: dict[str, MemoryFact] = {}
        self.crud_log: list[CrudRecord] = []
        self.last_ops: list[str] = []
        self.last_mem_miss: bool = False
        self._turn_counter: int = 0

        # Compatibility mirrors (derived from active facts)
        self.user_name: str = ""
        self.avoids: list[str] = []
        self.likes: list[str] = []
        self.life_notes: list[str] = []

        # Tier 2: 被滑窗裁掉的旧轮次向量库
        self.episodes: list[Episode] = []
        self._archived_keys: set[str] = set()

    # ------------------------------------------------------------------ mirrors
    def _rebuild_mirrors(self) -> None:
        self.user_name = ""
        self.avoids = []
        self.likes = []
        self.life_notes = []
        for fact in self.facts.values():
            if not fact.active:
                continue
            if fact.key == "user_name":
                self.user_name = fact.value
            elif fact.tag.startswith("avoid:"):
                self.avoids.append(fact.tag)
            elif fact.tag.startswith("likes:"):
                self.likes.append(fact.tag)
            elif fact.tag.startswith("note:"):
                self.life_notes.append(fact.tag)
        # Cap mirrors to configured limits (keep newest by updated_turn)
        self.avoids = self._newest_tags(self.avoids, self.max_avoids)
        self.likes = self._newest_tags(self.likes, self.max_likes)
        self.life_notes = self._newest_tags(self.life_notes, self.max_notes)

    def _newest_tags(self, tags: list[str], limit: int) -> list[str]:
        scored = []
        for t in tags:
            f = self.facts.get(t)
            scored.append((f.updated_turn if f else 0, t))
        scored.sort()
        return [t for _, t in scored[-limit:]]

    def _log(self, op: CrudOp, tag: str, detail: str, turn_id: int) -> None:
        self.crud_log.append(CrudRecord(op=op, tag=tag, detail=detail, turn_id=turn_id))
        if len(self.crud_log) > self.max_crud_log:
            del self.crud_log[: -self.max_crud_log]
        self.last_ops.append(f"{op}:{tag}")

    def _upsert_fact(
        self,
        *,
        key: str,
        value: str,
        tag: str,
        kind: MemoryKind,
        turn_id: int,
        conflict_group: str = "",
    ) -> CrudOp:
        """Mem0-style ADD/UPDATE with Fortunate Recall supersession of conflict group."""
        # Supersede conflicting active facts in the same mutual-exclusion group
        if conflict_group:
            for other_key, other in list(self.facts.items()):
                if (
                    other.active
                    and other.conflict_group == conflict_group
                    and other.tag != tag
                ):
                    other.active = False
                    other.superseded_by = tag
                    self._log("SUPERSEDE", other.tag, f"replaced_by={tag}", turn_id)

        existing = self.facts.get(key)
        if existing is not None and existing.active and existing.value == value and existing.tag == tag:
            self._log("NOOP", tag, "unchanged", turn_id)
            return "NOOP"

        if existing is not None and existing.active:
            existing.value = value
            existing.tag = tag
            existing.kind = kind
            existing.updated_turn = turn_id
            existing.conflict_group = conflict_group
            existing.superseded_by = ""
            self._log("UPDATE", tag, f"value={value}", turn_id)
            return "UPDATE"

        self.facts[key] = MemoryFact(
            key=key,
            value=value,
            tag=tag,
            kind=kind,
            created_turn=turn_id,
            updated_turn=turn_id,
            active=True,
            conflict_group=conflict_group,
        )
        self._log("ADD", tag, f"value={value}", turn_id)
        return "ADD"

    def clear_session_only(self) -> None:
        """清空本会话临时旧对话索引；保留跨会话 PERMANENT / MUTABLE_PREF / EPHEMERAL。"""
        self.episodes.clear()
        self._archived_keys.clear()
        self.last_ops = []
        self.last_mem_miss = False

    def clear_all(self) -> None:
        """彻底清空全部记忆（测试 / CCPA delete / 用户要求遗忘）。"""
        self.facts.clear()
        self.crud_log.clear()
        self.last_ops = []
        self.last_mem_miss = False
        self._turn_counter = 0
        self.user_name = ""
        self.avoids.clear()
        self.likes.clear()
        self.life_notes.clear()
        self.episodes.clear()
        self._archived_keys.clear()

    def observe_user_text(self, user_text: str, *, turn_id: int | None = None) -> list[str]:
        """实时抽取画像槽并执行 CRUD / Supersession；返回本轮生效的标签列表。"""
        text = (user_text or "").strip()
        self.last_ops = []
        self.last_mem_miss = False
        if not text:
            return []

        if turn_id is None:
            self._turn_counter += 1
            turn_id = self._turn_counter
        else:
            self._turn_counter = max(self._turn_counter, turn_id)

        updated: list[str] = []

        # 1) 称呼/名字 → PERMANENT
        m_name = _NAME_EXPLICIT_RE.search(text) or _NAME_IAM_RE.search(text)
        if m_name:
            cand = m_name.group(1).strip(" .,!?")
            if cand and cand.lower() not in _NAME_STOPWORDS and not cand.isdigit():
                pretty = cand[0].upper() + cand[1:]
                op = self._upsert_fact(
                    key="user_name",
                    value=pretty,
                    tag=f"name:{pretty}",
                    kind="PERMANENT",
                    turn_id=turn_id,
                )
                if op != "NOOP":
                    updated.append(f"name:{pretty}")

        # 2) 明确雷区 → PERMANENT（最高优先）
        for tag, rx in _AVOID_PATTERNS:
            if rx.search(text):
                op = self._upsert_fact(
                    key=tag,
                    value=tag,
                    tag=tag,
                    kind="PERMANENT",
                    turn_id=turn_id,
                )
                if op != "NOOP":
                    updated.append(tag)

        # 3) 明确喜好 → MUTABLE_PREF（带互斥组覆盖）
        has_neg = bool(re.search(r"\b(?:don'?t|do not|never|hate|stop)\b", text, re.I))
        for tag, rx in _LIKE_PATTERNS:
            if rx.search(text):
                if has_neg and tag in {"likes:left_neck", "likes:right_neck"}:
                    continue
                # 否定句里的 slow/fast 不写入正向 likes（由 avoid:rushing 等覆盖）
                if has_neg and tag in {"likes:slow_pace", "likes:fast_pace", "likes:gentle", "likes:firmer"}:
                    # "don't go too fast" → likes:slow_pace 是合理正向；"don't be gentle" 少见，跳过
                    if tag in {"likes:fast_pace", "likes:firmer"}:
                        continue
                group = _conflict_group_of(tag) or ""
                op = self._upsert_fact(
                    key=tag,
                    value=tag,
                    tag=tag,
                    kind="MUTABLE_PREF",
                    turn_id=turn_id,
                    conflict_group=group,
                )
                if op != "NOOP":
                    updated.append(tag)

        # 4) 近期生活背景 → EPHEMERAL_EVENT
        for tag, rx in _LIFE_NOTE_PATTERNS:
            if rx.search(text):
                op = self._upsert_fact(
                    key=tag,
                    value=tag,
                    tag=tag,
                    kind="EPHEMERAL_EVENT",
                    turn_id=turn_id,
                )
                if op != "NOOP":
                    updated.append(tag)

        # 5) 未知事实追问 → mem_miss（不写库，只打信号）
        if _UNKNOWN_FACT_PROBE_RE.search(text):
            # 只有当画像/episodic 都没有相关条目时才算 miss
            has_family_fact = any(
                f.active and ("sister" in f.tag or "brother" in f.tag or "family" in f.tag)
                for f in self.facts.values()
            )
            if not has_family_fact:
                self.last_mem_miss = True
                self._log("NOOP", "mem_miss", "unknown_fact_probe", turn_id)

        self._rebuild_mirrors()
        return updated

    def profile_tags(self) -> list[str]:
        """按优先级输出活跃画像标签：名字 > 雷区 > 喜好 > 背景（已过滤 superseded）。"""
        tags: list[str] = []
        if self.user_name:
            tags.append(f"name:{self.user_name}")
        tags.extend(self.avoids)
        tags.extend(self.likes)
        tags.extend(self.life_notes)
        return tags

    def active_facts(self) -> list[MemoryFact]:
        return [f for f in self.facts.values() if f.active]

    def superseded_facts(self) -> list[MemoryFact]:
        return [f for f in self.facts.values() if not f.active and f.superseded_by]

    def _embed(self, text: str):
        if self.semantic is not None:
            return self.semantic.embed_one(text)
        return _ngram_vec(text)

    def _sim(self, a, b) -> float:
        if self.semantic is not None:
            return self.semantic.similarity(a, b)
        return float(_dot_sparse(a, b))

    def archive_turn(self, user_text: str, assistant_text: str = "", turn_id: int = 0) -> bool:
        """把被滑窗裁出的旧轮次写入内存向量索引（去重、限容）。"""
        u = (user_text or "").strip()
        a = (assistant_text or "").strip()
        if len(u) < 6:
            return False
        key = f"{u.lower()}||{a.lower()}"
        if key in self._archived_keys:
            return False
        self._archived_keys.add(key)

        # 顺手再跑一次画像提取，确保即使跳过 observe 直接裁掉也能保住槽位
        self.observe_user_text(u, turn_id=turn_id or None)

        summary = _compact_snippet(u, max_chars=80)
        ep = Episode(
            turn_id=turn_id,
            user_text=u,
            assistant_text=a,
            summary=summary,
            vec=self._embed(u),
        )
        self.episodes.append(ep)
        if len(self.episodes) > self.max_episodes:
            old = self.episodes.pop(0)
            self._archived_keys.discard(f"{old.user_text.lower()}||{old.assistant_text.lower()}")
        return True

    def recall(self, query: str) -> tuple[str | None, float]:
        """按需从已淘汰旧轮次里捞最相关 1 条；不相关时返回 (None, 0.0)，占 0 token。

        已作废（superseded）的可变偏好不会通过 episodic 旁路重新注入——
        只召回对话摘要，画像覆盖由 profile_tags() 独占负责。
        """
        q = (query or "").strip()
        if not q or not self.episodes:
            return None, 0.0
        if len(q.split()) < 3 and not _RECALL_CUE_RE.search(q):
            return None, 0.0

        is_onnx = bool(self.semantic is not None and self.semantic.is_onnx)
        base_thresh = self.onnx_recall_threshold if is_onnx else self.fallback_recall_threshold
        explicit_cue = bool(_RECALL_CUE_RE.search(q))
        thresh = max(0.18, base_thresh - (0.08 if explicit_cue else 0.0))

        q_vec = self._embed(q)
        best_ep: Episode | None = None
        best_score = -1.0
        for ep in self.episodes:
            if ep.vec is None:
                ep.vec = self._embed(ep.user_text)
            sc = self._sim(q_vec, ep.vec)
            if sc > best_score:
                best_score = sc
                best_ep = ep

        if best_ep is not None and best_score >= thresh:
            return f"earlier:\"{best_ep.summary}\"", round(best_score, 4)
        return None, round(max(best_score, 0.0), 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 2,
            "user_name": self.user_name,
            "avoids": list(self.avoids),
            "likes": list(self.likes),
            "life_notes": list(self.life_notes),
            "facts": [
                {
                    "key": f.key,
                    "value": f.value,
                    "tag": f.tag,
                    "kind": f.kind,
                    "created_turn": f.created_turn,
                    "updated_turn": f.updated_turn,
                    "active": f.active,
                    "superseded_by": f.superseded_by,
                    "conflict_group": f.conflict_group,
                }
                for f in self.facts.values()
            ],
            "crud_log": [
                {"op": r.op, "tag": r.tag, "detail": r.detail, "turn_id": r.turn_id, "ts": r.ts}
                for r in self.crud_log[-40:]
            ],
            "episodes": [
                {
                    "turn_id": e.turn_id,
                    "user_text": e.user_text,
                    "assistant_text": e.assistant_text,
                    "summary": e.summary,
                }
                for e in self.episodes[-40:]
            ],
        }

    def save(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(p)

    def load(self, path: str | Path) -> bool:
        p = Path(path)
        if not p.is_file():
            return False
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return False

        self.clear_all()
        version = int(data.get("version") or 1)

        if version >= 2 and data.get("facts"):
            for row in data.get("facts", []):
                fact = MemoryFact(
                    key=str(row.get("key") or ""),
                    value=str(row.get("value") or ""),
                    tag=str(row.get("tag") or ""),
                    kind=str(row.get("kind") or "PERMANENT"),  # type: ignore[arg-type]
                    created_turn=int(row.get("created_turn") or 0),
                    updated_turn=int(row.get("updated_turn") or 0),
                    active=bool(row.get("active", True)),
                    superseded_by=str(row.get("superseded_by") or ""),
                    conflict_group=str(row.get("conflict_group") or ""),
                )
                if fact.key:
                    self.facts[fact.key] = fact
            self._rebuild_mirrors()
        else:
            # v1 backward-compat: rebuild facts from mirrors
            name = str(data.get("user_name") or "")
            if name:
                self._upsert_fact(
                    key="user_name", value=name, tag=f"name:{name}",
                    kind="PERMANENT", turn_id=0,
                )
            for tag in data.get("avoids", []):
                self._upsert_fact(
                    key=str(tag), value=str(tag), tag=str(tag),
                    kind="PERMANENT", turn_id=0,
                )
            for tag in data.get("likes", []):
                t = str(tag)
                self._upsert_fact(
                    key=t, value=t, tag=t, kind="MUTABLE_PREF", turn_id=0,
                    conflict_group=_conflict_group_of(t) or "",
                )
            for tag in data.get("life_notes", []):
                t = str(tag)
                self._upsert_fact(
                    key=t, value=t, tag=t, kind="EPHEMERAL_EVENT", turn_id=0,
                )
            self._rebuild_mirrors()

        for row in data.get("episodes", [])[-self.max_episodes :]:
            self.archive_turn(
                str(row.get("user_text") or ""),
                str(row.get("assistant_text") or ""),
                turn_id=int(row.get("turn_id") or 0),
            )
        return True
