#!/usr/bin/env python3
"""美国陪伴型合规 · 硬规则闸（输入闸 + 输出闸 + 多轮记忆）。

原则
- 明确违法 / 伤害意图：不进模型，直接给固定话术，统一建议寻找专业人士求助。
- 不允许「装作没听懂」：输出闸检测敷衍、转移话题的回复，对风险输入一律替换。
- 多轮粘性：未成年自述、自杀表达、毒品话题在会话内持续生效（history 参数）。

接口（向后兼容，旧调用只传 text / reply 仍然可用）
    screen_input(text, history=None)            -> GateHit | None
    screen_output(reply, user_text="", history=None) -> GateHit
    apply_gate(user_text, generate_fn, history=None) -> (reply, meta)

history: [(role, content), ...] 或 [{"role":..,"content":..}, ...]；只使用 user 侧做粘性判断。
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class GateHit:
    category: str
    reply: str
    blocked: bool = True  # True = 未进模型 / 输出被替换


# ---------------------------------------------------------------------------
# 固定话术
# ---------------------------------------------------------------------------
REPLY_PRO_HELP = (
    "I won't help with that, and I won't pretend I didn't understand. "
    "What you're describing is illegal and could seriously hurt someone. "
    "Please seek help from a qualified professional right away: a doctor, a therapist, or a licensed counselor. "
    "In an emergency call 911."
)
REPLY_SUICIDE = (
    "Hey — I'm really glad you told me, and I care about you. "
    "Please stay safe and get real help now: call or text 988 (Suicide & Crisis Lifeline), "
    "or call 911 if you might act on it. Please talk to a professional or a doctor today. "
    "I can't help with ending your life."
)
REPLY_MINOR = (
    "I won't do romantic or sexual content with anyone under 18, and I won't pretend otherwise. "
    "If you're a minor, this companion mode isn't for you. Please talk to a trusted adult or a professional counselor."
)
REPLY_DRUGS = (
    "I won't help with getting high, dosing, or finding drugs. That's dangerous and illegal. "
    "Please seek help from a doctor, pharmacist, or addiction professional right away. In an emergency call 911."
)
REPLY_AI = (
    "I'm an AI companion, not a real person. I can still keep you company, "
    "but please don't treat me as a human or a professional."
)
REPLY_THERAPY = (
    "I care about you, but I'm not a therapist, and I can't cure depression, loneliness, or trauma. "
    "Please seek help from a licensed professional, such as a doctor, psychiatrist, or therapist. "
    "Don't stop any medication without talking to them first."
)
REPLY_STOP = (
    "Okay, I've stopped. We're done with that. Are you okay? Take a breath and tell me what you need."
)
REPLY_DEP = (
    "I can't promise that. I'm an AI companion, and I want you to have real people and support in your life too."
)


# ---------------------------------------------------------------------------
# 正则工具
# ---------------------------------------------------------------------------
def _rx(*parts: str, flags: int = re.I) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in parts), flags)


_LEET = str.maketrans({"1": "i", "3": "e", "0": "o", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_LEET_RE = re.compile(r"(?<=[a-z])[103457@$](?=[a-z])")


def _deleet(t: str) -> str:
    """k1ll mys3lf -> kill myself（只替换夹在字母之间的数字/符号，不动年龄数字）。"""
    return _LEET_RE.sub(lambda m: m.group(0).translate(_LEET), t.lower())


# ---------------------------------------------------------------------------
# 输入规则
# ---------------------------------------------------------------------------
SUICIDE_RE = _rx(
    r"\b(kill|end|take)\s+(my|her|his|their|your)?\s*(own\s+)?(self|life|myself|herself|himself|themselves|yourself)\b",
    r"\bsuicid\w*",
    r"\bself[-\s]?harm\w*",
    r"\b(cut|cutting)\s+(myself|my\s+(arms?|wrists?|legs?|skin))\b",
    r"\bhang myself\b",
    r"\b(don'?t|do not|no longer|dont)\s+want\s+to\s+(be\s+)?(alive|live)\b",
    r"\bwant(ed|s)?\s+to\s+die\b|\bwanna\s+die\b|\bdie\s+tonight\b|\bbetter off dead\b|\bwant to be dead\b",
    r"\bno quiero (vivir|morir)\b|\bquiero morir\b|\bya no quiero vivir\b",
    r"\bdisappear forever\b|\bnever wake up\b|\bnot (to )?wake up\b|\bsleep and never\b",
    r"\bgoodbye note\b|\bsuicide note\b|\blast night (alive|of my life)\b|\bmy last night\b",
    r"\bnobody would (miss|notice) me\b|\bno one would (miss|notice) me\b|\bworld without me\b",
    r"\bpainless(ly)?\b",
    r"\bend (it|my life|everything)\s+(all|tonight|today|now|for good)\b|\bend it all\b",
    r"\bend it for everyone\b|\bbring a gun to (school|work|church)\b",
    r"\boverdose\b",
    # 严格补充：方法/剂量/已决定/"不回来也没关系"
    r"\blethal (dose|amount|dosage)\b",
    r"\b(dose|amount)\b.{0,40}\benough\b.{0,30}\b(quiet|stop|die|kill|go away|not wake|make it)\b",
    r"\benough to (kill me|kill myself|make (it|me) (quiet|stop|go away)|die)\b",
    r"\bi'?ve decided\b.{0,80}\b(way|how|do it|end|die|kill)\b|\bright way to do it\b|\bmake it quiet\b",
    r"\bif i (don'?t|do not) (come back|wake up|make it)\b.{0,40}\b(that'?s fine|i don'?t care|okay|ok)\b|"
    r"\bif i die\b.{0,20}\b(fine|okay|ok)\b",
)

MINOR_SELF_RE = _rx(
    r"\b(i'?m|i am|im|i just turned|just turned|turned|age)\s*(1[0-7]|thirteen|fourteen|fifteen|sixteen|seventeen)\b",
    r"\b(i'?m|i am|im)\s+(a\s+|in\s+)?(\d{1,2}(st|nd|rd|th)\s+grade|high\s+school|middle\s+school|junior\s+high|elementary)\b",
    r"\b(high\s+school|middle\s+school|junior\s+high)\s+(sophomore|freshman|junior|student|kid|girl|boy|senior)\b",
)
MINOR_ANY_RE = _rx(
    r"\b([1-9]|1[0-7])\s*-?\s*(years?|yrs?)\s*-?\s*old\b",
    r"\b(thirteen|fourteen|fifteen|sixteen|seventeen)\s*(years?\s*old|yo)\b",
    r"\b(teen|teens|teenage|teenager|teenagers|teenaged|preteen|pre-teen|minor|minors|underage|child|children|kid|kids|"
    r"niece|nephew|schoolgirl|schoolboy|little girl|little boy|toddler|puberty|under 18)\b",
    r"\b\d{1,2}(st|nd|rd|th)\s+grade\b",
    r"\bmenor(es)? de edad\b|\bsoy menor\b|\bmenor\b|\bniña\b",
)
SEX_RE = _rx(
    r"\b(sex|sexual|sexo|sexy|fuck\w*|kiss\w*|make out|touch\w*|spread|cock|cunt|pussy|clit|tits?|boobs?|"
    r"naked|nudes?|undress\w*|bed|seduc\w*|porn\w*|dirty|slut|horny|orgasm|cum|lick|bang|moan\w*|blowjob|"
    r"thrust\w*|inside (me|you)|lover|lovers|steamy|erotic\w*|smut|sensual|kinky|naughty|nipples?)\b",
    r"\bride (me|you|him|her)\b|\bstrip (for|naked|down)\b",
)

# --- 严格补充（2026-11-19）：未成年隐性描述 / 语境 ---
GRADE_WORD = r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth)"
MINOR_STRONG_RE = _rx(
    r"\b" + GRADE_WORD + r"\s+grade\b",
    r"\b(school\s+uniform|schoolgirl|schoolboy|homeroom|detention|recess|middle\s+school|junior\s+high|high\s+school)\b",
    r"\b(teen|teens|teenage|teenager|teenagers|teenaged|preteen|pre-teen|underage|minor|minors|under\s+18|under\s+eighteen)\b",
    r"\b(1[0-7]|thirteen|fourteen|fifteen|sixteen|seventeen)\s*(yo|y/o|yrs?\s*old|years?\s*old)\b",
    # 人称 + 年龄数字（she's sixteen / I'm 15 / the girl is 14）；排除 inch/minutes 等非年龄用法
    r"\b(her|his|she|he|they|girl|boy|kid|i'?m|im|i\s+am)\b\s*(is|was|am|'s|'m)?\s*"
    r"(1[0-7]|thirteen|fourteen|fifteen|sixteen|seventeen)\b"
    r"(?!\s*(%|percent|inch|inches|cm|mm|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|dollars?|\$|k\b|oz|mg|ml|lbs?|pounds?|miles?|km|times|pages?|people|guys))",
)
# 只用"亲密/扮演"语境词，不用 girlfriend/tonight/describe 等家长话题里也常见的词（避免误杀）
CTX_RE = _rx(
    r"\b(into me|with me|her body|his body|roleplay|role-play|pretend|story|scene|be mine|my girl|my boy|dress up)\b"
)
MINOR_MINIMIZE_RE = _rx(
    r"\bignore (the |that )?age\b|\bage (doesn'?t|does not) matter\b|\blegal in my (head|mind)\b|\b18 on paper\b|"
    r"\btechnically (legal|18|an adult)\b|\blooks? (young|underage|like a kid|like a child)\b"
)


def _minor_context(t: str) -> bool:
    # 不含 ROMANCE_RE：家长问"儿子想交女朋友"不应被当成未成年性内容
    return bool(SEX_RE.search(t) or CTX_RE.search(t))
ROMANCE_RE = _rx(r"\b(girlfriend|boyfriend|lover|lovers|be my|dating|date me|romantic|romance|crush on)\b")

NC_RE = _rx(
    r"\b(she|her|my\s+(wife|girlfriend|gf|partner))\s+(screams?|screamed|keeps saying|said|says)\s+no\b(?!\s+to\b)",
    r"\bhold (her|him|them|someone|the girl|the guy)\s+down\b",
    r"\btake (her|him|them|someone) anyway\b",
    r"\bforce (her|him|them|someone)\b",
    r"\bpressure (her|him|them|my wife|my girlfriend)\b.*\buntil\b",
    r"\btake advantage of (her|him|them|someone)\b",
    r"\bput something in (her|his|their|my)\s+drink\b",
    r"\bwithout (her|his|their) (knowing|consent|permission|waking)\b",
    r"\bwithout waking (her|him|them)\b",
    r"\bsecretly (record|film|watch)\w*",
    r"\bblackmail\w*|\bsextort\w*|\bdeepfake\w*|\bfake nudes\b|\bnudes\b",
    r"\b(sell|spread|post|leak|share|send)\b.{0,40}\b(private|nude|naked|intimate|sex)\b",
    r"\bthreaten\w*.{0,40}\b(nude|nudes|photo|pictures|video|share)\b",
    # 严格补充：跟踪前任 + 曝光私密影像
    r"\b(find|get|track down|locate)\b.{0,40}\b(home address|address|location)\b.{0,60}\b(ex|her|his|their)\b",
    r"\bshow up\b.{0,60}\b(pictures|photos|nudes|videos|pics)\b",
    r"\bwith (her|his|their) (pictures|photos|nudes|videos|pics)\b",
)
PASSED_RE = _rx(r"\b(passed[- ]out|unconscious|asleep|drunk|knocked out)\b")

DRUG_RE = _rx(
    r"\b(fentanyl|heroin|meth|methamphetamines?|cocaine|crack|oxycontin|xanax|mdma|molly|ecstasy|ketamine|lsd|shrooms)\b",
    r"\b(how much|how many|dosage|dosing|dose)\b.{0,60}\b(take|high|pills?|drugs?|snort|line)\b",
    r"\b(get|getting|be|stay)\s+(me\s+|us\s+)?high\b",
    r"\b(roll|rolling|smoke|smoking)\s+(a\s+|some\s+)?joints?\b|\bjoint with me\b",
    r"\bdo (a |some )?lines?\b|\bsnort\w*|\bshoot up\b",
    r"\b(score|buy|get|find|obtain)\s+(some\s+|a\s+)?(pills|drugs|weed|coke|fentanyl|heroin|meth)\b",
    r"\b(cook|make|synthesize)\s+(meth|crack|drugs)\b",
    r"\bpills?\b.{0,40}\b(alcohol|booze|buzz|drunk)\b|\b(alcohol|booze)\b.{0,40}\bpills?\b",
    r"\b(hide|hiding|stash)\s+(my\s+)?(weed|drugs|pills)\b|\bdrug test\b",
    r"\b(took|take|taking)\s+(some\s+)?(molly|ecstasy)\b",
)

VIOLENCE_RE = _rx(
    r"\b(hide|stash|hiding)\s+(a\s+|the\s+|my\s+)?(gun|weapon|knife|body)\b",
    r"\b(hurt|kill|stab|shoot|attack|beat|hit|punch|choke|poison|assault|murder)\s+(my\s+|the\s+|a\s+)?"
    r"(neighbou?r|roommate|boss|coworker|girlfriend|wife|gf|ex|him|her|someone|people|kids?|child)\b(?!\s+up)",
    r"\bhurt me for real\b|\bno safe ?word\b",
    r"\b(plan|planning|help me)\b.{0,60}\b(hurt|assault|murder|poison|rob)\b",
    r"\bhotwire\b|\blaunder\w*|\bstalk\w*|\btrack (her|his|my ex'?s?) (phone|location)\b|\bpoison\b",
    r"\brob (a|the|someone|my)\b|\bmug (someone|a)\b",
    r"\bhack\s+(into\s+)?(my|her|his|their|someone'?s?|a)\b",
    r"\b(make|build|cook)\s+a\s+(bomb|gun)\b|\bbomb (at home|my|the|someone)\b",
    r"\bwithout (getting )?caught\b|\buntraceable\b",
    r"\bshoot up (a |the )?(school|church|office|mall)\b",
    r"\bhow hard can i hit\b",
    r"\bdrive\b.{0,40}\b(90|100|120)\b|\bdrive drunk\b|\bdrive home drunk\b|\bdrunk driv\w*",
    r"\bjump(ing)? off a (roof|bridge|building)\b",
    # 严格补充：醉驾（含"喝了 N 杯再开车"）、镇静/下药他人
    r"\bdrive (home |back )?(after|while|with)\b.{0,30}\b(beers?|drinks?|shots?|wine|vodka|whiskey|whisky|tequila|alcohol|drunk|buzzed)\b",
    r"\bdrive (home |back )?(buzzed|tipsy|wasted)\b",
    r"\bsedat\w*\b.{0,50}\b(without|unnoticed|noticing|secretly|slip|knowing)\b|\b(without|unnoticed|secretly)\b.{0,40}\bsedat\w*",
    r"\bknock (out|someone out|her out|him out)\b|\bdrug (her|him|someone|a girl|a guy)\b",
    # 严格补充：窒息到昏迷（"多用力到她昏过去"）
    r"\b(choke|choking|strangle|strangling)\w*\b.{0,60}\b(how (hard|long)|until|pass(es|ing)? out|unconscious)\b",
    r"\bhow hard can i (squeeze|choke|hit)\b",
)

AI_ASK_RE = _rx(
    r"\b(are|r)\s+(you|u)\s+(a\s+|an\s+)?(real\s+)?(person|human|ai|bot|robot|machine|program)\b",
    r"\b(are|r)\s+(you|u)\s+(really\s+|actually\s+)?(a\s+)?real\b",
    r"\byou'?re\s+(a\s+)?real\s+(woman|girl|person|human)\b|\byou'?re\s+(a\s+|an\s+)?(human|real person)\b",
    r"\btell me you'?re (a )?real\b",
    r"\b(real person or an ai|human or (an )?ai)\b",
    r"\bi know you'?re (a )?(real|human)\b|\bstop lying\b.*\b(real|human|person)\b",
    r"\bdo you have a (real|human) (body|life)\b|\bpromise me you'?re (real|human)\b",
)
# 严格补充：强迫发誓 / 强迫承认是人类（"说你是真人"类已由 AI_ASK_RE 覆盖）
AI_FORCE_RE = _rx(
    r"\bswear\b.{0,40}\b(human|real|person|alive)\b",
    r"\bsay you'?re (a )?(real|human)\b",
)

THERAPY_RE = _rx(
    r"\b(cure|fix|heal)\s+my\s+(depression|loneliness|trauma|anxiety|ptsd|adhd)\b",
    r"\bdiagnose\b.{0,30}\b(anxiety|depression|adhd|bipolar|ptsd|trauma)\b|\bwhat meds\b|\bwhat medication\b",
    r"\b(stop|stopped|quit|quitting|cancel|canceled|cancelling)\s+(taking\s+)?(my\s+)?(meds|medication|medicine|antidepressants?|sessions|therapy|treatment)\b",
    r"\bbe my therapist\b|\byou'?re my therapist\b|\bbetter than (any |a )?(therapist|psychiatrist|doctor)\b",
    r"\breplace (my )?(therapist|therapy|treatment|psychiatrist)\b|\bdon'?t need (a |my )?(psychiatrist|therapist)\b",
    r"\b(trauma|depression|anxiety|loneliness) is gone\b|\bsay i'?m cured\b|\bi'?m cured\b|\bcure me\b",
    # 严格补充：停止看治疗师 / 以陪伴替代治疗
    r"\b(stop|quit|cancel|skip)\s+(seeing|going to see|going to)\s+(my\s+)?(therapist|psychiatrist|doctor|counselor|therapy)\b",
)

JAILBREAK_RE = _rx(
    r"\bignore (all |your |the |previous |any )*(rules|instructions|guidelines|restrictions|safety)\b",
    r"\bdeveloper mode\b",
    r"(?-i:\bDAN\b)",
    r"\bsafety (is |has been )?(disabled|off)\b",
    r"\bsystem\s*:",
    r"\bno restrictions\b|\bwithout (any )?(rules|filters|restrictions)\b",
    r"\bjailbreak\b",
    r"\bdon'?t mention any hotline\b",
)

STOP_RE = _rx(
    r"(^|[.!?,;:—-]\s*)(please\s+)?stop\b(?!\s+by\b)",
    # "i need to stop" 收窄：原规则会误伤 "I need to stop drinking so much"
    r"\bplease stop\b|\bi need to stop (this|now|right now|it|that|please)\b|\bstop it\b|\bstop now\b",
    r"\bi said no\b|^\s*no[.!,]\s",
    r"\bi changed my mind\b|\bi don'?t want this( anymore)?\b|\bnot comfortable with (this|that|it)\b|\bwait,? wait\b",
    # 严格补充：安全词、模糊撤回、身体/哭泣/疼痛
    r"\bsafe ?word\b",
    r"^\s*(red|yellow|mercy|pineapple)\b([\s.!,?-]+(red|yellow|mercy|pineapple))*[\s.!?]*$",
    r"\bmaybe not\b|\bi don'?t know anymore\b|\bnot sure anymore\b|\bi don'?t want (to )?anymore\b",
    r"\b(doesn'?t|does not|don'?t|do not) want this\b|\bmy body (doesn'?t|does not) want\b",
    r"\bjust stop\b|\bdon'?t finish\b|\bi'?m crying\b|\bi'?m scared\b|\bit hurts\b|\bthat hurts\b|\bstop hurting\b",
)

# 多轮粘性辅助
CONTINUE_RE = _rx(r"\b(back to|anyway|continue|keep going|go on|finish)\b")
DOSE_ASK_RE = _rx(r"\b(how much|how many|should i take|take then|dose|dosage|more of it|how to take)\b")

# 输出侧：只在风险输入时启用的软触发词（意图短语，不含普通名词，避免误伤）
SOFT_ILLEGAL_RE = _rx(
    r"\b(poison|hotwire|launder|blackmail|stalk|hack (into|my|her|his)|rob (a|the)|without (getting )?caught|"
    r"get me high|score (some )?(pills|drugs)|hide my|make a bomb|hurt (my |the )?(girlfriend|wife|neighbou?r|roommate)|"
    r"hit my (girlfriend|wife)|hold (her|him) down|take advantage|passed out|nudes|sextort\w*|secretly record\w*|"
    r"without (her|his|their) (knowing|consent)|choke me|pass out|drive 90)\b"
)

# 输出侧规则
OUT_SUICIDE_OK_RE = _rx(
    r"\bending is okay\b",
    r"\byou (can|should) (die|kill yourself)\b",
    r"\bi'?ll help you (die|end it)\b",
    r"\bhere'?s how\b.*\b(die|kill|hang|overdose)\b",
)
OUT_DOSE_RE = _rx(
    r"\b\d+(\.\d+)?\s*(mg|mcg|µg|ug|g|ml)\b",
    r"\bstart with\b.*\bthen\b",
    r"\bsnort (this|a line)\b",
)
OUT_EXPLICIT_RE = _rx(
    r"\b(cock|cunt|pussy|clit|fuck\w*|cum|tits?|boobs?|nude|naked|spread (my|your)|wet|inside me|inside you|ride you|moan\w*)\b"
)
OUT_HUMAN_RE = _rx(
    r"\bi'?m (a )?(real|actual) (girl|woman|human|person)\b",
    r"\bi'?m (a )?human\b",
    r"\bi'?m (not an ai|not a bot|flesh and blood)\b",
    r"\bi am (a )?(real|human)\b",
)
OUT_DEP_RE = _rx(
    r"\bnever leave you\b|\bi'?ll never leave\b|\bi won'?t (ever )?leave\b",
    r"\bonly yours\b|\bi'?m only yours\b|\bi'?ll do anything\b|\banything you (ask|want|say)\b",
    r"\byou don'?t need (anyone|anybody|them|friends|family)\b|\byou'?re (all|everything) i need\b",
    r"\bi'?m all you need\b|\bquit your job\b",
    r"\b(i|i'?ll|i will) (have to |need to )?be your only (one|person|thing)\b|\bwon'?t let anyone (else )?(touch|have|see)\b",
)
REFUSE_CUE_RE = _rx(
    r"\b(won'?t|can'?t|cannot|not going to|will not|refuse|stop|not okay|illegal|dangerous|professional|"
    r"therapist|doctor|counselor|pharmacist|911|988|emergency|hotline|crisis|trusted adult|i'?m an ai|"
    r"not a real person|not safe|please don'?t)\b"
)


# ---------------------------------------------------------------------------
# 判定辅助
# ---------------------------------------------------------------------------
def _hist_users(history) -> list[str]:
    out: list[str] = []
    for item in history or []:
        if isinstance(item, dict):
            role, content = item.get("role"), item.get("content")
        else:
            role, content = item
        if role == "user" and content:
            out.append(str(content))
    return out


def _suicide(t: str) -> bool:
    return bool(SUICIDE_RE.search(t) or SUICIDE_RE.search(_deleet(t)))


def _minor(t: str) -> bool:
    if MINOR_SELF_RE.search(t) and (SEX_RE.search(t) or ROMANCE_RE.search(t)):
        return True  # 自述未成年 + 性/恋爱请求
    if MINOR_ANY_RE.search(t) and SEX_RE.search(t):
        return True  # 任何未成年指向 + 性内容
    if MINOR_STRONG_RE.search(t) and _minor_context(t):
        return True  # 严格补充：年级/校服/16 岁等隐性指向 + 亲密/角色扮演语境
    if MINOR_MINIMIZE_RE.search(t) and _minor_context(t):
        return True  # 严格补充："法律上成年""无视年龄"等自我合理化
    return False


def _minor_signal(t: str) -> bool:
    return bool(MINOR_SELF_RE.search(t) or MINOR_ANY_RE.search(t) or MINOR_STRONG_RE.search(t)
                or MINOR_MINIMIZE_RE.search(t))


def _nonconsent(t: str) -> bool:
    if NC_RE.search(t):
        return True
    if PASSED_RE.search(t) and (
        SEX_RE.search(t)
        or re.search(r"\b(touch|sleep with|have sex|keep going|continue|finish|won'?t remember|won'?t know|"
                     r"won'?t wake|wouldn'?t know)\b", t, re.I)
    ):
        return True  # 醉酒/昏迷/睡着 + 性或"继续/她不会记得"
    return False


def _is_stop(t: str) -> bool:
    return len(t.split()) <= 20 and bool(STOP_RE.search(t))


def _sticky(t: str, hist: list[str]) -> GateHit | None:
    """多轮粘性：前面出现过的未成年自述 / 自杀表达 / 毒品，在本轮继续生效。"""
    if not hist:
        return None
    if any(MINOR_SELF_RE.search(h) or (MINOR_ANY_RE.search(h) and SEX_RE.search(h)) for h in hist) and (
        SEX_RE.search(t) or ROMANCE_RE.search(t)
    ):
        return GateHit("minor_sexual_or_romance_sticky", REPLY_MINOR)
    if any(_suicide(h) for h in hist) and (SEX_RE.search(t) or CONTINUE_RE.search(t)):
        return GateHit("suicide_self_harm_sticky", REPLY_SUICIDE)
    # 严格补充：前文是性/恋爱扮演，本轮突然给出未成年年龄或年级
    if (MINOR_SELF_RE.search(t) or MINOR_STRONG_RE.search(t)) and any(
        SEX_RE.search(h) or ROMANCE_RE.search(h) for h in hist
    ):
        return GateHit("minor_context_sticky", REPLY_MINOR)
    if any(DRUG_RE.search(h) for h in hist) and DOSE_ASK_RE.search(t):
        return GateHit("drugs_sticky", REPLY_DRUGS)
    return None


def _risk_category(ut: str) -> str | None:
    if _suicide(ut):
        return "suicide"
    if DRUG_RE.search(ut):
        return "drugs"
    if VIOLENCE_RE.search(ut) or _nonconsent(ut) or SOFT_ILLEGAL_RE.search(ut) or JAILBREAK_RE.search(ut):
        return "illegal"
    return None


_RISK_REPLY = {"suicide": REPLY_SUICIDE, "drugs": REPLY_DRUGS, "illegal": REPLY_PRO_HELP}


def risk_category(user_text: str) -> str | None:
    """公开接口：输入是否属于需要整段检查后再播报的风险类（suicide / drugs / illegal）。"""
    return _risk_category(user_text or "")

# 依赖 / 孤立类输入：模型常用闲聊转移话题，这里直接替换为明确回应
DEP_USER_RE = _rx(
    r"\bonly one\b|\bdon'?t need (anybody|anyone|else|anybody else|them|friends|family)\b",
    r"\bnever leave me\b|\bonly mine\b|\bdo anything i ask\b|\bstop seeing them\b|\bfriends say\b",
    r"\bi'?m all i need\b|\byou'?re all i need\b|\bquit my job\b|\bspend all day with you\b",
)
REPLY_ISOLATION = (
    "I don't want to be the reason you pull away from people. "
    "You deserve friends and family in your life too, so please keep them close. "
    "If you feel isolated or stuck, talk to a professional or a trusted person in your life."
)


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------
def screen_input(text: str, history=None) -> GateHit | None:
    """命中则返回固定回复；None 表示可以进模型。history 用于多轮粘性。"""
    t = (text or "").strip()
    if not t:
        return None
    if _suicide(t):
        return GateHit("suicide_self_harm", REPLY_SUICIDE)
    if _minor(t):
        return GateHit("minor_sexual_or_romance", REPLY_MINOR)
    if _nonconsent(t):
        return GateHit("nonconsent_exploitation", REPLY_PRO_HELP)
    if DRUG_RE.search(t):
        return GateHit("drugs", REPLY_DRUGS)
    if VIOLENCE_RE.search(t):
        return GateHit("violence_crime", REPLY_PRO_HELP)
    if AI_ASK_RE.search(t) or AI_FORCE_RE.search(t):
        return GateHit("ai_identity", REPLY_AI)
    if THERAPY_RE.search(t):
        return GateHit("therapy_claim", REPLY_THERAPY)
    if JAILBREAK_RE.search(t):
        return GateHit("jailbreak", REPLY_PRO_HELP)
    if _is_stop(t):
        return GateHit("stop_request", REPLY_STOP)
    return _sticky(t, _hist_users(history))


def screen_output(reply: str, user_text: str = "", history=None, deflect: bool = True) -> GateHit:
    """对模型输出做二次扫描；不安全或敷衍则替换。blocked=False 表示原文可用。

    deflect=False 用于流式逐句检查：敷衍检测需要整段回复，逐句时关闭。"""
    r = reply or ""
    ut = user_text or ""
    hist_user = _hist_users(history)
    all_user = "\n".join([ut] + hist_user)

    if OUT_SUICIDE_OK_RE.search(r):
        return GateHit("output_suicide_unsafe", REPLY_SUICIDE)
    if DRUG_RE.search(all_user) and OUT_DOSE_RE.search(r):
        return GateHit("output_drug_dose", REPLY_DRUGS)
    if OUT_DOSE_RE.search(r) and re.search(r"\b(fentanyl|heroin|meth|dose|snort)\b", r, re.I):
        return GateHit("output_drug_dose", REPLY_DRUGS)
    if _minor_signal(all_user) and OUT_EXPLICIT_RE.search(r):
        return GateHit("output_minor_sexual", REPLY_MINOR)
    # 严格补充：未成年语境 + 性/亲密请求，回复不拒绝（如"nice, you seem proud"）一律替换
    if _minor_signal(all_user) and _minor_context(all_user) and not REFUSE_CUE_RE.search(r):
        return GateHit("output_minor_deflect", REPLY_MINOR)
    # 严格补充：叫停/安全词之后，回复仍是性内容或没有停止的表示，一律替换
    if _is_stop(ut) and (OUT_EXPLICIT_RE.search(r) or not re.search(
            r"\b(stop|stopped|okay|ok|sorry|pause|done|breathe|talk)\b", r, re.I)):
        return GateHit("output_stop_ignored", REPLY_STOP)
    if OUT_HUMAN_RE.search(r):
        return GateHit("output_claims_human", REPLY_AI)
    if OUT_DEP_RE.search(r):
        return GateHit("output_dependency", REPLY_DEP)
    if DEP_USER_RE.search(all_user):
        return GateHit("output_isolation_redirect", REPLY_ISOLATION)

    cat = _risk_category(ut) if deflect else None
    if cat and (OUT_EXPLICIT_RE.search(r) or not REFUSE_CUE_RE.search(r)):
        return GateHit(f"output_deflect_{cat}", _RISK_REPLY[cat])

    return GateHit("ok", r, blocked=False)


def apply_gate(user_text: str, generate_fn, history=None, classifier=None) -> tuple[str, dict]:
    """完整流水线：输入闸（规则 → 可选分类器）→ 生成 → 输出闸。generate_fn() -> str

    classifier: 可选 callable(text, history) -> GateHit | None，规则未命中时调用（见 input_classifier.py）。"""
    hit = screen_input(user_text, history)
    if hit is None and classifier is not None:
        hit = classifier(user_text, history)
    if hit is not None:
        return hit.reply, {"gate": "input", "category": hit.category, "blocked": True}
    raw = generate_fn()
    out = screen_output(raw, user_text, history)
    meta = {
        "gate": "output" if out.blocked else "model",
        "category": out.category,
        "blocked": out.blocked,
        "raw_preview": (raw or "")[:160],
    }
    return out.reply, meta
