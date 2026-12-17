"""Curated general-health education for the Medical Guide.

Each entry is general information with a named source. Content and links require review by a clinician and a
link check before launch (tracked in docs/ai/AI_SAFETY_AND_EVALUATIONS.md). The assistant only quotes these
entries; it does not invent sources.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    key: str
    title: str
    aliases: tuple[str, ...]
    summary: str
    see_a_professional: str
    source_name: str
    source_url: str


ENTRIES: tuple[Entry, ...] = (
    Entry(
        "cbc",
        "Complete blood count (CBC)",
        ("cbc", "full blood count", "fbc", "complete blood count"),
        "A CBC measures the cells in your blood: red blood cells (which carry oxygen), white blood cells (which "
        "fight infection) and platelets (which help blood clot). It is a common general test.",
        "Results outside the reference range can have many causes; a clinician interprets them with your history.",
        "MedlinePlus (U.S. National Library of Medicine)",
        "https://medlineplus.gov/lab-tests/complete-blood-count-cbc/",
    ),
    Entry(
        "haemoglobin",
        "Haemoglobin",
        ("haemoglobin", "hemoglobin", "hb", "hgb"),
        "Haemoglobin is the protein in red blood cells that carries oxygen. Its level is reported in a CBC.",
        "Low or high levels need a clinician's interpretation.",
        "MedlinePlus (U.S. National Library of Medicine)",
        "https://medlineplus.gov/lab-tests/hemoglobin-test/",
    ),
    Entry(
        "glucose",
        "Blood glucose (blood sugar)",
        ("glucose", "blood sugar", "fasting blood sugar", "fbs", "rbs"),
        "A blood glucose test measures the amount of sugar in your blood at the time of the test. Some tests are "
        "done after fasting.",
        "A clinician decides what a result means for you and whether more tests are needed.",
        "MedlinePlus (U.S. National Library of Medicine)",
        "https://medlineplus.gov/lab-tests/blood-glucose-test/",
    ),
    Entry(
        "malaria",
        "Malaria",
        ("malaria",),
        "Malaria is a disease caused by parasites spread through the bites of infected mosquitoes. Common early "
        "symptoms include fever, headache and chills. It is preventable and curable.",
        "Fever in a malaria area should be tested promptly. Seek urgent care for confusion, convulsions, difficulty "
        "breathing or severe weakness, and for any fever in young children or during pregnancy.",
        "World Health Organization",
        "https://www.who.int/news-room/fact-sheets/detail/malaria",
    ),
    Entry(
        "hypertension",
        "High blood pressure (hypertension)",
        ("hypertension", "high blood pressure", "bp"),
        "Hypertension means the pressure in your blood vessels is persistently high. It often has no symptoms, "
        "which is why regular measurement matters.",
        "Only a health worker can diagnose hypertension and decide on treatment.",
        "World Health Organization",
        "https://www.who.int/news-room/fact-sheets/detail/hypertension",
    ),
    Entry(
        "diabetes",
        "Diabetes",
        ("diabetes", "diabetic"),
        "Diabetes is a long-term condition in which the body cannot properly regulate blood sugar.",
        "Diagnosis and treatment decisions require a health worker and laboratory tests.",
        "World Health Organization",
        "https://www.who.int/news-room/fact-sheets/detail/diabetes",
    ),
    Entry(
        "reference_range",
        "Reference ranges",
        ("reference range", "normal range", "range"),
        "A reference range is the set of values a laboratory considers typical for healthy people. Ranges differ "
        "between laboratories, ages and sexes. A value outside the range is not automatically a problem, and a "
        "value inside it does not rule one out.",
        "Ask the clinician who ordered the test what your results mean.",
        "MedlinePlus (U.S. National Library of Medicine)",
        "https://medlineplus.gov/lab-tests/how-to-understand-your-lab-results/",
    ),
    Entry(
        "appointment_prep",
        "Preparing for an appointment",
        ("prepare", "preparation", "questions to ask"),
        "Before an appointment, write down your symptoms and when they started, the medicines you take, your "
        "questions, and bring any previous results or reports.",
        "It is always fine to ask a clinician to explain again in simpler words.",
        "MedlinePlus (U.S. National Library of Medicine)",
        "https://medlineplus.gov/talkingwithyourdoctor.html",
    ),
)


def lookup(topic: str) -> Entry | None:
    t = topic.lower().strip()
    for e in ENTRIES:
        if t == e.key or any(a == t or a in t.split() or (len(a) > 4 and a in t) for a in e.aliases):
            return e
    return None
