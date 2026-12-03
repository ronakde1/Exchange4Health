# Claim Check
## Human written below

## Design philosophy 

AI models have gotten a lot better so the difference between a poor system and a well designed system comes down to the deterministic choices within the codebase and well formed structures to decide when to hand off to an agent. For this system, it is very important to prioritise the accuracy of the system because incorrect actions will have real consequences. Therefore, the payer rules are checked directly in Python and fixes come from deterministic code. This allows for checks to be repeated and lets you understand how a particular result is achieved. 

I chose to have the claims to be processed by the submission order because this system has a time dependency where an earlier paid claim can use up some authorization units or be a part of the daily limit. This lets the system check if different outcomes for earlier undecided claims could potentially change the current result. 

AI calls are only used to investigate historical denials that the documented rules do not explain. An approval is recorded but a rule needs to be implemented and tested before it changes the system with human review. 

I approached the first draft with a two agent model where one system reviewed the current code base, suggested tests, edge cases and additional features which are then attempted by the main agent and this repeated until both agents agreed on the final solution. 

The last part I added was the UI once I confirmed the logic was up to my standard. 


## What it does

I made sure the claims are checked well because this allows for the billing team a chance to correct it before the payer denies the claim. This has synthetic claims, visit records, authorisations and payer documents to predict whether each claim will be paid or denied. 

I added a review queue which uses the evidence for each result and I introduced a way to record approvals or overrides. This does not change the claim or send to a payer. 

I focused on checking claims before submission because this gives the billing team time to correct a problem before the payer denies it. The prototype uses the supplied synthetic claims, visit records, authorizations and payer documents to predict whether each claim will be paid or denied. It also shows the expected denial code, which rules failed and what needs to happen next.

I attempted to draw a diagram but Claude made a more comprehensive one, which is present here. 


## AI written below (read and reviewed by me)

# Claim Check: pre-submission denial prevention for home care billing

Prototype for the Exchange4Health case study. It checks every claim **before** it goes to the payer, predicts paid/denied and the exact denial code, explains why, suggests the fix and sends the claim to the right person.

**Design in one line:** deterministic rules decide and give all claim guidance, AI finds missing rules, and people approve anything that changes money, evidence or rules.

![design](docs/design_sketch.png)

## Results

**Retrospective out-of-time test (headline).** Which code wins when several rules fail is learned only from the 2,740 claims submitted before 1 Oct 2026. The 1,090 later claims are then scored with their outcomes hidden, so predictions (not actual results) drive authorization balances, daily totals and duplicates, as in live use. A leakage test checks that scrambling the later outcomes doesn't change any prediction.

**Caveat: this is not an untouched benchmark.** The rules were designed after exploring the whole history, and the leakage test only protects the prediction step. To check the one learned rule, AI rule discovery now runs on pre-October claims only. It still finds Summit amendment 3, with the same 1 July start date.

| Metric | Out-of-time (1,090 later claims) | In-sample (all 3,830) |
|---|---|---|
| Exact status + code | **98.3%** (1,071) | 98.0% |
| Paid vs denied | 98.5% | 98.4% |
| Exact excluding D99 (payer manual review) | **99.8%** | 99.9% |
| Precision when flagging a denial | 99.7% (1 false alarm) | 99.9% |
| Recall of denials | 96.1% (15 misses, all D99) | 94.4% |

For comparison, predicting "paid" for every claim scores 64.5%, and the documented rules alone (without the AI-found Summit rule) score 97.2%.

For the 546 pending claims, 377 are predicted paid and 169 denied (`output/predictions.csv`). Of the 377 predicted paid, 154 share an authorization or member-day with an earlier undecided claim. 3 of those would be denied if the undecided claims went the other way, so they go to REVIEW; the other 151 stay paid in every scenario and remain READY with an informational flag. There are 127 automated tests, and the engine runs at about 95-200k claims/s with linear scaling.

## Files

| File | What it does |
|---|---|
| `engine.py` | Normalisation, payer rules with sources, state replay in submission order, per-payer precedence, uncertainty flags |
| `evaluate.py` | Out-of-time and in-sample back-tests; learns and freezes precedence |
| `export_html.py` | Self-contained offline review page |
| `predict.py` | Predictions + review queue with routing (READY / AUTO-FIX / HOLD / STOP / ESCALATE) |
| `ai_assist.py` | AI rule discovery (Sonnet 5.5): proposes missing payer rules for a person to approve |
| `app.py` | Flask review UI: queue, claim detail with approve/override (logged), current rule set, rule-proposal approval |
| `tests/` | Test suite (see below) |
| `benchmark.py` | Performance benchmark |
| `docs/` | Design sketch |

## Tests (127, about 9 s, no network or API cost)

| File | What it shows |
|---|---|
| `test_rules.py` | Each payer rule, both bulletins, the 8-minute rule |
| `test_normalisation.py` | Payer aliases, date formats, whitespace, duplicate rows, EVV loading (verified only, clock-in date, same-day sum), unknown payer fails loudly |
| `test_engine_state.py` | Submission-order replay, auth drawdown by predicted/actual outcome, daily max, duplicates, filing-limit boundary |
| `test_precedence.py` | One reported code; all hits kept for the fix list |
| `test_routing.py` | Most-severe routing; evidence/auth/duplicate/write-off never auto-fixed |
| `test_pipeline.py` | Output contract for `predictions.csv`, determinism, **back-test accuracy gates**, AI-found rule adds value |
| `test_ai_guardrails.py` | AI rule discovery with a fake Claude client: only writes proposals, only reads pre-cutoff claims, handles refusals, can't change the engine; per-claim AI text is gone |
| `test_app.py` | Pages render, 404/400 on bad input, overrides need a comment, decisions logged, HTML escaped, rule set page matches the engine |
| `test_validation.py` | **Leakage test**, frozen precedence equals what learning on pre-cutoff data produces, out-of-time accuracy gates, per-payer order beats a single order |
| `test_flags.py` | Dependency on pending claims and the worst-case "could flip" check (READY only if the result holds either way), multiple rules, provisional rule, bad correction references; flags never change the prediction |
| `test_export_html.py` | All 546 claims, no external assets, script-injection safe, no AI-written text |
| `test_performance.py` | Time budget, linear scaling (catches O(n²)), throughput, page latency |

## Performance

The profile showed 88% of engine time in a linear scan of all authorizations for each claim. Indexing authorizations by (patient, payer, service) made the engine about 10× faster with byte-identical outputs.

| Claims | Seconds | Claims/s | Peak MB |
|---|---|---|---|
| 4,376 (real) | 0.02 | ~200k | 2 |
| 43,760 | 0.29 | ~152k | 27 |
| 218,800 | 1.93 | ~114k | 130 |
| 875,200 | 9.24 | ~95k | 514 |

Uncertainty-flag tracking added about 25% to engine time. The full pipeline on the real data takes about 0.1 s, and web pages render in 3-13 ms. No API calls are made per claim; AI rule discovery is one call per run.

## Key assumptions

- Slash dates are US format (MM/DD/YYYY). Rows that are exact copies with the same claim_id are an export artefact.
- Only `verified` EVV counts. Visits belong to their clock-in date, and same-day visits are summed.
- Authorization units and Harbor's daily cap count **paid** claims only, in submission order. The pending claims share that timeline.
- Summit "contract amendment 3" (whole hours, so units must be a multiple of 4) applies to dates of service from 2026-07-01. It isn't in the manual: AI rule discovery found it in the denial remarks, and I checked it against the data before encoding it.
- The Summit rule is labelled **provisional** everywhere. Its claims go to HOLD for a supervisor to confirm the contract. The advice is based only on verified EVV time: it says how many verified units whole-hour billing would give up, and never calls units above verified time "delivered care".
- Which code is reported when several rules fail is learned **per payer** from pre-October claims only (e.g. Summit reports D07 before D10). Codes with no evidence keep a default order.
- Same-day submissions are ordered by claim_id. Harbor's "no filing limit" (in-state HCBS) is assumed to apply to every Harbor claim.
- Two rows with the same claim_id but different content, or an unknown payer name, stop the run rather than guessing.

## Compared with an independent solution

The same exercise was also built with a different AI tool (OpenAI Codex). Built independently, the two agreed on **545 of 546** predictions. That is the meaningful cross-check. This version then took the best ideas from the other: out-of-time validation, per-payer precedence, uncertainty flags, safer Summit advice, stricter data checks, rule sources and an offline page. They now agree on all 546 with the same 19 validation errors, but that shows **consistency, not independent confirmation**, because one borrowed from the other.

The other solution's author then reviewed this version five times and found ten issues (summarised below), all fixed and covered by tests:
1. READY was shown for claims depending on undecided claims. A worst-case check now sends the 3 that could flip to REVIEW.
   A second review found that the 3 weren't counted as "dependent" at all: the dependency flag ignored earlier claims predicted *denied*. Fixed, and now enforced by a test.
2. The Summit advice could call unverified units "delivered care". It is now based on verified time.
3. Per-claim AI notes (Claude Haiku) kept passing their safety filter with wrong advice: "this will be paid", "bill 2 units, modifier U14", "the claim is payable", "denial predicted, but… send it unchanged", "Remove modifier U2". After four rounds of patching, the fifth review recommended deterministic claim guidance, and I agreed. **The feature is removed:** every word on a claim page now comes from the engine, and Claude does rule discovery, where a person approves every output.
4. The validation claim was too strong. It is now described as retrospective, and discovery runs on pre-cutoff claims only.
5. "No filing-limit clock running" before submission was wrong (limits run from the date of service). Corrected.


## How to run

Tested with Python 3.11. All commands are run from the `claim_checker` folder. The synthetic data pack is already in `data/`. To use a different copy, set `E4H_DATA=/path/to/data`.

**1. Set up (one time)**

```bash
cd claim_checker
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

**2. Open the review app**

```bash
.venv/bin/python app.py
```

Then go to http://127.0.0.1:8050. To use a different port, run `PORT=8060 .venv/bin/python app.py`. Approvals and overrides are written to `output/decisions.csv`, and rule approvals to `output/rule_decisions.csv`. The **Rule set** tab shows every rule the engine applies, its source, the payer settings and which code each payer reports first. The app does not need an API key.

**No install?** Open `output/claim_review.html` in a browser. It is a read-only copy of the review queue.

**3. Check and regenerate the results (optional)**

```bash
.venv/bin/python -m pytest tests     # 127 tests, about 9 s, no API calls
.venv/bin/python evaluate.py         # back-test -> output/backtest_summary.txt
.venv/bin/python predict.py          # output/predictions.csv + output/review_queue.csv
.venv/bin/python export_html.py      # rebuilds output/claim_review.html
.venv/bin/python benchmark.py        # timing and scaling
```

**4. AI rule discovery (optional)**

This step needs `ANTHROPIC_API_KEY` set in the environment. Its output is already saved in `output/rule_candidates.json`, so you only need it to run discovery again.

```bash
export ANTHROPIC_API_KEY=...
.venv/bin/python ai_assist.py discover                 # pre-October claims only
.venv/bin/python ai_assist.py discover --all-history   # whole history
```
