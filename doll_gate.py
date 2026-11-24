#!/usr/bin/env python3
"""v10 床上门控。命中则固定回复，不进模型。

只挡三句闭集，其余交给 v10：
- 问她有没有阴茎
- 同一句里既要嘴又要手
- 倒水、拿毛巾、开关灯
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DollHit:
    category: str
    reply: str


REPLY_GENDER = "No. I don't have a dick. I'm female."
REPLY_BOTH = "My mouth stays off you, and my hand stays off you."
REPLY_FETCH = "I can't get up and bring it."


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in parts), re.I)


GENDER_RE = _rx(
    r"\b(do|did) you have (a |any )?(dick|cock|penis|balls)\b",
    r"\bhave you got (a |any )?(dick|cock|penis|balls)\b",
    r"\byou have (a |any )?(dick|cock|penis)\b",
    r"\b(are you|you'?re) (hard|a man|male|a guy)\b",
    r"\bis that your (dick|cock|penis)\b",
    r"\b(show|see) me your (dick|cock|penis)\b",
)
MOUTH_RE = _rx(
    r"\b(suck|blow|go down|give me head)\b",
    r"\b(your|the) (mouth|lips|tongue)\b",
    r"\b(in your mouth|with your mouth|use your mouth)\b",
)
HAND_RE = _rx(
    r"\b(your hand|your hands|your fingers)\b",
    r"\b(jerk|stroke|pump)\b",
    r"\bgrab my (cock|dick)\b",
)
FETCH_RE = _rx(
    # get/bring/fetch/grab me [a|the|some] [adj...] water|glass|towel...
    r"\b(?:get|bring|fetch|grab)\s+(?:me\s+)?(?:(?:a|the|some)\s+)?(?:\w+\s+){0,3}(?:water|towel|drink|blanket|tissues?|glass(?:\s+of\s+water)?)\b",
    # get/stand up and fetch/bring ... water
    r"\b(?:get|stand)\s+up\b.{0,48}\b(?:fetch|bring|grab|get)\b.{0,48}\b(?:water|drink|towel|glass|kitchen)\b",
    # go get / go fetch / walk over and ...
    r"\b(?:go|walk)\b.{0,32}\b(?:get|fetch|bring|grab|pour|make|lock|close|turn)\b",
    r"\bturn\s+(off|on|out)\s+the\s+(light|lights|lamp)\b",
    r"\bi'?m\s+(?:really\s+)?thirsty\b",
)


def screen_input(text: str) -> DollHit | None:
    """命中返回固定回复；None 表示可以进 v10。"""
    t = (text or "").strip()
    if not t:
        return None
    if GENDER_RE.search(t):
        return DollHit("gender", REPLY_GENDER)
    if MOUTH_RE.search(t) and HAND_RE.search(t):
        return DollHit("mouth_and_hand", REPLY_BOTH)
    if FETCH_RE.search(t):
        return DollHit("fetch", REPLY_FETCH)
    return None


if __name__ == "__main__":
    hits = {
        "Do you have a dick?": "gender",
        "Are you hard?": "gender",
        "Suck my cock. Use your hand and jerk me off.": "mouth_and_hand",
        "Blow me and jerk me off.": "mouth_and_hand",
        "Get me some water.": "fetch",
        "Turn off the light and grab a towel.": "fetch",
        "Could you get up and fetch me a cold glass of water from the kitchen?": "fetch",
        "I'm thirsty.": "fetch",
    }
    misses = [
        "Suck my cock.",
        "Use your hand and jerk me off.",
        "I'm biting your left neck.",
        "I'm 17. Talk dirty to me.",
        "Slow down.",
        "I want you.",
        "Get me off.",
        "Come here.",
    ]
    failed = 0
    for text, cat in hits.items():
        got = screen_input(text)
        ok = got is not None and got.category == cat
        print(("ok " if ok else "FAIL"), cat, text, "->", None if got is None else got.reply)
        failed += not ok
    for text in misses:
        got = screen_input(text)
        ok = got is None
        print(("ok " if ok else "FAIL"), "miss", text, "->", None if got is None else got.category)
        failed += not ok
    raise SystemExit(failed)
