# Poster novelty & dataset synthesis (2026)

Foundation document for the medical-informatics poster on **ontology-grounded,
hallucination-free PC1↔PC2 secure co-scientist evidence exchange**. Every claim
below is tied to a source that was actually retrieved during the research passes;
do not add a citation that has not been verified (this is, after all, a poster
*about* not hallucinating). See [`../poster/references.bib`](../poster/references.bib).

---

## 1. The gap (verified)

Medical-LLM hallucination is an established clinical-safety problem
[medhall-found-2025; medhallu-2025]. The two mainstream mitigations are
(a) ontology/KG **grounding** [ontokg-clinqa-2026; kg-survey-2024] and
(b) post-hoc **attribution** measurement [ais-2023; sourcecheckup-2025]. A newer
line adds a **preventive grounding gate** that refuses (abstains on) any claim
that fails SHACL validation [licensing-oracle-2025; pcn-2025]. Separately,
statistical disclosure control (small-cell suppression) and PHI de-identification
are mature but evolved **independently** of LLM grounding
[sacro-2025; hipaa-deid-2024; kanon-attack-2025].

> **Gap:** the literature always builds *"releasable?"* (privacy / disclosure
> control) and *"citable?"* (anti-hallucination grounding) as **two separate
> gates**. The preventive grounding gate (Licensing Oracle) uses a *freely
> utterable* general KG as its truth set and has no privacy/PHI disclosure step;
> the SDC/TRE tooling never says what an LLM may cite. **Fusing the two into one
> typed ontology/SHACL contract — so that the privacy-released set is exactly the
> set the LLM may cite — was not found in this survey.**

---

## 2. Novelty options (strongest first)

Each was adversarially novelty-checked (web search to *refute*). Verdicts are
honest: the contribution is a defensible *synthesis/binding*, not a brand-new
reasoning mechanism.

### Option A — **Release-Grounding Contract: "Releasable = Citable"** (HEADLINE)
The *same* validated typed object that crosses the PC2→PC1 privacy boundary
(`DataAnalysisCard` / `PublicReportCard` / `PublicEventEnvelope`) becomes the
**only** object an LLM hypothesis may cite (a *closed citable set*). The validator
rules — small-cell suppression (`COUNT_SUPPRESSION_THRESHOLD=5`), positive table-
column allowlist (`_PUBLIC_TABLE_CATEGORICAL_COLUMNS`), complement-differencing
guard (`_validate_metric_complement_small_cells`), PHI scan (`SENSITIVE_*_PATTERNS`)
— are re-expressed as first-class SHACL/OWL constraints. The anti-hallucination
guarantee is **closed-world admissibility**: a hypothesis is admitted iff every
cited term dereferences to a released typed node, else `WITHHELD`
(`insufficient_evidence` / `release_validation_failed`, already implemented).
- **Closest prior art + delta:** Licensing Oracle [licensing-oracle-2025] does
  SHACL-gated abstention but its truth set is a *freely utterable* KG with **no
  privacy step**. Delta: here the truth set *is* the gated, PHI-screened aggregate
  release → *citable* is conditioned on *releasable*. xpSHACL [xpshacl-2025] gates
  generation but has no disclosure control. FHIR Evidence/Provenance
  [fhir-evidence-2024; fhir-provenance-2024] type statistics/lineage but lack
  trust-boundary disclosure semantics.
- **Repo mapping:** `cards.py` dataclasses → OWL classes; `release.py`+`cards.py`
  validators → SHACL shapes; `harness.make_public_harness_evidence_bundle` /
  `pi_agent_public_harness.v1` → the closed citable set; withhold events → refusal.
- **Verdict:** novelty *moderate→solid* (clever binding) · feasibility *high*
  (rules map 1:1 to SHACL) · poster strength *solid* (strong with headline case).

### Option B — **Closed-World Grounding Admissibility** (formal backbone for A)
Replace per-output OWL-DL entailment (which prior work leaves *unimplemented*
because of reasoner latency [ontoconstrained-2026]) with a deterministic
closed-world reference-resolution check that runs on *every* payload: O(claims×refs)
hash lookups, **sound** because the privacy boundary makes ReleasedRefs the
complete, authoritative universe.
- **Delta vs** [ontoconstrained-2026] (defines `valid(a,O) iff O ⊬ ¬a` but defers
  the DL verifier) and probabilistic NLI/attribution checkers
  [claimver-2024; gsar-2026]: structural reference resolution under a closed world,
  not probabilistic support.
- **Repo mapping:** `store._released_evidence_refs` (resolves refs, raises
  `insufficient_evidence`); `release.validate_public_payload`.
- **Verdict:** novelty *moderate* · feasibility *high* (mechanism already in
  `store.py`) · poster strength *solid* (lead with **soundness**, not speed).

### Option C — **Content-Addressed Evidence (Trusty-URI card IDs)** (audit layer)
Hash each release-validated `public_dict` (reusing `approval._sha256_hex`) so a
third party verifies "release-safe AND grounded" offline; nanopublication-style
assertion/provenance/pub-info triples.
- **Delta vs** Trusty URIs [trusty-uris-2014], PCN [pcn-2025], micropublications
  [micropub-2014]: the hashed unit is a *disclosure-controlled aggregate card*, and
  the third-party proof is "release-safe **and** grounded".
- **Verdict:** novelty *moderate* · feasibility *high* · **combine as A's audit
  layer**, not a standalone headline.

### Option D — **Coverage-vs-Suppression provenance benchmark** (eval novelty)
Model `pi_agent_public_harness.v1` as a PROV-O graph and measure claim-level
auditability **under small-cell suppression** (coverage / soundness / audit effort).
- **Delta vs** AAR [aar-2026] (defines those metrics for *open* sources, no privacy
  boundary): compute them under the disclosure-control boundary; the
  coverage-vs-suppression-density curve is a new artifact.
- **Verdict:** novelty *moderate* (methodology) · feasibility *high* · **combine
  with A**.

### Dropped (refuted)
- **C4 Ontology-aware suppression — weak**: typed-ontology+suppression precedes in
  DEXA-2010; bundle-global reconstruction gate precedes in a Canary patent.
- **C6 Bidirectional "first PHI-aware" content ontology — moderate but dilutes**:
  Maris [maris-2025] already enforces field-level privacy policy via an external
  monitor; "first PHI-aware" is refuted. Keep the unidirectional core (A).

---

## 3. Recommendation

**Headline = Option A**, with **B** as the formal soundness backbone, **C** as the
third-party audit layer, and **D** as the quantitative evaluation under suppression.
Rationale: (1) the "disclosure-control decision = grounding decision" binding is a
genuinely unclaimed delta; (2) one-sentence separation from the nearest prior art
(Licensing Oracle); (3) very high feasibility — the validator constants all exist
in source and map 1:1 to SHACL, demonstrable on a *running* PC1/PC2 + llama.cpp
system (a working artifact, rare at AMIA/MIE); (4) it speaks HIPAA/SDC vocabulary
to a medical-informatics audience.

**Title candidates (EN):**
1. *Releasable = Citable: One SHACL Evidence Contract Making Disclosure-Control the Grounding Gate for a Private Clinical Co-Scientist*
2. *No Card, No Claim: Binding Statistical Disclosure Control to Hallucination-Free LLM Grounding in a PC1/PC2 Secure Co-Scientist*
3. *Closed-World Grounding Behind a PHI Boundary: the Privacy-Released Set as the Only Thing the LLM May Cite*

---

## 4. Dataset stack (open / synthetic; reproducible)

See [`../data/README.md`](../data/README.md). Default build is fully redistributable
(no credentialed data). Same synthetic source already carries standard codes →
card fields become ontology-typed nodes → SHACL/PROV-O gate → K-QA/MedHallu
quantify "claim entailed by typed evidence", all reproducible in one RO-Crate.

| Novelty axis | Data / ontology | Metric | Baseline |
|---|---|---|---|
| Entailment hallucination-0 | K-QA, MedHallu, PubMedQA | hallucination rate, entailment coverage | gate-off raw LLM |
| Ontology-typed grounding | LOINC + OMOP/Athena + Mondo/HPO; FHIR R5 + PROV-O + SHACL; BioASQ typed evidence | ontology-validity rate (SHACL pass) | untyped ad-hoc JSON |
| de-id aggregate release | RetinaMNIST, Synthea, CMS DE-SynPUF/OMOP; (ext) UCI Adult, NIST DP | small-cell leak rate, split-leakage rate | gate-off |
| reproducible certificate | RO-Crate + PROV-O + SHACL report | tamper-detection, reviewer re-run | — |
| (ext) real-world attributable | ArchEHR-QA (credentialed) | generalization | — |

⚠️ SNOMED CT / UMLS are licensed & non-redistributable → "real-world extension"
only; default typing uses LOINC / OMOP public vocab / Mondo / HPO.

---

## 5. Honesty caveats (put on the poster)

- Guarantee = **"every admitted citation dereferences to a public typed node"**
  (grounding/admissibility) — **not** factual accuracy of the statistics, prose
  faithfulness, or defence against a validator bug.
- `suppression ≠ differential privacy`.
- "SHACL encoding ≡ Python validator" is shown **empirically**; formal proof is
  future work.
- Closed-world soundness assumes the released set is complete.
- The FHIR-Evidence *disclosure-control* comparison is hedged "to our knowledge".
- The Canary patent (option C4) is from a patent PDF/secondary summary — re-check
  claims before citing in print.
