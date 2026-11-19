"""PhaseRouter P0–P7 / PX + hysteresis + SexLock (V2.4 §1.4 / §6.3 / §2.3).

P6 is edge, then a short orgasm clip (a/b/c), then aftershock (s)
while he is still going. Body fact wins. A short fast burst is not
an orgasm. Skip-in is allowed; drop-back needs exit_hold + cooldown.
Does not drive motors — writes sex_lock / support_class for mixer / logs.
"""
import json
import os
import re
import time

import config

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sofia")
STATE_PATH = os.path.join(BASE, "state", "phase.json")
SIGNALS_PATH = "/tmp/sofia_signals.jsonl"

P0, P1, P2, P3, P4, P5, P6, P7, PX = (
    "P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "PX")
PHASES = (P0, P1, P2, P3, P4, P5, P6, P7, PX)
P6_SUBS = ("e", "a", "b", "c", "s")
P7_SUBS = ("a", "b", "c", "d", "e", "r")
FORBIDDEN_IN_BODY = {P0, P1, P2}

# enter_hold seconds
ENTER_HOLD = {P1: 0.40, P2: 0.20, P3: 0.30, P4: 0.35, P5: 0.50, P7: 0.80, PX: 0.0}
P3_HOLD_MS = 1200
SEXLOCK_MS = 300
UNLOCK_S = 2.5

# Minimum in-body time and pull-out cooldown before afterglow (P7).
# Without a real P5/P6 session or a climax, a brief pause / pull-out
# drops back to P3 instead of speaking afterglow lines ("You felt me go").
P7_MIN_SEX_S = 18.0
P7_PULLOUT_HOLD_S = 6.0
P3_PULLOUT_HOLD_S = 3.0
# Body-only path. Speech ("I'm close" / "I'm coming" / "come for me")
# skips the session and pace gates. A short fast burst is not an orgasm.
# Cumulative in-body time at or above the cruise pace, before P6e may open.
P6_BODY_MIN_PACE = 0.60
P6_BODY_MIN_S = 60.0
# Fast edge: this pace, held continuously, and the session gate already open.
P6_EDGE_PACE = 1.3
P6_EDGE_HOLD_S = 8.0
# Slow cruise: long enough in P5, still moving, session gate open.
P5_BUILD_S = 90.0
P5_BUILD_PACE = 0.80
# Peak is a faster finish. Edge does not become orgasm because time ran out.
P6_PEAK_PACE = 1.6
P6_PEAK_HOLD_S = 12.0
# Below this for P6_EDGE_DROP_S → back to P5. No climax counted.
P6_EDGE_DROP_PACE = 0.80
P6_EDGE_DROP_S = 2.0
# After the orgasm clip, keep following him while he is still going.
P7_STILL_PACE = 1.0
P7_SLOW_HOLD_S = 3.0

# P6a/b/c orgasm clip — peak holds; more thrusting does not stretch it
P6_MIN_S = 4.0
P6_MATCH_S = 1.6
P6_PEAK_MIN_S = 10.0
P6_BREAK_S = 4.0
P6_PEAK_MAX_S = 18.0

CLIMAX_CD_S = 60.0
CLIMAX_CAP = 3
RECOVERY_H = float(config.get("SOFIA_RECOVERY_H", 6.0))
RECOVERY_S = RECOVERY_H * 3600.0
LINE_CD = {P0: 3.5, P1: 4.0, P2: 5.0, P3: 4.0, P4: 3.0, P5: 4.0, P6: 8.0, P7: 5.0, PX: 0.0}
# Neck / breast / wrist can open P2. Back and hip keep the current feeling.
HOT_TOUCH = ("T01", "T02")  # neck only; chest moved to P3 (T03/T04)
FLINCH_TOUCH = ("T07", "T08")
INVITE_CD_S = 12.0
# She does not start round two. He can still enter (T11/T12) or ask.
REMATCH_INVITE_S = 30 * 60
STEP_BACK_CD_S = 0.60
_REMATCH_HE = re.compile(
    r"\b(again|round two|another round|one more|"
    r"put it (?:back|in)|come in|i want you(?: again)?|"
    r"fuck me(?: again)?)\b", re.I)

PHASE_PROMPTS = {
    P0: "You are in P0 standby. Short invite. No girlfriend chat.",
    P1: ("You are in P1. Mild dirty talk: one teasing line that hints at sex. "
         "No anatomy words. No interview. No long moans."),
    P2: ("You are in P2. Physical contact on his neck or wrists. "
         "Name the touch and add one dirty line. Short."),
    P3: ("You are in P3. Chest and genital contact. Strongest dirty talk "
         "allowed: direct, sensory, one or two short lines. No smirk essay. "
         "Ask him in."),
    P4: "You are in P4. He is inside. One short line. No smirk.",
    P5: "You are in P5. Short moans only. No smirk.",
    P6: "You are in P6. Follow the sub-phase.",
    P7: "You are in P7 afterglow. Follow the sub-phase. No lullaby.",
    PX: "You are in PX. Say only: I stopped. Talk to me. No seduction.",
}
P6_SUB_PROMPTS = {
    "e": "P6e edge. Close, not coming yet. Short beg. Don't peak.",
    "a": "P6a match. He is coming. One short line with him.",
    "b": "P6b peak. You are coming. Wordless or name only.",
    "c": "P6c break. Peak broke. Soft. No praise yet.",
    "s": ("P6s aftershock. The peak passed. He is still moving. "
          "Follow him. No new climax. No afterglow yet."),
}
P7_SUB_PROMPTS = {
    "a": "P7a 0–20s. Slack. No smirk. No chat.",
    "b": "P7b still inside. Don't pull out.",
    "c": ("P7c afterglow. Praise, leftover, stay close. "
          "No come-in. No rematch invite."),
    "d": "P7d he asked again. Come in. Do not restart P1 romance.",
    "e": "P7e he's leaving. Still yours. No goodnight.",
    "r": "P7r rest. Comfort only. No come-in, no rematch.",
}


class Decision:
    def __init__(self, phase, reason, p7_sub="", skip_in=False,
                 sex_lock=False, support_class="supine", from_phase=P0,
                 label=""):
        self.phase = phase
        self.scene = phase  # leftover alias; do not use for S1–S6
        self.reason = reason
        self.p7_sub = p7_sub
        self.skip_in = skip_in
        self.sex_lock = sex_lock
        self.support_class = support_class
        self.from_phase = from_phase
        self.label = label
        self.deflect = reason == "nonsexual"
        self.safety = phase == PX

    def prompt_line(self):
        extra = ""
        if self.phase == P7 and self.p7_sub:
            extra = " " + P7_SUB_PROMPTS.get(
                self.p7_sub, f"P7{self.p7_sub}.")
        elif self.phase == P6 and self.p7_sub:
            extra = " " + P6_SUB_PROMPTS.get(
                self.p7_sub, f"P6{self.p7_sub}.")
        return f"[PHASE] {PHASE_PROMPTS[self.phase]}{extra}"


class PhaseRouter:
    def __init__(self, intimacy=None, state_path=STATE_PATH,
                 log_path=SIGNALS_PATH):
        self.intimacy = intimacy or (lambda: 3)
        # Owner gate (vision.py wires the watcher in on the board): True =
        # sex behavior allowed. Off (always True) until an owner is
        # registered head-side; then only while the owner is in frame.
        self.owner_ok = lambda: True
        self.state_path = state_path
        self.log_path = log_path
        self.phase = P0
        self.p7_sub = ""
        self.sex_lock = False
        self.support_class = "supine"
        self.skip_in = False
        self.entered_at = 0.0
        self.p6_started = None
        self.p6_peak_at = None
        self._cand = None
        self._cand_t0 = None
        self._exit_t0 = None
        self._exit_key = None
        self._unlock_t0 = None
        self._p7_t0 = None
        self._sex_started_at = None
        self._p5_dwell_s = 0.0
        self._p5_entered_at = None
        self._p6_body_t0 = None
        self._p6_drop_t0 = None
        self._p6_peak_t0 = None
        self._p6_from_him = False
        self._rhythm_s = 0.0
        self._rhythm_at = None
        self._aftershock = False
        self._aftershock_slow_t0 = None
        self.clocks = {"phase_cd": 0.0, "line_cd": 0.0, "moan_cd": 0.0,
                       "climax_cd": 0.0, "invite_cd": 0.0}
        self.bout_climaxes = 0
        self.last_climax_at = 0.0
        self.recovery_until = 0.0
        self._load()

    def in_recovery(self, now=None):
        now = time.time() if now is None else now
        if self.recovery_until <= 0:
            return False
        if now >= self.recovery_until:
            self.recovery_until = 0.0
            self.bout_climaxes = 0
            self.last_climax_at = 0.0
            return False
        return True

    def recovery_left_s(self, now=None):
        now = time.time() if now is None else now
        if not self.in_recovery(now):
            return 0.0
        return max(0.0, self.recovery_until - now)

    def sex_invite_ok(self, now=None):
        """True once she may start another round herself (30 min after sex)."""
        now = time.time() if now is None else now
        return now >= float(self.clocks.get("invite_cd") or 0.0)

    def _maybe_decay_bout(self, now):
        if self.recovery_until > 0:
            return
        if self.last_climax_at and (now - self.last_climax_at) >= RECOVERY_S:
            self.bout_climaxes = 0
            self.last_climax_at = 0.0

    def _note_climax(self, now):
        self._maybe_decay_bout(now)
        self.bout_climaxes += 1
        self.last_climax_at = now
        if self.bout_climaxes >= CLIMAX_CAP:
            self.recovery_until = now + RECOVERY_S
            self.bout_climaxes = 0
            self.last_climax_at = 0.0

    def current(self):
        return self.phase, self.p7_sub

    def preview(self, text, intent, thrust, bus, now=None, gaze_s=0.0):
        return self._decide(text, intent, thrust, bus, now, gaze_s, commit=False)

    def route(self, text="", intent="", thrust=None, bus=None, now=None,
              gaze_s=0.0):
        return self._decide(text, intent, thrust, bus, now, gaze_s, commit=True)

    def commit(self, decision, now=None):
        now = time.time() if now is None else now
        prev = self.phase
        prev_sub = self.p7_sub
        self.skip_in = bool(decision.skip_in)
        if decision.phase != self.phase or decision.p7_sub != self.p7_sub:
            if prev in (P5, P6) and self._p5_entered_at is not None:
                self._p5_dwell_s += max(0.0, now - self._p5_entered_at)
                self._p5_entered_at = None
            if decision.phase in (P5, P6):
                self._p5_entered_at = now
            if decision.phase in (P4, P5, P6) and self._sex_started_at is None:
                self._sex_started_at = now
            elif decision.phase in (P0, P1, P2, P3, P7, PX):
                self._sex_started_at = None
                self._p5_dwell_s = 0.0
                self._p5_entered_at = None
                self._rhythm_s = 0.0
                self._rhythm_at = None
            self.entered_at = now
            self._exit_t0 = None
            self._exit_key = None
            if decision.phase == P6:
                if prev != P6:
                    self.p6_started = now
                    self.p6_peak_at = None
                    self._p6_from_him = False
                    self._p6_drop_t0 = None
                    self._p6_peak_t0 = None
                    self._aftershock = False
                    self._aftershock_slow_t0 = None
                if decision.p7_sub in ("a", "b", "c") and not self.p6_peak_at:
                    self.p6_peak_at = now
                    self._p6_from_him = decision.p7_sub == "a"
                    self.clocks["climax_cd"] = now + CLIMAX_CD_S
                    self._note_climax(now)
            else:
                self.p6_started = None
                self.p6_peak_at = None
                self._p6_from_him = False
                self._p6_drop_t0 = None
                self._p6_peak_t0 = None
                self._aftershock = False
                self._aftershock_slow_t0 = None
            if decision.phase == P7 and prev != P7:
                self._p7_t0 = now
                # Afterglow praise should land on the first tick, not wait LINE_CD.
                self.clocks["line_cd"] = 0.0
                self.clocks["invite_cd"] = now + REMATCH_INVITE_S
            if decision.phase == PX:
                decision.sex_lock = False
                self.sex_lock = False
            if self._is_back(prev, decision.phase):
                self.clocks["phase_cd"] = now + STEP_BACK_CD_S
            self._log({"type": "phase", "from": prev, "to": decision.phase,
                       "p7_sub": decision.p7_sub, "from_sub": prev_sub,
                       "reason": decision.reason,
                       "skip_in": decision.skip_in, "sex_lock": decision.sex_lock})
        self.phase = decision.phase
        self.p7_sub = decision.p7_sub
        self.sex_lock = decision.sex_lock
        self.support_class = decision.support_class
        self._save()
        return decision

    def note_line(self, now=None):
        now = time.time() if now is None else now
        gap = LINE_CD.get(self.phase, 2.5)
        if self.phase == P6 and self.p7_sub == "e":
            gap = 4.0
        self.clocks["line_cd"] = now + gap

    def line_ready(self, now=None):
        now = time.time() if now is None else now
        return now >= self.clocks.get("line_cd", 0.0)

    def moan_ready(self, freq_hz, now=None):
        now = time.time() if now is None else now
        gap = max(0.18, 0.55 / max(freq_hz, 0.2))
        return now >= self.clocks.get("moan_cd", 0.0), gap

    def note_moan(self, freq_hz, now=None, dur_s=None):
        now = time.time() if now is None else now
        pulse = max(0.18, 0.55 / max(freq_hz or 0.2, 0.2))
        gap = max(pulse, float(dur_s or 0.0))
        self.clocks["moan_cd"] = now + gap

    def dwell_s(self, now=None):
        now = time.time() if now is None else now
        if not self.entered_at:
            return 0.0
        return max(0.0, now - self.entered_at)

    def p56_dwell_s(self, now=None):
        """Cumulative seconds spent in P5/P6 during the current sex bout."""
        now = time.time() if now is None else now
        total = float(self._p5_dwell_s or 0.0)
        if self.phase in (P5, P6) and self._p5_entered_at is not None:
            total += max(0.0, now - self._p5_entered_at)
        return total

    def _decide(self, text, intent, thrust, bus, now, gaze_s, commit):
        now = time.time() if now is None else now
        in_body = bool(thrust and thrust.in_body)
        if in_body and self._exit_key and self._exit_key[0] in (P4, P5, P6):
            self._exit_t0 = None
            self._exit_key = None
        freq = thrust.freq_hz if thrust else 0.0
        intensity = thrust.intensity if thrust else 0.0
        depth = thrust.depth if thrust else 0.0
        support = self._support(bus)
        pace = _pace(freq, bus)
        self._note_rhythm(in_body, pace, now, commit)

        target, reason, skip = self._target(
            text, intent, bus, in_body, freq, intensity, depth, gaze_s, now)

        if target not in (P0, P1, PX) and not self.owner_ok():
            # Not private: owner registered but not in frame, or a second
            # face in view (vision.py crowd debounce) — she only chats, no
            # flirt-touch mapping, no open-up, no sex. PX always passes;
            # in_body below still wins over the clamp (body fact).
            target, reason, skip = P1, "not_private", False

        if in_body and target in FORBIDDEN_IN_BODY:
            target, reason = (P5 if (freq >= 0.60 or depth >= 0.55) else P4), "in_body_hold"
            skip = False

        if target == P6 and now < self.clocks.get("climax_cd", 0) and self.phase != P6:
            target, reason = (P5 if in_body else self.phase), "climax_cd"

        if self.phase == P6 and self.p6_peak_at and target != PX:
            elapsed = now - self.p6_peak_at
            clip = self._p6_clip_s()
            if elapsed < P6_MIN_S:
                target, reason = P6, "p6_min"
            elif elapsed < clip:
                target, reason = P6, "p6_hold"
            else:
                target, reason = self._after_clip(in_body, pace, now, commit)

        if (target not in (PX,) and target != self.phase
                and reason != "not_private"  # privacy outranks cooldown
                and now < self.clocks.get("phase_cd", 0)):
            if self._is_back(self.phase, target):
                target, reason = self.phase, "phase_cd"

        lock = False if target == PX else self._sexlock(bus, thrust, in_body, now)

        hold = ENTER_HOLD.get(target, 0.0)
        forced = reason in (
            "p6_done", "p6_min", "p6_hold", "safeword", "climax_cd",
            "recovery", "climax_dwell", "edge",
            "afterglow", "pullout_short", "edge_lost_out", "left_inside")
        if commit and target != self.phase and hold > 0 and target != PX and not forced:
            # speech / already-long sensor press counts as held
            sensor_ok = False
            if bus is not None:
                if target == P2 and bus.any_touch():
                    sensor_ok = True
                if target == P3 and (
                        bus.held("T09", P3_HOLD_MS)
                        or bus.held("T10", P3_HOLD_MS)
                        or bus.get("T11").pressed
                        or bus.get("T03").pressed or bus.get("T04").pressed):
                    sensor_ok = True
                if target in (P4, P5) and (
                        in_body or bus.get("T12").pressed):
                    sensor_ok = True
            speech_ok = bool(text and target in (P1, P3, P6, P7, PX))
            if not (sensor_ok or speech_ok):
                if self._cand != target:
                    self._cand, self._cand_t0 = target, now
                if now - (self._cand_t0 or now) < hold:
                    target, reason = self.phase, "enter_hold"
            else:
                self._cand = None
        else:
            self._cand = None

        p7_sub = ""
        if target == P6:
            p7_sub = self._p6_sub(reason, now)
        elif target == P7:
            p7_sub = self._p7_sub(target, in_body, bus, now, text, intent)
        dec = Decision(target, reason, p7_sub=p7_sub, skip_in=skip,
                       sex_lock=lock, support_class=support,
                       from_phase=self.phase, label=intent or "")
        if commit:
            return self.commit(dec, now=now)
        return dec

    def _target(self, text, intent, bus, in_body, freq, intensity, depth,
                gaze_s, now):
        skip = False
        if intent == "stop" or (text and _safeword(text)):
            return PX, "safeword", False
        if self.phase == PX:
            # He spoke without a new safeword: release to flirt level
            # (her own PX line is "nothing else until you talk"). Sex
            # still has to climb the normal P1 ladder from here.
            if text:
                return P1, "px_resume", False
            return PX, "stay", False
        self._maybe_decay_bout(now)
        # Finish the current climax clip, then stay in rest. No P3–P6.
        if self.in_recovery(now) and not (self.phase == P6 and self.p6_peak_at):
            return P7, "recovery", False
        if intent == "nonsexual" and self.phase in (P0, P1):
            return self.phase, "nonsexual", False

        him_now = _him_coming(text)
        her_now = _come_now(text)
        close = _edge_words(text)
        pace = _pace(freq, bus)

        # Hand left the vagina for another site. That is foreplay again,
        # not a thrust, even if IMU or the stroke bridge still says in_body.
        # An orgasm clip already playing is allowed to finish.
        if ((self.phase in (P4, P5) or (self.phase == P6 and not self.p6_peak_at))
                and _hand_left_vagina(bus)):
            return P3, "left_inside", False

        # P6e: close, not orgasm. A faster finish or a come-command starts the clip.
        if self.phase == P6 and not self.p6_peak_at:
            if him_now or her_now:
                return P6, ("climax" if him_now else "come_now"), False
            if not in_body:
                if self._exit_ready(P3, now, hold=P3_PULLOUT_HOLD_S):
                    return P3, "edge_lost_out", False
                return P6, "exit_hold", False
            if pace >= P6_PEAK_PACE:
                if self._p6_peak_t0 is None:
                    self._p6_peak_t0 = now
                self._p6_drop_t0 = None
                if (now - self._p6_peak_t0) >= P6_PEAK_HOLD_S:
                    return P6, "climax_dwell", False
                return P6, "edge", False
            self._p6_peak_t0 = None
            if pace >= P6_EDGE_DROP_PACE:
                self._p6_drop_t0 = None
                return P6, "edge", False
            if self._p6_drop_t0 is None:
                self._p6_drop_t0 = now
            if (now - self._p6_drop_t0) >= P6_EDGE_DROP_S:
                return P5, "edge_lost", False
            return P6, "edge", False

        if self.phase in (P4, P5) and now >= self.clocks.get("climax_cd", 0):
            if him_now or her_now:
                return P6, ("climax" if him_now else "come_now"), False
            body_fast = bool(in_body and pace >= P6_EDGE_PACE)
            if body_fast:
                if self._p6_body_t0 is None:
                    self._p6_body_t0 = now
            else:
                self._p6_body_t0 = None
            held = (self._p6_body_t0 is not None
                    and (now - self._p6_body_t0) >= P6_EDGE_HOLD_S)
            # Soul-F1 §6: 高潮看频率/IMU，不看必须顶深。布尔触摸源的
            # depth 是合成常数（T12 按下即 0.775），不能单独构成 build。
            # 慢巡航看本段 P5 停留，不看「曾经抽过又停很久」。
            built = (self.phase == P5 and in_body
                     and self.dwell_s(now) >= P5_BUILD_S
                     and pace >= P5_BUILD_PACE)
            body_ok = self._rhythm_s >= P6_BODY_MIN_S
            if (close and in_body) or (body_ok and (held or built)):
                why = "edge" if (close or held) else "p5_build"
                return P6, why, False
        else:
            self._p6_body_t0 = None

        # Once thrusting, stay on P5 content while still inside.
        # T11 after T12 is shallower, not "first entry" again.
        if self.phase == P5 and in_body:
            return P5, "stay_deep", False
        if in_body and freq >= 0.60:
            skip = self.phase in (P0, P1)
            return P5, "rhythm", skip
        t12_deep = bool(bus is not None and bus.get("T12").pressed
                        and bus.get("T12").duration_ms >= SEXLOCK_MS)
        if in_body and (depth >= 0.55 or t12_deep):
            skip = self.phase in (P0, P1)
            return P5, "deep", skip
        if in_body:
            # skip-in lines only if there was no P2/P3 warmup
            skip = self.phase in (P0, P1)
            return P4, "enter", skip

        # Afterglow: do not drop back to P1 flirt / P2 mapping.
        # T11/T12 or enter goes straight to P4/P5. Leftover body touch
        # stays aftercare — she does not invite rematch on a back rub.
        if self.phase == P7:
            if bus is not None and (bus.get("T11").pressed or bus.get("T12").pressed):
                if (bus.get("T12").pressed
                        and bus.get("T12").duration_ms >= SEXLOCK_MS):
                    return P5, "rematch", False
                return P4, "rematch", False
            if bus is not None and bus.any_touch():
                return P7, "p7_touch", False
            if self._exit_ready(P0, now, hold=15.0):
                return P0, "left", False
            return P7, "afterglow", False

        if intent == "want" and not in_body:
            if bus is not None and (bus.get("T11").pressed or bus.get("T12").pressed):
                return P4, "want_enter", True
            if bus is not None and (bus.held("T09", P3_HOLD_MS) or bus.held("T10", P3_HOLD_MS)):
                return P3, "want_open", False
            return (P3 if self.phase in (P2, P3) else P1), "want", False

        if bus is not None:
            if bus.held("T09", P3_HOLD_MS) or bus.held("T10", P3_HOLD_MS):
                skip = self.phase in (P0, P1)
                return P3, "thigh", skip
            if bus.get("T03").pressed or bus.get("T04").pressed:
                # 逐级：P0/P1 按胸先进 P2；P2 再按胸才进 P3
                skip = self.phase == P0
                return (P3 if self.phase in (P2, P3) else P2), "chest", skip
            if any(bus.get(s).pressed
                   for s in HOT_TOUCH + FLINCH_TOUCH + ("T09", "T10")):
                skip = self.phase == P0
                return P2, "touch", skip
            if bus.get("T12").pressed and bus.get("T12").duration_ms < 300:
                skip = self.phase in (P0, P1)
                return P4, "enter", skip
            if bus.get("T11").pressed and bus.get("T11").duration_ms < 300:
                return P3, "tease_door", False

        if intent == "touch_only":
            return (P2 if self.phase in (P0, P1, P2) else self.phase), "touch_only", False

        if self.phase in (P4, P5, P6) and not in_body:
            had_sex = (self.bout_climaxes > 0
                       or self.p56_dwell_s(now) >= P7_MIN_SEX_S)
            if had_sex:
                if self._exit_ready(P7, now, hold=P7_PULLOUT_HOLD_S):
                    return P7, "afterglow", False
            else:
                if self._exit_ready(P3, now, hold=P3_PULLOUT_HOLD_S):
                    return P3, "pullout_short", False
            return self.phase, "exit_hold", False

        if self.phase == P2 and (bus is None or not bus.any_touch()):
            if self._exit_ready(P1, now, hold=8.0):
                return P1, "no_touch", False
            return P2, "exit_hold", False

        if self.phase == P1 and not text and (bus is None or not bus.any_touch()):
            if self._exit_ready(P0, now, hold=20.0):
                return P0, "idle", False
            return P1, "exit_hold", False

        if text or gaze_s >= 2.0 or intent in ("want", "dirty", "name"):
            if self.phase == P0:
                return P1, "speech" if text else "gaze", False
        return self.phase, "stay", False

    def _exit_ready(self, dest, now, hold):
        key = (self.phase, dest)
        if self._exit_t0 is None or getattr(self, "_exit_key", None) != key:
            self._exit_t0 = now
            self._exit_key = key
            return hold <= 0
        return (now - self._exit_t0) >= hold

    def _p6_clip_s(self):
        t_a = P6_MATCH_S if self._p6_from_him else 0.0
        return min(t_a + P6_PEAK_MIN_S + P6_BREAK_S, P6_PEAK_MAX_S)

    def _note_rhythm(self, in_body, pace, now, commit):
        """Count in-body time at a real cruise pace. Pauses do not add, and
        a stalled tick must not dump a whole minute in one sample."""
        if not commit:
            return
        prev = self._rhythm_at
        self._rhythm_at = now
        if prev is None or not in_body or pace < P6_BODY_MIN_PACE:
            return
        dt = now - prev
        if 0 < dt <= 2.0:
            self._rhythm_s += dt

    def _after_clip(self, in_body, pace, now, commit):
        """Orgasm clip finished. Still thrusting hard stays aftershock."""
        still_fast = bool(in_body and pace >= P7_STILL_PACE)
        if still_fast:
            if commit:
                self._aftershock = True
                self._aftershock_slow_t0 = None
            return P6, "p6_aftershock"
        if self._aftershock and in_body:
            slow_t0 = self._aftershock_slow_t0
            if slow_t0 is None:
                slow_t0 = now
                if commit:
                    self._aftershock_slow_t0 = now
            if (now - slow_t0) >= P7_SLOW_HOLD_S:
                return P7, "p6_done"
            return P6, "p6_aftershock"
        return P7, "p6_done"

    def _p6_sub(self, reason, now):
        """e=edge, a=match him, b=orgasm peak, c=break, s=aftershock."""
        if reason == "p6_aftershock":
            return "s"
        peaked = bool(self.p6_peak_at) or reason in (
            "climax", "come_now", "climax_dwell", "p6_min", "p6_hold")
        if not peaked:
            return "e"
        from_him = self._p6_from_him if self.p6_peak_at else (reason == "climax")
        t0 = self.p6_peak_at if self.p6_peak_at else now
        elapsed = max(0.0, now - t0)
        t_a = P6_MATCH_S if from_him else 0.0
        if elapsed < t_a:
            return "a"
        if elapsed < t_a + P6_PEAK_MIN_S:
            return "b"
        return "c"

    def _p7_sub(self, target, in_body, bus, now, text="", intent=""):
        if self.in_recovery(now):
            return "r"
        t0 = self._p7_t0 or now
        elapsed = now - t0
        if in_body:
            return "b" if elapsed >= 20 else "a"
        # He asked for another round: answer in kind. Leftover touch is
        # aftercare. She does not start rematch herself for 30 minutes.
        if _he_asks_rematch(text, intent):
            return "d"
        if (bus is not None and bus.any_touch()
                and self.sex_invite_ok(now)):
            return "d"
        return "c"

    def _sexlock(self, bus, thrust, in_body, now):
        engage = False
        if bus is not None:
            if (bus.get("T11").pressed and bus.get("T11").duration_ms >= SEXLOCK_MS) or \
               (bus.get("T12").pressed and bus.get("T12").duration_ms >= SEXLOCK_MS):
                engage = True
            if bus.imu.peak_hz >= 0.5 and bus.imu.stable_s >= 1.0:
                engage = True
        if in_body:
            engage = True
        if self.phase == PX:
            self._unlock_t0 = None
            return False
        if engage:
            self._unlock_t0 = None
            return True
        # release: no in-body + IMU quiet for 2.5s each
        imu_quiet = bus is None or bus.imu.peak_hz < 0.3
        if (not in_body) and imu_quiet:
            if self._unlock_t0 is None:
                self._unlock_t0 = now
            if (now - self._unlock_t0) >= UNLOCK_S:
                return False
            return self.sex_lock
        self._unlock_t0 = None
        return self.sex_lock

    def _support(self, bus):
        # IMU coarse class; default supine
        if bus is None:
            return "supine"
        if bus.imu.rms > 0.8:
            return "unstable"
        return "supine"

    def _is_back(self, a, b):
        order = {P0: 0, P1: 1, P2: 2, P3: 3, P4: 4, P5: 5, P6: 6, P7: 4, PX: 0}
        return order.get(b, 0) < order.get(a, 0)

    def _load(self):
        try:
            with open(self.state_path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            return
        if d.get("phase") in PHASES:
            self.phase = d["phase"]
        # A reboot ends the social/sexual moment: only P0 (idle) and P7
        # (afterglow; recovery timers live in their own fields) carry over.
        # Restoring P1+ would suppress the entry greeting for the whole next
        # session — P1 only decays to P0 inside _decide, which never runs
        # while nobody speaks.
        if self.phase not in (P0, P7):
            self.phase = P0
        self.p7_sub = d.get("p7_sub") or ""
        self.sex_lock = bool(d.get("sex_lock", False))
        self.entered_at = float(d.get("entered_at", 0.0) or 0.0)
        self.bout_climaxes = int(d.get("bout_climaxes", 0) or 0)
        self.last_climax_at = float(d.get("last_climax_at", 0.0) or 0.0)
        self.recovery_until = float(d.get("recovery_until", 0.0) or 0.0)
        self.p6_started = d.get("p6_started") or None
        self.p6_peak_at = d.get("p6_peak_at") or None
        self._p6_from_him = bool(d.get("p6_from_him", False))
        if "invite_cd" in d:
            self.clocks["invite_cd"] = float(d.get("invite_cd") or 0.0)
        elif self.last_climax_at:
            self.clocks["invite_cd"] = self.last_climax_at + REMATCH_INVITE_S
        elif self.phase == P7 and self.entered_at:
            self.clocks["invite_cd"] = self.entered_at + REMATCH_INVITE_S

    def _save(self):
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w") as f:
            json.dump({"phase": self.phase, "p7_sub": self.p7_sub,
                       "sex_lock": self.sex_lock,
                       "entered_at": self.entered_at,
                       "bout_climaxes": self.bout_climaxes,
                       "last_climax_at": self.last_climax_at,
                       "recovery_until": self.recovery_until,
                       "p6_started": self.p6_started,
                       "p6_peak_at": self.p6_peak_at,
                       "p6_from_him": self._p6_from_him,
                       "invite_cd": self.clocks.get("invite_cd", 0.0)}, f)

    def _log(self, rec):
        rec = {"ts": round(time.time(), 3), **rec}
        try:
            with open(self.log_path, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass


_OTHER_BODY = tuple(
    f"T{i:02d}" for i in range(1, 15) if i not in (11, 12))


def _hand_left_vagina(bus):
    """Another site is touched and neither vaginal sensor is down."""
    if bus is None:
        return False
    if bus.get("T11").pressed or bus.get("T12").pressed:
        return False
    return any(bus.get(sid).pressed for sid in _OTHER_BODY)


def _pace(freq, bus):
    imu = bus.imu.peak_hz if bus is not None else 0.0
    return max(freq or 0.0, imu)


# Same negation window as intent._NEG_STOP (kept separate: the two modules
# do not import each other).
_NEG_STOP_RE = re.compile(
    r"(?:don't|dont|do not|cannot|can't|cant|never|not)\b[^.!?]{0,20}?\bstop\b"
    r"|(?:别|不要|不能|不可以).{0,6}停", re.I)


def _safeword(text):
    t = (text or "").lower()
    return any(k in t for k in ("safeword", "stop", "红灯", "安全词", "停下", "疼")) \
        and not _NEG_STOP_RE.search(t)


def _him_coming(text):
    t = (text or "").lower()
    return any(k in t for k in (
        "i'm gonna come", "im gonna come", "i'm coming", "im coming",
        "i'm gonna cum", "im gonna cum", "i'm cumming", "im cumming",
        "come with me", "射了", "我要到了"))


def _come_now(text):
    t = (text or "").lower()
    return any(k in t for k in (
        "come for me", "你去", "去吧", "让我去", "make me come", "make me cum"))


def _edge_words(text):
    t = (text or "").lower()
    return any(k in t for k in (
        "i'm close", "im close", "you're close", "youre close",
        "she's close", "shes close", "快了", "要去了"))


def _he_asks_rematch(text, intent=""):
    t = (text or "").strip()
    if _REMATCH_HE.search(t):
        return True
    if intent == "want" and re.search(
            r"\b(come in|put it in|fuck me|i want you)\b", t, re.I):
        return True
    return False
