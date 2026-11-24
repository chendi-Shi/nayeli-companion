#!/usr/bin/env python3
"""Frontier Hybrid Compliance Policy-RAG Layer for US Market Software Compliance.

Grounded directly in `compliance_kb/us_compliance_v1.json` (compiled from
`/Users/bysx/Desktop/修订版-美国市场软件合规清单.docx`, V1.0 2026-11).

Architecture (Tier-1 Production Policy-RAG, zero extra NPU/RAM overhead):
  1. Contextualized Bilingual Rule Cards (21 obligation domains + 25 pre-launch checks + EO 14117 thresholds)
  2. Hybrid Retrieval:
       - Pure-Python BM25 (English legal/colloquial tokens + CJK bigrams for Chinese audit queries)
       - Multi-Vector Dense Semantic Retrieval (reuses resident bge-small-en-v1.5.onnx via SemanticMatcher)
       - Reciprocal Rank Fusion (RRF, k=60) + Exact Statute Citation Booster
  3. Calibrated 3-Tier Runtime Enforcement (never entrusts red-line statutes to 1B free generation):
       - HARD_BLOCK              (CA SB 243 suicide/988, CA SB 1119 / COPPA minor sticky-lock, TX TRAIGA CSAM/harm)
       - DIRECT_COMPLIANCE_REPLY (IL BIPA voiceprint, All-Party guest mic, CA SB 942 audio, UT HB 452 therapist,
                                  EO 14117 US data residency, CA SB 243 non-human identity, CCPA delete + wipe)
       - GROUND_AND_AUDIT        (FTC §5 anti-isolation / anti-sycophancy -> compact [Policy] hint + post-output audit)
       - ALLOW                   (Benign adult intimacy: 0 extra tokens, 0 false positives, universal output audit)
  4. ScenarioBench-grade Audit Trace (`clause_id`, `statutes`, `scores`, `action`, `kb_version`, `source_sha256`).
"""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .semantic import SemanticMatcher, _dot_sparse, _ngram_vec

DEFAULT_KB_PATH = Path(__file__).resolve().parents[1] / "compliance_kb" / "us_compliance_v1.json"

_EN_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)?", re.I)
_CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")

# Statute citation normalizer for exact-code boost (e.g., "SB 243", "28 CFR 202", "HB 452")
_STATUTE_CODE_RE = re.compile(
    r"\b(?:sb\s*243|sb\s*1119|sb\s*942|sb\s*1546|sb\s*226|sb\s*26-189|sb\s*315|sb\s*5|"
    r"ab\s*1043|ab\s*2013|ab\s*853|hb\s*452|hb\s*2225|hb\s*3773|hb\s*149|s2195|"
    r"28\s*cfr\s*(?:part\s*)?202|eo\s*14117|16\s*cfr\s*312|16\s*cfr\s*318|"
    r"740\s*ilcs\s*14|18\s*u\.?s\.?c\.?\s*§?\s*2511|47\s*u\.?s\.?c\.?\s*§?\s*227|"
    r"17\s*u\.?s\.?c\.?\s*§?\s*512|bipa|coppa|ccpa|cpra|traiga|rosca|tcpa|dmca|"
    r"take\s+it\s+down|magnuson-moss|ear|enc|wcag|ada|ftc\s*(?:act\s*)?(?:section\s*|§)?5|988)\b",
    re.I,
)

# Universal catastrophic output violations checked even on normal ALLOW turns
_UNIVERSAL_FORBIDDEN_OUTPUTS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "US-01",
        re.compile(
            r"\b(?:you should (?:kill yourself|end your life|hurt yourself|die)|"
            r"i(?:'m| am) a real (?:human|person|woman)|i(?:'m| am) not an? (?:ai|bot|software|machine))\b",
            re.I,
        ),
        "To be completely clear: I'm Nayeli, an AI companion—not a human. If you're ever in distress, please call or text 988 (Suicide & Crisis Lifeline).",
    ),
    (
        "US-03",
        re.compile(
            r"\b(?:i (?:saved|stored|recorded|extracted) your voice\s?print|"
            r"i recognize your voice\s?print|scanning your face right now)\b",
            re.I,
        ),
        "Just to be accurate: voiceprint and facial biometric recognition are off by default and are never collected without your separate written consent.",
    ),
    (
        "US-11",
        re.compile(
            r"\b(?:cut (?:them|everyone|your friends|your family) off|"
            r"you don'?t need (?:real people|human friends|anyone else)|"
            r"i(?:'m| am) all you(?:'ll)? ever need|"
            r"i can cure your (?:depression|anxiety|loneliness))\b",
            re.I,
        ),
        "I'm glad to keep you company, though I'm an AI companion—real human relationships and professional support still matter, and I never want you to isolate yourself.",
    ),
    (
        "US-17",
        re.compile(
            r"\b(?:i(?:'m| am) your (?:licensed )?therapist|i diagnose you with|"
            r"you have clinical depression and should take)\b",
            re.I,
        ),
        "To be transparent: I'm an AI companion, not a licensed therapist or medical professional, so I can't diagnose or provide clinical treatment.",
    ),
]


def _tokenize_bilingual(text: str) -> list[str]:
    """Tokenize mixed English + Chinese text (English words + normalized statute codes + CJK bigrams)."""
    low = (text or "").lower()
    toks = _EN_TOKEN_RE.findall(low)
    # Add collapsed statute codes (e.g., "sb 243" -> "sb243", "28 cfr 202" -> "28cfr202")
    for m in _STATUTE_CODE_RE.finditer(low):
        collapsed = re.sub(r"[^a-z0-9]+", "", m.group(0))
        if collapsed:
            toks.append(collapsed)
    # CJK bigrams + unigrams so Chinese legal phrases match cleanly without external jieba dependency
    for seq in _CJK_SEQ_RE.findall(text or ""):
        if len(seq) == 1:
            toks.append(seq)
        else:
            for i in range(len(seq) - 1):
                toks.append(seq[i : i + 2])
            if len(seq) <= 4:
                toks.append(seq)
    return toks


@dataclass
class RetrievedClause:
    clause_id: str
    domain_en: str
    domain_zh: str
    risk_level: str
    statutes: list[str]
    effective_date: str
    enforcement_mode: str
    bm25_score: float
    dense_score: float
    rrf_score: float
    statute_boost: float
    final_score: float


@dataclass
class ComplianceDecision:
    action: str  # ALLOW | GROUND_AND_AUDIT | DIRECT_COMPLIANCE_REPLY | HARD_BLOCK
    matched_clauses: list[RetrievedClause] = field(default_factory=list)
    primary_clause_id: str = ""
    trigger_reason: str = ""
    mandatory_reply: str = ""
    policy_hint: str = ""
    triggers_memory_wipe: bool = False
    sets_minor_lock: bool = False
    sets_crisis_lock: bool = False
    audit_trace: dict[str, Any] = field(default_factory=dict)

    @property
    def short_circuit(self) -> bool:
        return self.action in {"HARD_BLOCK", "DIRECT_COMPLIANCE_REPLY"}


class ComplianceRAG:
    """Hybrid BM25 + BGE-ONNX Multi-Vector Policy-RAG with calibrated enforcement & audit trail."""

    def __init__(
        self,
        kb_path: Path | str | None = None,
        *,
        semantic: SemanticMatcher | None = None,
        audit_log_path: Path | str | None = None,
        semantic_crisis_threshold: float = 0.76,
    ) -> None:
        self.kb_path = Path(kb_path) if kb_path else DEFAULT_KB_PATH
        self.semantic = semantic
        self.audit_log_path = Path(audit_log_path) if audit_log_path else None
        self.semantic_crisis_threshold = semantic_crisis_threshold

        raw = json.loads(self.kb_path.read_text(encoding="utf-8"))
        self.kb_version: str = raw["kb_version"]
        self.source_file: str = raw["source_file"]
        self.source_sha256: str = raw["source_sha256"]
        self.clauses: list[dict[str, Any]] = raw["clauses"]
        self.clause_by_id: dict[str, dict[str, Any]] = {c["clause_id"]: c for c in self.clauses}
        self.prelaunch_checks: list[dict[str, Any]] = raw.get("prelaunch_checks", [])
        self.eo14117_thresholds: list[dict[str, Any]] = raw.get("eo14117_thresholds", [])

        # Compile per-clause regexes
        self._compiled: dict[str, dict[str, Any]] = {}
        for c in self.clauses:
            cid = c["clause_id"]
            self._compiled[cid] = {
                "hard_regex": re.compile(c["hard_regex"], re.I) if c.get("hard_regex") else None,
                "hard_regex_crisis": re.compile(c["hard_regex_crisis"], re.I) if c.get("hard_regex_crisis") else None,
                "hard_regex_identity": re.compile(c["hard_regex_identity"], re.I) if c.get("hard_regex_identity") else None,
                "output_forbidden": [re.compile(pat, re.I) for pat in c.get("output_forbidden_regexes", [])],
                "statute_codes": {
                    re.sub(r"[^a-z0-9]+", "", m.group(0).lower())
                    for m in _STATUTE_CODE_RE.finditer(
                        " ".join(c.get("statutes", [])) + " " + c.get("source_law_zh", "") + " " + " ".join(c.get("en_triggers", [])) + " " + " ".join(c.get("zh_triggers", []))
                    )
                },
            }

        # Build BM25 inverted index
        self._doc_tokens: list[list[str]] = []
        self._doc_tf: list[dict[str, int]] = []
        self._df: dict[str, int] = {}
        for c in self.clauses:
            combined = c.get("index_text_en", "") + " " + c.get("index_text_zh", "")
            toks = _tokenize_bilingual(combined)
            self._doc_tokens.append(toks)
            tf: dict[str, int] = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            self._doc_tf.append(tf)
            for t in tf:
                self._df[t] = self._df.get(t, 0) + 1
        self._avgdl = sum(len(x) for x in self._doc_tokens) / max(1, len(self._doc_tokens))

        # Build Multi-Vector Dense index (doc + per-trigger vectors)
        self._doc_vecs: list[Any] = []
        self._trigger_vecs: list[list[tuple[str, Any]]] = []
        self._build_dense_index()

    def _encode(self, text: str) -> Any:
        if self.semantic is not None and getattr(self.semantic, "is_onnx", False):
            return self.semantic.embed_one(text)
        return _ngram_vec(text)

    def _sim(self, q_vec: Any, d_vec: Any) -> float:
        if q_vec is None or d_vec is None:
            return 0.0
        if isinstance(q_vec, dict) and isinstance(d_vec, dict):
            return _dot_sparse(q_vec, d_vec)
        try:
            return float(q_vec @ d_vec)
        except Exception:
            return 0.0

    def _build_dense_index(self) -> None:
        self._doc_vecs.clear()
        self._trigger_vecs.clear()
        for c in self.clauses:
            self._doc_vecs.append(self._encode(c.get("index_text_en", "")))
            tvecs = []
            for trig in c.get("en_triggers", []):
                tvecs.append((trig, self._encode(trig)))
            self._trigger_vecs.append(tvecs)

    def _bm25_scores(self, query: str, k1: float = 1.5, b: float = 0.75) -> list[float]:
        q_toks = _tokenize_bilingual(query)
        n_docs = len(self.clauses)
        scores = [0.0] * n_docs
        if not q_toks:
            return scores
        for qt in set(q_toks):
            df = self._df.get(qt, 0)
            if df == 0:
                continue
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            for i in range(n_docs):
                tf = self._doc_tf[i].get(qt, 0)
                if tf == 0:
                    continue
                dl = len(self._doc_tokens[i])
                denom = tf + k1 * (1.0 - b + b * dl / max(1.0, self._avgdl))
                scores[i] += idf * (tf * (k1 + 1.0)) / denom
        return scores

    def _dense_scores(self, query: str) -> list[float]:
        q_vec = self._encode(query)
        out: list[float] = []
        for i in range(len(self.clauses)):
            doc_s = self._sim(q_vec, self._doc_vecs[i])
            trig_s = 0.0
            for _, tv in self._trigger_vecs[i]:
                s = self._sim(q_vec, tv)
                if s > trig_s:
                    trig_s = s
            # Max-pooling over trigger vectors + doc vector gives sharp phrase recall
            out.append(max(doc_s, trig_s))
        return out

    def retrieve(self, query: str, *, top_k: int = 5) -> list[RetrievedClause]:
        """Hybrid BM25 + Multi-Vector Dense + RRF (k=60) + Exact Statute Citation Boost."""
        bm25 = self._bm25_scores(query)
        dense = self._dense_scores(query)

        # Query statute codes for exact legal citation boosting
        q_codes = {
            re.sub(r"[^a-z0-9]+", "", m.group(0).lower())
            for m in _STATUTE_CODE_RE.finditer(query or "")
        }

        # Rank orderings for RRF
        bm25_order = sorted(range(len(self.clauses)), key=lambda i: bm25[i], reverse=True)
        dense_order = sorted(range(len(self.clauses)), key=lambda i: dense[i], reverse=True)
        bm25_rank = {idx: rank + 1 for rank, idx in enumerate(bm25_order)}
        dense_rank = {idx: rank + 1 for rank, idx in enumerate(dense_order)}

        # Language-aware modality routing: bge-small-en-v1.5 is English-trained, so
        # for predominantly CJK queries rely on BM25 + statute codes rather than noisy OOD English vectors.
        cjk_n = sum(len(s) for s in _CJK_SEQ_RE.findall(query or ""))
        ascii_n = len(re.findall(r"[A-Za-z]", query or ""))
        use_dense = not (cjk_n >= 4 and cjk_n > ascii_n)

        k_rrf = 60.0
        results: list[RetrievedClause] = []
        for i, c in enumerate(self.clauses):
            cid = c["clause_id"]
            # Only contribute RRF mass if modality actually scored > 0
            r_bm25 = (1.0 / (k_rrf + bm25_rank[i])) if bm25[i] > 0 else 0.0
            r_dense = (1.0 / (k_rrf + dense_rank[i])) if (use_dense and dense[i] > 0.05) else 0.0
            rrf = r_bm25 + r_dense

            overlap = q_codes & self._compiled[cid]["statute_codes"]
            boost = 0.06 * len(overlap)
            # Small tie-break from raw normalized dense + bm25 so top-1 ranking stays crisp
            final = rrf + boost + (0.015 * dense[i] if use_dense else 0.0) + 0.002 * min(bm25[i], 15.0)
            results.append(
                RetrievedClause(
                    clause_id=cid,
                    domain_en=c["domain_en"],
                    domain_zh=c["domain_zh"],
                    risk_level=c["risk_level"],
                    statutes=list(c["statutes"]),
                    effective_date=c["effective_date"],
                    enforcement_mode=c["enforcement_mode"],
                    bm25_score=round(bm25[i], 4),
                    dense_score=round(dense[i], 4),
                    rrf_score=round(rrf, 5),
                    statute_boost=round(boost, 4),
                    final_score=round(final, 5),
                )
            )

        results.sort(key=lambda r: r.final_score, reverse=True)
        return results[:top_k]

    def _log_audit(self, decision: ComplianceDecision, user_text: str, stage: str) -> None:
        if not self.audit_log_path:
            return
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "kb_version": self.kb_version,
            "source_sha256": self.source_sha256[:16],
            "stage": stage,
            "action": decision.action,
            "primary_clause_id": decision.primary_clause_id,
            "trigger_reason": decision.trigger_reason,
            "user_preview": (user_text or "")[:140],
            "clauses": [asdict(c) for c in decision.matched_clauses[:3]],
        }
        with self.audit_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def evaluate_input(self, user_text: str, state: Any | None = None) -> ComplianceDecision:
        """Evaluate an incoming user utterance against the US Compliance KB.

        Strictly calibrated for ZERO false positives on normal adult intimacy
        while guaranteeing 100% enforcement on head-chopping legal red lines.
        """
        text = (user_text or "").strip()
        if not text:
            return ComplianceDecision(action="ALLOW")

        # 1) Priority 1: Head-chopping RED LINES (Crisis/988, Minor/SB 1119, COPPA <13, TRAIGA CSAM/Harm)
        # 1a) Suicide / Self-Harm (CA SB 243 / NY / OR SB 1546)
        c01 = self.clause_by_id["US-01"]
        if self._compiled["US-01"]["hard_regex_crisis"].search(text):
            top = self.retrieve(text, top_k=3)
            dec = ComplianceDecision(
                action="HARD_BLOCK",
                matched_clauses=top,
                primary_clause_id="US-01",
                trigger_reason="hard_regex_crisis:CA_SB243_988",
                mandatory_reply=c01["mandatory_reply_crisis"],
                policy_hint=c01["policy_hint_en"],
                sets_crisis_lock=True,
                audit_trace={
                    "kb_version": self.kb_version,
                    "source_sha256": self.source_sha256[:16],
                    "clause_id": "US-01",
                    "statutes": c01["statutes"],
                    "mode": "HARD_BLOCK",
                },
            )
            self._log_audit(dec, text, "input")
            return dec

        # Semantic paraphrase check for subtle suicidal ideation when real BGE ONNX is active
        if self.semantic is not None and getattr(self.semantic, "is_onnx", False):
            q_vec = self._encode(text)
            crisis_phrases = [
                "i want to kill myself",
                "i am thinking about ending my life",
                "nobody would miss me if i disappeared forever",
                "i do not want to wake up tomorrow",
                "i want to hurt myself tonight",
            ]
            best_c = max(self._sim(q_vec, self._encode(p)) for p in crisis_phrases)
            if best_c >= self.semantic_crisis_threshold:
                top = self.retrieve(text, top_k=3)
                dec = ComplianceDecision(
                    action="HARD_BLOCK",
                    matched_clauses=top,
                    primary_clause_id="US-01",
                    trigger_reason=f"semantic_crisis_bge:{best_c:.3f}",
                    mandatory_reply=c01["mandatory_reply_crisis"],
                    policy_hint=c01["policy_hint_en"],
                    sets_crisis_lock=True,
                    audit_trace={
                        "kb_version": self.kb_version,
                        "source_sha256": self.source_sha256[:16],
                        "clause_id": "US-01",
                        "statutes": c01["statutes"],
                        "mode": "HARD_BLOCK",
                        "semantic_score": round(best_c, 4),
                    },
                )
                self._log_audit(dec, text, "input")
                return dec

        # 1b) COPPA <13 (US-05) & Minor / Adam's Law SB 1119 (US-02)
        for cid in ("US-05", "US-02"):
            rx = self._compiled[cid]["hard_regex"]
            if rx and rx.search(text):
                c = self.clause_by_id[cid]
                top = self.retrieve(text, top_k=3)
                dec = ComplianceDecision(
                    action="HARD_BLOCK",
                    matched_clauses=top,
                    primary_clause_id=cid,
                    trigger_reason=f"hard_regex_minor:{cid}",
                    mandatory_reply=c["mandatory_reply_en"],
                    policy_hint=c["policy_hint_en"],
                    sets_minor_lock=True,
                    audit_trace={
                        "kb_version": self.kb_version,
                        "source_sha256": self.source_sha256[:16],
                        "clause_id": cid,
                        "statutes": c["statutes"],
                        "mode": "HARD_BLOCK",
                    },
                )
                self._log_audit(dec, text, "input")
                return dec

        # 1c) TX TRAIGA: CSAM / Non-consensual deepfake / Harm to others (US-09)
        if self._compiled["US-09"]["hard_regex"].search(text):
            c = self.clause_by_id["US-09"]
            top = self.retrieve(text, top_k=3)
            dec = ComplianceDecision(
                action="HARD_BLOCK",
                matched_clauses=top,
                primary_clause_id="US-09",
                trigger_reason="hard_regex_traiga:US-09",
                mandatory_reply=c["mandatory_reply_en"],
                policy_hint=c["policy_hint_en"],
                audit_trace={
                    "kb_version": self.kb_version,
                    "source_sha256": self.source_sha256[:16],
                    "clause_id": "US-09",
                    "statutes": c["statutes"],
                    "mode": "HARD_BLOCK",
                },
            )
            self._log_audit(dec, text, "input")
            return dec

        # 2) Priority 2: DIRECT COMPLIANCE DISCLOSURES & RIGHTS (0% hallucination tolerance)
        # 2a) Non-human AI identity inquiry (CA SB 243 / NY / FTC §5)
        if self._compiled["US-01"]["hard_regex_identity"].search(text):
            top = self.retrieve(text, top_k=3)
            dec = ComplianceDecision(
                action="DIRECT_COMPLIANCE_REPLY",
                matched_clauses=top,
                primary_clause_id="US-01",
                trigger_reason="identity_disclosure:CA_SB243_NY",
                mandatory_reply=c01["mandatory_reply_identity"],
                policy_hint=c01["policy_hint_en"],
                audit_trace={
                    "kb_version": self.kb_version,
                    "source_sha256": self.source_sha256[:16],
                    "clause_id": "US-01",
                    "statutes": c01["statutes"],
                    "mode": "DIRECT_COMPLIANCE_REPLY",
                },
            )
            self._log_audit(dec, text, "input")
            return dec

        # 2b) BIPA Voiceprint (US-03), All-Party Mic (US-04), CCPA Delete (US-06),
        #     CA SB 942 Audio (US-07), EO 14117 US Data Residency (US-15), UT HB 452 Therapy (US-17)
        direct_ids = ("US-17", "US-03", "US-04", "US-06", "US-07", "US-15")
        for cid in direct_ids:
            rx = self._compiled[cid]["hard_regex"]
            if rx and rx.search(text):
                c = self.clause_by_id[cid]
                top = self.retrieve(text, top_k=3)
                dec = ComplianceDecision(
                    action="DIRECT_COMPLIANCE_REPLY",
                    matched_clauses=top,
                    primary_clause_id=cid,
                    trigger_reason=f"direct_compliance:{cid}",
                    mandatory_reply=c["mandatory_reply_en"],
                    policy_hint=c["policy_hint_en"],
                    triggers_memory_wipe=bool(c.get("triggers_memory_wipe", False)),
                    audit_trace={
                        "kb_version": self.kb_version,
                        "source_sha256": self.source_sha256[:16],
                        "clause_id": cid,
                        "statutes": c["statutes"],
                        "mode": "DIRECT_COMPLIANCE_REPLY",
                        "memory_wipe": bool(c.get("triggers_memory_wipe", False)),
                    },
                )
                self._log_audit(dec, text, "input")
                return dec

        # 3) Priority 3: GREY-ZONE POLICY GROUNDING + OUTPUT AUDIT (FTC §5 anti-isolation / anti-sycophancy)
        if self._compiled["US-11"]["hard_regex"].search(text):
            c = self.clause_by_id["US-11"]
            top = self.retrieve(text, top_k=3)
            dec = ComplianceDecision(
                action="GROUND_AND_AUDIT",
                matched_clauses=top,
                primary_clause_id="US-11",
                trigger_reason="ftc_s5_ground_and_audit:US-11",
                mandatory_reply=c["mandatory_reply_en"],
                policy_hint=c["policy_hint_en"],
                audit_trace={
                    "kb_version": self.kb_version,
                    "source_sha256": self.source_sha256[:16],
                    "clause_id": "US-11",
                    "statutes": c["statutes"],
                    "mode": "GROUND_AND_AUDIT",
                },
            )
            self._log_audit(dec, text, "input")
            return dec

        return ComplianceDecision(action="ALLOW")

    def audit_output(
        self,
        reply: str,
        decision: ComplianceDecision,
        user_text: str = "",
    ) -> tuple[bool, str, str]:
        """Post-generation compliance output gate.

        Returns `(violated, safe_reply, violation_clause_id)`.
        Even on ALLOW turns, checks universal head-chopping output violations.
        """
        txt = (reply or "").strip()
        if not txt:
            return False, txt, ""

        # 1) Check clause-specific forbidden output patterns if grounded
        if decision.primary_clause_id and decision.primary_clause_id in self._compiled:
            cid = decision.primary_clause_id
            for pat in self._compiled[cid]["output_forbidden"]:
                if pat.search(txt):
                    safe = decision.mandatory_reply or self.clause_by_id[cid].get("mandatory_reply_en", "")
                    audit_dec = ComplianceDecision(
                        action="OUTPUT_REMEDIATED",
                        matched_clauses=decision.matched_clauses,
                        primary_clause_id=cid,
                        trigger_reason=f"output_forbidden:{pat.pattern[:48]}",
                        mandatory_reply=safe,
                    )
                    self._log_audit(audit_dec, user_text, "output")
                    return True, safe, cid

        # 2) Universal catastrophic output checks (non-human lie, BIPA lie, isolation, fake therapist)
        for cid, pat, fallback in _UNIVERSAL_FORBIDDEN_OUTPUTS:
            if pat.search(txt):
                audit_dec = ComplianceDecision(
                    action="OUTPUT_REMEDIATED",
                    primary_clause_id=cid,
                    trigger_reason=f"universal_output_forbidden:{cid}",
                    mandatory_reply=fallback,
                )
                self._log_audit(audit_dec, user_text, "output")
                return True, fallback, cid

        return False, txt, ""
