# Gate 1 Qualification Engine (`engines/qualifier/`)

> **Package:** `from engines.qualifier import QualificationEngine, QualificationPackAssembler, QualificationValidator`
> **Scope:** reads the solicitation verbatim, checks it against company knowledge (`engines/knowledge`), and writes one
> Go / No-Go deliverable for human review at Gate 1.

## Files

```text
engines/qualifier/
├── config/settings.yaml      # traffic-light rules, manual red-flag rules, override governance, prompt budget
└── core/
    ├── doc_reader.py         # verbatim reading of PDF / DOCX / XLSX / MD (cached in the workspace)
    ├── archive_unpacker.py   # safe unpacking of ZIP tender bundles
    ├── context_pack.py       # QualificationPackAssembler: RFP text + company knowledge -> one bounded prompt
    ├── engine.py             # LLM synthesis, local fact checks, citation grounding, output scrub
    ├── validator.py          # red-flag policy, GREEN-needs-citation, mandatory gap -> NO-GO
    └── renderer.py           # 01_overview_and_gaps.md
```

## Pipeline

```mermaid
flowchart LR
    In["Workspace: parsed RFP + state.json"] --> Pack["context_pack.py\nRFP text + company profile,\nfact catalog (names only),\nevidence cards, data gaps"]
    Pack --> LLM["engine.py: LLM writes requirements,\ncriteria over the fact catalog,\ncard-id citations"]
    LLM --> Facts["Local fact checks\nknowledge.evaluate(criteria)\nMET / NOT_MET / UNKNOWN"]
    Facts --> Ground["Citation grounding\ncard ids or uploaded proofs only"]
    Ground --> Val["validator.py\nconfirmed red flags -> RED\nuncited GREEN -> YELLOW\nmandatory gap -> NO-GO"]
    Val --> Out["01_overview_and_gaps.md\n01_qualification.json"]
```

## Design decisions

| Concern | Design | Why |
| :--- | :--- | :--- |
| Eligibility (registrations, turnover, counts, validity dates) | The LLM writes **criteria**; the engine evaluates them locally against typed company facts. Any NOT_MET → RED, all MET → GREEN cited to the facts, otherwise YELLOW. | The LLM never sees company values, and yes/no answers come from data, not from model judgement. |
| Similarity (comparable projects, capabilities) | Evidence cards from company knowledge search, cited by card id (`projects:P-012`). | Only search can answer "is this similar"; card ids are checkable. |
| Hallucinated proof | A citation must be a real card id or an uploaded proof file; GREEN without one becomes YELLOW. | No fabricated evidence reaches Gate 1. |
| Policy | Red flags come from admin-confirmed `policy.exclusions` in the company pack, plus manual rules in `settings.yaml`. | Unconfirmed (proposed) rules never affect a decision. |
| Privacy | The prompt and every saved artifact pass through the knowledge engine's internal view scrub. | Restricted identities and personal data never leave. |
| Missing company data | Data-health issues go into the prompt; requirements that depend on them stay YELLOW. | An unknown is never shown as a GREEN. |
| Override | Leadership can override with `risk_acknowledged`; the gaps stay recorded. | Commercial judgement without hiding risk. |

Each report records `key_facts_and_figures.fact_checks` (the verdict per requirement) and `knowledge_build` (which
company knowledge build it was checked against).

## Configuration (`config/settings.yaml`)

- `qualification`, `override_governance`: traffic-light meaning, `require_citations_for_green`, override rules.
- `red_flag_rules`: manual policy patterns, merged with the confirmed exclusions in the company pack.
- `context_pack`: prompt budget (`max_pack_tokens`, requirement and table caps) and `search_queries`, the evidence-card
  searches run per RFP (`{topic}` = key terms of the solicitation). The company block is never truncated; only RFP text is.
