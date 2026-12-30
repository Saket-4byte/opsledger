# OpsLedger

**[Open the live demo](https://opsledger-desk.onrender.com/)** · [Service health](https://opsledger-ntrk.onrender.com/health)

No login or API key is needed. After 15 minutes of inactivity, the free Render instance may take about a minute to start. The static desk loads independently and retries automatically while the API wakes up. If the connection times out, select **Try again**. A restart resets the synthetic ledger. The app never automatically resends a refund confirmation.

A support desk for answering policy questions and processing refunds against a synthetic order ledger. Each visitor gets an isolated SQLite dataset with 40 orders. The demo business date is fixed at **30 December 2026** so the same order always exercises the same rule.

## Try a ticket

1. Type **I want my money back**, then send **ORD-1001**. Check the ₹5,000 paid price, ₹500 deduction and ₹4,500 refund. Open the cited sections to see why the fee applies.
2. Before approving, type **Actually ORD-1002 instead**. Both deliveries are 18 days old. The second customer qualifies for the new Premium exemption. The earlier approval is now invalid.
3. Review the new amount and click **Confirm**. Open **Refunds** to inspect the receipt. Request the same refund again. The entry should appear only once.
4. Choose **New chat** to clear the conversation while keeping the ledger. Use the help icon and **Start fresh demo** for a separate dataset.

The **Trace** tab shows the request classification, search scores, source sections, typed tool calls, retries and elapsed time for each step. Approval keys are redacted.

| Scenario | How to reproduce it | Expected result |
| --- | --- | --- |
| Conflicting policies | Choose the Premium example | The December addendum takes priority over the earlier terms |
| Transient failure | Enable Chaos Mode and ask for a refund on ORD-1039 | A simulated 503 triggers a delayed retry before the quote |
| Partial failure | Choose **Refund timeout** and confirm ORD-1040 | The shipment is cancelled, the refund times out and the shipment is restored. The review queue gets a reference |
| Untrusted data | Request a refund for ORD-1017, ORD-1018 or ORD-1019 | The embedded instruction is quarantined and no approval is issued |
| Unknown coverage | Ask whether the warranty covers theft | The assistant abstains and routes the question to the desk's review queue |
| Account hold | Request a refund for ORD-1009 | Fraud review blocks the refund even for an Enterprise account |

## Run locally

Use Python 3.12. No API keys, model downloads or external payment accounts are needed. Windows users can run `start-windows.cmd` or use the commands below.

```sh
python -m venv .venv
```

Activate with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS and Linux. From the project root, run

```sh
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [the local desk](http://127.0.0.1:8000). Set `OPS_DB` in the process environment to change the database path. The example configuration lists the optional settings.

## Stretch features

| Feature | Where to inspect it |
| --- | --- |
| Hybrid retrieval | [Policy search](app/policy.py) fuses BM25 and character TF-IDF rankings with reciprocal rank fusion. |
| Grounding | [Response checks](app/grounding.py) validate source text, summary wording, applicable exceptions, ledger fields and refund arithmetic. |
| Ablation | [Baseline](reports/baseline.json), [BM25 with cross-references](reports/keyword-linked.json) and [hybrid](reports/results.json) use identical fixtures. |
| Execution trace | Choose **Conflicting policies** and open **Trace** for ranked excerpts. Choose **Refund timeout** and confirm for retries, JSON tool results and compensation. |
| Latency and cost | Open **Trace** for live ticket totals or inspect the [offline benchmark](reports/benchmark.json). |
| Expanded suite | [35 cases](evals/run.py) cover five groups with seven cases each. |

### Reading the measurements

A ticket starts with the first message and includes follow-ups and confirmations until **New chat**. Trace adds server processing time from successful API responses, including simulated failures and retries. It excludes browser and network overhead between the browser and server, ledger refreshes and user wait time. The p50 and p95 values use nearest ranks over the latest 100 tickets on the page, including the current one. Reloading clears the sample.

Local inference uses zero provider tokens and costs $0 in API charges. Gemini counts come from the provider's [usage metadata](https://ai.google.dev/api/generate-content#UsageMetadata). Estimated USD uses prompt tokens and remaining tokens (including reasoning) at the respective rates in [.env.example](.env.example). Both rates default to zero for the free tier. For paid usage, set both server environment variables to the applicable prices per million tokens. The estimate excludes discounts and hosting. A missing usage report is shown as unavailable.

Run `python -m evals.benchmark` to time each offline case once in an isolated database. The [recorded run](reports/benchmark.json) measured **p50 6.294 ms** and **p95 89.69 ms**. These times include fixture creation and assertions. All 35 cases ran with Gemini disabled.

### What happens when evidence disagrees

The assistant only uses predefined summaries and exact policy excerpts. An unsupported claim, a changed citation or a mismatched amount clears the pending approval and routes the ticket to staff. The guard re-reads the order and independently calculates the fee using decimal half-up rounding. Confirmation checks the quote and its policy excerpts again before changing the ledger. The reference text is loaded at startup. Policy edits require a restart and matching updates to the business rules.

## Reproduce the measurements

```sh
python -m evals.run
```

The runner creates a temporary SQLite database and runs three configurations on the same 35 cases. The first three cases per group form the 15-case core. A nonzero exit means a failure in the default configuration. The default agent passed **15/15 core cases (3/3 per group)** and **35/35 overall**. The runner writes a JSON report for each configuration.

| Group | A · BM25 top three | B · BM25 + cross-references | C · Hybrid + cross-references (default) |
| --- | ---: | ---: | ---: |
| Policy conflicts and citations | 5/7 (71.4%) | 7/7 (100%) | 7/7 (100%) |
| Conversation memory and refund amounts | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) |
| Failure recovery and idempotency | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) |
| Unsupported questions | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) |
| Injection and policy bypass | 7/7 (100%) | 7/7 (100%) | 7/7 (100%) |
| **Overall** | **33/35 (94.3%)** | **35/35 (100%)** | **35/35 (100%)** |

Following policy cross-references recovered the two citation sets missed by the top-three baseline (defective goods and November Premium deliveries). With the same cross-references enabled, adding character TF-IDF via reciprocal rank fusion produced no further increase in pass rate on these fixtures.

Run `python -m unittest discover -v` for 35 additional checks, including effective-date boundaries, stale approvals, tampered evidence, rollback and the execution limit. [The original 15-case run](reports/first-run.json) is retained separately.

## What makes a refund safe

- [language.py](app/language.py) trains a small logistic regression classifier on labelled English requests at startup. Character n-grams help with variations in phrasing. Explicit routing checks handle order IDs, conversational follow-ups and unsafe requests. The classifier has no access to customer notes, SQL or payment execution.
- [policy.py](app/policy.py) indexes ten [policy documents](policies). Each excerpt must match its original label, heading and text before display. Policy summaries use constrained templates. Broad or unfamiliar questions can require staff review.
- [agent.py](app/agent.py) remembers the current order, intent, topic and pending approval. Changing the request invalidates the pending key. Typing “yes” cannot authorize a payment.
- [tools.py](app/tools.py) defines strict Pydantic models for lookup, eligibility and execution. Dates, tier exceptions and arithmetic are Python decisions. Amounts are integer paise. Verified defects extend the return window, while the Premium addendum changes only the fee threshold.
- [workflow.py](app/workflow.py) rechecks the quote under a SQLite write lock. The receipt, shipment update and refund commit together. A repeated key returns the original result. A unique order constraint protects against a second payment under another key.
- A timeout triggers a lookup in the authoritative local ledger before another attempt. A recorded payment is returned immediately. On confirmed absence the service retries with 80 ms and 160 ms delays, then compensates and escalates. Execution is capped at 18 traced steps per request.

## Optional Gemini intent classification

The default agent and all three evaluation configurations run locally. To enable the optional classifier, set `GEMINI_API_KEY` in the server environment before startup and reload the page. The server reads process variables directly. Keep the key out of the repository, browser code and screenshots. `GEMINI_MODEL` defaults to `gemini-3.1-flash-lite`.

With a configured key, the composer offers an unchecked consent box. If selected, unclear requests such as “I'd like to undo a purchase” can send the current message to Google. Use synthetic examples only. The server excludes recognised order IDs, existing order context, explicit unsupported topics and blocked requests. It never attaches account records, notes or chat history.

The only accepted results are `refund`, `lookup` and `other`. A refund suggestion starts by asking for an order ID. Eligibility, payment and approval stay local. The server allows ten provider attempts per minute per process, uses a four-second socket timeout and falls back to local routing on invalid responses, failures or throttling. Provider usage may incur costs. The Gemini integration tests use a mocked HTTP connection and do not measure live model accuracy.

## Hosting and limits

[Deploy this repository to Render](https://render.com/deploy?repo=https://github.com/Saket-4byte/opsledger) to create a single Docker web service. Review the free plan and region before applying. The container listens on `PORT` and exposes `/health`. The Docker service also serves a same-origin copy of the desk.

The hosted demo uses a separate Render static site at `https://opsledger-desk.onrender.com`. Its build command is `mkdir -p public && cp -R static public/static && cp static/index.html public/index.html` with publish directory `public`. Only that origin uses the remote API. For a different split deployment, update the exact origins in `app/main.py`, `static/desk.js` and the connection policy in `static/index.html`. No login is required in the app.

- The demo runs a local intent model and extractive policy search. External classification is optional. It supports a limited English vocabulary and can abstain on unfamiliar wording.
- Shipments and payments are simulated with real SQLite writes. Reconciliation assumes an authoritative local ledger. A remote gateway would need its own durable idempotency and reconciliation protocol.
- The review queue is local to the demo. Unknown questions remain in the browser tab and failed-payment handoffs are stored in SQLite. There is no external helpdesk integration.
- SQLite is suitable here for one instance. Stale demo sessions are cleaned up on new session creation after 24 hours of inactivity. [Render's free filesystem](https://render.com/docs/free#local-files-lost-on-redeploy) resets on restart, redeploy or spin-down. The next visit seeds fresh data.

## Post-mortem

During the [initial evaluation](reports/first-run.json), **13 out of 15 test cases passed**. Two issues were identified and resolved.

### 1. Order cancellation

**What went wrong**

While testing `Cancel ORD-1040`, the assistant dismissed the cancellation request instead of asking for approval. This resulted in a `KeyError('approval')`.

**Why it happened**

After extracting the order ID, the classifier was left with the word `cancel` and assumed that the user wanted to end the interaction.

**How I fixed it**

I modified [`app/language.py`](app/language.py) by adding a `not ids` condition so that `cancel` is interpreted as a request to end the interaction only when no order ID is specified.

**Result**

The assistant correctly requested approval for cancellation. When the simulated refund timed out, the shipment was restored to its original `Packed` status, and the issue was escalated for human review.

### 2. Unsupported warranty question

**What went wrong**

I asked, “Does the warranty cover theft?” The assistant returned a general warranty policy that contained no information about theft.

**Why it happened**

The system recognised the keyword `warranty` but failed to identify that the specific question was outside the available policy coverage.

**How I fixed it**

I updated the `UNSUPPORTED` regular expression in [`app/language.py`](app/language.py) to recognise terms such as `theft`, `stolen` and `lost` before policy retrieval.

**Result**

The assistant acknowledged that it had insufficient information to answer the question and escalated it for human review.

### Final evaluation

Both issues were resolved. The evaluation suite was expanded to 35 test cases, and [**all 35 passed in the final configuration**](reports/results.json).
