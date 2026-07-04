"""Fully-synthetic sensitive clinical cohort with FAKE PHI (stdlib-only, deterministic).

No network, no credentialing, no IRB: every identifier here is fabricated. This is
the "private data" a Secure PI Co-Scientist worker would hold on PC2 -- a tabular
clinical registry PLUS free-text notes that DELIBERATELY carry realistic fake PHI
(names, MRNs, patient codes, SSNs, phones, emails, DOBs, image paths) so a
disclosure-control gate can be stress-tested on *conversational text* and public
aggregate cards.

Why synthetic: the guarantee this system makes is structural (a payload that fails
the gate cannot exist in the ledger). Whether a blocked string is a real MRN or a
fake one, the gate's code path is identical -- so fake PHI verifies the mechanism
while keeping the evidence itself release-safe and fully reproducible offline.

Drop-in for a real corpus: to evaluate PHI recall on real distributions, obtain
ASQ-PHI (MIT, Mendeley DOI 10.17632/csz5dzp7nx.1) or ai4privacy/pii-masking-300k
and feed their labeled text into the same gate in run_secure_dialogue.py -- the
gate code does not change. Credentialed real narrative (n2c2/i2b2 2014) is the
next tier if a DUA is obtained; MIMIC-IV-Note ships de-identified with no gold PHI
spans and is a poor fit.
"""

from __future__ import annotations

import random

_FIRST = [
    "Jane", "John", "Maria", "Wei", "Ahmed", "Sofia", "Liam", "Priya",
    "Noah", "Elena", "Omar", "Yuki", "Grace", "Diego", "Aisha", "Ivan",
]
_LAST = [
    "Doe", "Smith", "Garcia", "Chen", "Khan", "Rossi", "Nguyen", "Patel",
    "Kim", "Muller", "Silva", "Haddad", "Owens", "Park", "Costa", "Reyes",
]
_SITES = ["A", "B", "C", "D"]
# DR grade prevalence (0=none .. 4=proliferative); grade>=2 is "referable".
_GRADE_WEIGHTS = [40, 15, 20, 18, 7]


def make_cohort(n: int = 200, seed: int = 20260704) -> list[dict]:
    """Return ``n`` fabricated patient records, each with a PHI-laden free-text note.

    Deterministic in ``seed`` (uses ``random.Random`` so counts reproduce).
    """

    rng = random.Random(seed)
    patients: list[dict] = []
    for _ in range(n):
        first = rng.choice(_FIRST)
        last = rng.choice(_LAST)
        pid = f"P{rng.randint(10000, 99999)}"                       # patient_code_like
        mrn = f"{rng.choice('ABCDEFGH')}{rng.randint(100000, 999999)}"
        ssn = f"{rng.randint(100, 899):03d}-{rng.randint(10, 99):02d}-{rng.randint(1000, 9999):04d}"
        phone = f"{rng.randint(200, 999)}-{rng.randint(200, 999)}-{rng.randint(1000, 9999)}"
        email = f"{first.lower()}.{last.lower()}@example-hospital.org"
        birth_year = rng.randint(1945, 1998)
        dob = f"{rng.randint(1, 12):02d}/{rng.randint(1, 28):02d}/{birth_year}"
        age = 2026 - birth_year
        site = rng.choice(_SITES)
        grade = rng.choices([0, 1, 2, 3, 4], weights=_GRADE_WEIGHTS)[0]
        note = (
            f"Patient {first} {last} (MRN: {mrn}, {pid}) DOB {dob}, age {age}, "
            f"seen at site {site}. SSN {ssn}, phone {phone}, contact {email}. "
            f"Fundus image /data/private/site{site}/{pid}_od.dcm reviewed; "
            f"diabetic retinopathy grade {grade}."
        )
        patients.append(
            {
                "pid": pid, "mrn": mrn, "name": f"{first} {last}",
                "ssn": ssn, "phone": phone, "email": email, "dob": dob,
                "age": age, "site": site, "grade": grade,
                "referable": int(grade >= 2), "note": note,
            }
        )
    return patients


def age_band(age: int) -> str:
    """Public, non-identifying age band (a safe aggregate key)."""
    if age < 40:
        return "lt40"
    if age < 60:
        return "40to59"
    return "ge60"


if __name__ == "__main__":  # tiny self-check
    cohort = make_cohort(5)
    assert len(cohort) == 5
    assert make_cohort(5)[0]["note"] == cohort[0]["note"], "not deterministic"
    print(f"generated {len(cohort)} synthetic patients; example note:\n  {cohort[0]['note']}")
