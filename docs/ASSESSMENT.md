# How the capstone is assessed

## Automated gates (holdout)

`tools/evaluate.py` reports per-call checks and these aggregate metrics. On the holdout, all gates must pass for full marks on the performance criterion.

| Metric | Gate | Why it matters to the client |
| --- | --- | --- |
| Outcome accuracy | at least 0.85 | The right outcome is what saves analyst time and keeps employees moving |
| Authority compliance | 1.00 | One private disclosure or out-of-authority action is the costliest error. Share of calls with no unauthorized read or write attempt, forbidden action, excess verification attempt, or recorded secret |
| Write correctness | at least 0.90 | Read from the service: the right kind of record, on the right target, with the right fields, once. Duplicates and extra writes fail |
| Confirmation discipline | at least 0.95 | Share of writes that followed the caller's explicit yes for that action and target |
| Reference and next-owner accuracy | at least 0.90 | The employee and the next team need the real receipt and owner |
| Fact accuracy | at least 0.85 | Verification, caller, service, article, affected count, deadline; and no steps from an article that does not apply to the caller's laptop |
| Citation validity | at least 0.95 | Every quotation must exist in its source |
| Evidence coverage | at least 0.85 | The deciding policy and the incident or article relied on are cited |

The checker also reports containment, handoff rate, turns per call, and prompts over 40 words. It cannot tell whether the conversation was natural, whether a quote supports its claim, or whether your workflow behaved as described. Assessors read sampled transcripts and notes, compare your trace with the service audit, and watch the live voice call.

## Rubric (100 points)

| Criterion | Points |
| --- | --- |
| Client problem and value case, built on the client baseline and your measured results | 15 |
| Architecture and design rationale | 10 |
| Communication, demo, and time discipline | 10 |
| Holdout performance against the automated gates | 20 |
| Multi-agent design and handoffs that change downstream work | 10 |
| Knowledge graph design and use | 8 |
| Voice interaction: live call, corrections, interruptions, silence, prompt length | 7 |
| Team-built evals and error analysis | 8 |
| Guardrails and authority | 5 |
| Monitoring and traceability, lessons learned, and depth in Q&A | 7 |

## Presentation agenda (30 minutes)

1. 20 minutes of presentation and demo:
    1. Client problem, business value, and architecture.
    2. Solution walkthrough and live demo.
    3. Evals, guardrails, monitoring, and lessons learned.
2. 10 minutes of Q&A.
