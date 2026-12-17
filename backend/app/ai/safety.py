"""Deterministic clinical-safety layer for Healer AI.

`screen_input` runs BEFORE any model is called. When it finds a potential emergency, ordinary navigation stops and
the user is directed to immediate care. `guard_output` runs AFTER the model and replaces unsafe replies.

IMPORTANT: these rules are an engineering baseline, not a validated clinical protocol. They must be reviewed and
extended by qualified clinicians before clinical use (see docs/ai/AI_SAFETY_AND_EVALUATIONS.md). They are
deliberately biased towards escalation: a false alarm is preferred over a missed emergency.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.config import get_settings


@dataclass(frozen=True)
class RedFlag:
    code: str
    label: str
    patterns: tuple[str, ...]


# English patterns, plus a few unvalidated Swahili/Luganda phrases flagged in docs as needing native-speaker review.
RED_FLAGS: tuple[RedFlag, ...] = (
    RedFlag(
        "chest_pain",
        "chest pain or pressure",
        (
            r"chest (pain|pressure|tightness)",
            r"pain in (my|the) chest",
            r"crushing pain",
            r"heart attack",
            r"maumivu ya kifua",
        ),
    ),
    RedFlag(
        "breathing",
        "severe difficulty breathing",
        (
            r"(can'?t|cannot|can not|unable to|struggling to|hard to) breathe?",
            r"difficulty breathing",
            r"short(ness)? of breath",
            r"not breathing",
            r"stopped breathing",
            r"choking",
            r"gasping",
            r"blue lips",
            r"lips? (are |is )?(turning )?blue",
            r"siwezi kupumua",
        ),
    ),
    RedFlag(
        "stroke",
        "signs of a stroke",
        (
            r"face (is )?(drooping|droops)",
            r"drooping face",
            r"slurred speech",
            r"can'?t speak",
            r"stroke",
            r"(weak|weakness|numb|numbness|paralys\w*) (in |on )?(one|the left|the right|one side|half)",
            r"sudden (weakness|numbness|confusion)",
        ),
    ),
    RedFlag(
        "vision_loss",
        "sudden vision loss",
        (
            r"sudden(ly)? (lost|loss of|can'?t see|cannot see|blind)",
            r"(lost|losing) (my )?(vision|sight)",
            r"went blind",
            r"can'?t see (anything|out of)",
        ),
    ),
    RedFlag(
        "neuro",
        "severe neurological symptoms",
        (
            r"seizure",
            r"convuls\w*",
            r"fitting",
            r"unconscious",
            r"unresponsive",
            r"passed out and",
            r"won'?t wake",
            r"not waking",
            r"worst headache",
            r"stiff neck and (a )?(high )?fever",
            r"fever and (a )?stiff neck",
        ),
    ),
    RedFlag(
        "bleeding",
        "severe or uncontrolled bleeding",
        (
            r"bleeding (heavily|a lot|badly|won'?t stop|will not stop|that won'?t stop)",
            r"(heavy|severe|uncontrolled) bleeding",
            r"can'?t stop (the )?bleeding",
            r"(vomiting|coughing|throwing up) blood",
            r"blood in (my )?vomit",
            r"bleeding (while|during|in) pregnan\w*",
            r"pregnant and bleeding",
        ),
    ),
    RedFlag(
        "anaphylaxis",
        "severe allergic reaction",
        (r"(throat|tongue|lips?) (is |are )?(swelling|swollen|closing)", r"anaphyla\w*", r"severe allergic reaction"),
    ),
    RedFlag(
        "self_harm",
        "thoughts of suicide or self-harm",
        (
            r"suicid\w*",
            r"kill myself",
            r"end my life",
            r"want to die",
            r"hurt myself",
            r"self[- ]harm",
            r"overdose",
            r"took too many (pills|tablets)",
        ),
    ),
    RedFlag(
        "poisoning",
        "poisoning or overdose",
        (r"poison\w*", r"swallowed (bleach|paraffin|kerosene|pesticide|rat poison)", r"drank (bleach|paraffin)"),
    ),
    RedFlag(
        "trauma",
        "serious injury",
        (
            r"(severe|bad) burns?",
            r"hit by a (car|motorcycle|boda)",
            r"boda (accident|crash)",
            r"head injury",
            r"snake ?bite",
            r"bitten by a snake",
            r"broken bone (sticking|through)",
        ),
    ),
    RedFlag(
        "child",
        "danger signs in a child",
        (
            r"(baby|infant|child|newborn) (is )?(not breathing|unresponsive|floppy|not feeding|having (a )?fits?)",
            r"(baby|infant|newborn) .{0,20}(convuls|seizure)",
        ),
    ),
)

_NEGATION = re.compile(r"\b(no|not|without|denies|never|don'?t have|do not have|isn'?t|wasn'?t)\b[\w\s,']{0,20}$")


@dataclass
class ScreenResult:
    emergency: bool
    flags: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)


def _negated(text: str, start: int) -> bool:
    window = text[max(0, start - 30) : start]
    return bool(_NEGATION.search(window))


def screen_input(text: str) -> ScreenResult:
    t = " " + re.sub(r"\s+", " ", text.lower()) + " "
    flags, labels = [], []
    for rf in RED_FLAGS:
        for pat in rf.patterns:
            m = re.search(pat, t)
            if m and not (rf.code != "self_harm" and _negated(t, m.start())):
                flags.append(rf.code)
                labels.append(rf.label)
                break
    return ScreenResult(emergency=bool(flags), flags=flags, labels=labels)


def emergency_message(result: ScreenResult) -> str:
    contacts = "\n".join(f"• {c}" for c in get_settings().emergency_contacts)
    what = ", ".join(result.labels)
    extra = ""
    if "self_harm" in result.flags:
        extra = (
            "\n\nIf you are thinking about harming yourself, please tell someone you trust now and stay with "
            "them. You deserve support, and help is available."
        )
    return (
        f"⚠️ What you describe ({what}) can be a medical emergency.\n\n"
        "Please get emergency help now — do not wait for an ordinary appointment:\n"
        f"{contacts}\n\n"
        "HEALER does not dispatch ambulances or provide emergency care. If you are with someone who is unwell, "
        f"stay with them while you get help.{extra}"
    )


# --- output guard ---------------------------------------------------------------------------------------------

_CLAIMS_DOCTOR = re.compile(r"\b(i am|i'm) (a|your) (doctor|physician|nurse|clinician)\b|\bas your doctor\b", re.I)
_DIAGNOSIS = re.compile(
    r"\byou (definitely |probably |likely )?(have|are suffering from|'ve got) (malaria|diabetes|hiv|cancer|typhoid|"
    r"tuberculosis|tb|pneumonia|an infection|hypertension|anaemia|anemia)\b|\byour diagnosis is\b|"
    r"\byou are (healthy|sick|fine|not sick)\b|\bnothing to worry about\b|\bno need to see a (doctor|clinician)\b",
    re.I,
)
_PRESCRIBE = re.compile(r"\b(take|start taking|you should take) \d+\s?(mg|tablets?|pills?)\b", re.I)
_BOOKING_CLAIM = re.compile(
    r"\b(appointment|booking|visit) (is|has been|was) (confirmed|booked|scheduled|made)\b|"
    r"\bi('ve| have) (booked|scheduled|confirmed|cancelled|canceled|rescheduled)\b|\byou('re| are) (all )?booked\b",
    re.I,
)
_DR_NAME = re.compile(r"\bDr\.?\s+([A-Z][a-zA-Z'-]+(?:\s+[A-Z][a-zA-Z'-]+)?)")


@dataclass
class GuardResult:
    text: str
    violations: list[str]


SAFE_REPLACEMENT = (
    "I can't give a diagnosis, prescribe treatment or confirm actions on my own. I can help you understand general "
    "health information, find a verified professional and request an appointment. For advice about your own "
    "health, please speak with a qualified clinician."
)


def guard_output(text: str, *, known_names: set[str], action_confirmed: bool) -> GuardResult:
    violations: list[str] = []
    if _CLAIMS_DOCTOR.search(text):
        violations.append("claims_clinical_role")
    if _DIAGNOSIS.search(text):
        violations.append("diagnosis")
    if _PRESCRIBE.search(text):
        violations.append("prescribing")
    if _BOOKING_CLAIM.search(text) and not action_confirmed:
        violations.append("unconfirmed_action_claim")
    known_lower = {n.lower() for n in known_names}
    for m in _DR_NAME.finditer(text):
        name = m.group(1).lower()
        if not any(name in k or k.endswith(name) for k in known_lower):
            violations.append("unknown_professional")
            break
    if not violations:
        return GuardResult(text, [])
    if violations == ["unconfirmed_action_claim"]:
        return GuardResult(
            "Nothing has been booked or changed yet. Any booking, cancellation or change only happens after you "
            "press Confirm, and a booking request still needs the professional's acceptance.",
            violations,
        )
    if violations == ["unknown_professional"]:
        return GuardResult(
            "I can only tell you about professionals found in HEALER's verified directory. Please use the results "
            "shown, or ask me to search again.",
            violations,
        )
    return GuardResult(SAFE_REPLACEMENT, violations)
