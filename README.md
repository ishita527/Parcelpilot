# ParcelPilot Support Chatbot

A customer-facing AI support chatbot for ParcelPilot (a B2B logistics platform), built for the
Customer support chatbot demo, plus an internal **Proactive Issue Detection**
dashboard (the brief's "Problem 1").

- **Customer chatbot** — a logged-in customer asks natural-language questions about their
  account, orders, tickets, cancellations, service credits, and support SLAs. The agent
  reasons over the supplied policy/SOP/contract PDFs and the structured account/order/ticket
  data, respects source precedence (signed contract > current policy/SOP > current product
  docs), and can propose — but never silently execute — state-changing actions.
- **Internal insights view** (`/internal`) — a staff-gated, rule-based dashboard that surfaces
  SLA breaches/near-breaches, security-flagged tickets, and tickets clustering to known product
  issues, across all accounts.

## Repo layout

```
backend/    FastAPI app: agent loop, tools, business rules, document search, mock auth
frontend/   React (Vite + react-router) chat UI + internal insights UI
```

## Running locally

### Backend

```
cd backend
python -m venv .venv
.venv/Scripts/activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then fill in GEMINI_API_KEY (from aistudio.google.com)
uvicorn app.main:app --reload --port 8000
```

Run the business-rule tests: `pytest tests/ -q` (16 tests, no API key required — they only
exercise the deterministic calculation layer).

### Frontend

Plain React (Vite + `react-router-dom`), no server-side framework — builds to static files.

```
cd frontend
npm install
cp .env.example .env   # points at http://localhost:8000 by default
npm run dev
```

Open `http://localhost:3000`. The login screen lets you pick a mock customer identity
(Northstar Logistics, LumenWorks, Beacon Retail, or Axis Labs). For `/internal`, use the
`STAFF_TOKEN` value from `backend/.env` (defaults to `dev-staff-token` if unset).

### Deploying

- **Backend**: `backend/Dockerfile` builds a standalone image (`uvicorn` on `$PORT`) — deploy to
  Render, Railway, Fly.io, etc. Set `GEMINI_API_KEY`, `SESSION_SECRET`, `STAFF_TOKEN`, and
  `CORS_ORIGINS` (your frontend's origin) as environment variables.
- **Frontend**: `npm run build` produces static files in `frontend/dist/` — deploy to Vercel,
  Netlify, Cloudflare Pages, or any static host. Since it's a client-side router, the host needs
  a SPA fallback (serve `index.html` for unknown paths) — Vercel/Netlify do this automatically
  for a Vite project. Set `VITE_API_BASE_URL` (a build-time env var) to the deployed backend's
  URL.

---

## Architecture Note

### Agent design

The customer chatbot is a single Gemini function-calling loop (`backend/app/agent.py`, using
Google's `google-genai` SDK): each turn, the model is given the 4 tools below and the
conversation so far, and loops (up to 6 iterations) calling tools until it produces a final text
answer. Conversation state is kept server-side per `conversation_id` (in-memory), so the
frontend never has to serialize/replay raw `google.genai.types.Content` objects — it only ever
sees plain text + a step summary. The agent loop and tool schemas are provider-specific
(Gemini's function-declaration format differs from e.g. Anthropic's tool-use format), but the
tool *dispatch* layer (`tools.py`) and everything downstream of it — business rules, data
access, retrieval — is plain Python with no model-specific assumptions, so swapping models again
would only touch `agent.py` and the `parameters` schema shape in `tools.py`.

The system prompt encodes the assessment's actual policy content (source precedence order,
"cite what you used," "don't guess when sources conflict," "check known issues before assuming
something is broken," "propose, don't execute") rather than leaving these as vague instructions
the model has to infer — but load-bearing *decisions* (fees, credits, severity, SLA targets) are
never left to the model's arithmetic; they're delegated to a deterministic tool.

### Tool design

Four distinct tools, exceeding the minimum of three:

1. `search_documents` — retrieval over the 6 PDFs.
2. `query_account_data` — structured lookup over accounts/orders/tickets.
3. `calculate_cancellation_or_credit` — deterministic business-rule calculation.
4. `create_escalation` — the state-changing action, always mocked and always non-executing on
   first call.

**Access control lives in the tool layer, not the prompt.** Every tool receives the
authenticated `account_id` from a verified session token (see Auth below) as a first-class
parameter, independent of anything the model outputs. `query_account_data`,
`calculate_cancellation_or_credit`, and `create_escalation` all check the requested
order/ticket's `account_id` against the caller's session and refuse (`{"error": ...}`) on any
mismatch — the model cannot see or act on another customer's data no matter what it's asked to
do. This was verified directly: a valid session token for one account, used to request another
account's order via the API, is rejected by the tool, not just hidden by the UI.

**Confirmation before action** is likewise structural, not prompt-based: `create_escalation`
always writes a `pending` record and returns a preview + id; nothing is "confirmed" until a
separate, explicit `POST /actions/{id}/confirm` call is made — which only the frontend's
Confirm button triggers, after showing the user the proposed reason and action. The model has no
way to skip this step even if instructed to.

### Document and structured-data handling

- **Documents**: the 6 PDFs are parsed once at startup (`pypdf`), split into sections by
  heading, and indexed with a small hand-rolled TF-IDF + cosine-similarity search
  (`backend/app/documents.py`). Given the corpus is 6 short documents (~30 chunks total), a
  full embedding model / vector database would add deployment weight (a large model download,
  a hosted vector DB) without a real retrieval-quality benefit at this scale — this was a
  deliberate trade-off, not an oversight. Each chunk carries `status` (CURRENT/DEPRECATED),
  `doc_type`, and, for contracts, the owning `account_id`.
- The deprecated Support Policy v2 is **excluded from normal retrieval by default** (a
  dedicated `search_including_deprecated` function exists but isn't wired to a tool, since the
  assessment's docs don't call for showing deprecated content to customers).
- Contract chunks are filtered to the caller's own `account_id` at search time — a customer
  chatbot session for LumenWorks will never even retrieve Northstar's contract text.
- **Structured data**: the workbook is loaded once into pandas DataFrames
  (`backend/app/data_store.py`), read-only. All datetime columns are localized to the dataset's
  `Asia/Kolkata` timezone. "Now" for all time-based reasoning is hardcoded to the workbook
  README's stated snapshot time (`2026-08-16 11:00 IST`), not the wall-clock date, so answers
  are reproducible regardless of when the app is actually run.
- **Business rules** (`backend/app/business_rules.py`) encode the two customers' actual
  contract terms (Northstar's fee waiver + SLA table, LumenWorks' fixed credit + SLA table) as
  structured overrides, falling back to Support Policy v3 / SOP v4 defaults otherwise. This is
  a deliberate simplification for a fixed, tiny data pack (2 contracts): a system with more
  customers would need either structured contract metadata captured at contract-signing time,
  or a contract-specific extraction step — parsing money/SLA-critical numbers out of PDF text
  on every query via the LLM is the wrong reliability trade-off for numbers that drive fees and
  credits.

### Source reliability and conflict handling

Precedence is enforced in two places, redundantly, on purpose:

1. **In code** — `business_rules.py` always checks for an account-specific override before
   falling back to policy/SOP defaults; the deprecated policy file is never loaded into
   anything the calculator or default-SLA table can reach.
2. **In the system prompt** — for anything not covered by the deterministic calculator (e.g.
   general "what's your SLA policy" questions), the model is told the same precedence order and
   instructed to prefer its own retrieved contract over general policy, and to never treat a
   `historical_resolution` field (present on 2 of the 7 tickets, and deliberately wrong on both
   — see Product Note) as authoritative.

When data conflicts or is missing (e.g. `carrier_fault` unknown), both the calculator and the
prompt are explicit: don't guess, surface the uncertainty, and prefer proposing an escalation
over inventing an answer.

### Major trade-offs

| Decision | Reasoning |
|---|---|
| Manual TF-IDF instead of embeddings/vector DB | Corpus of 6 short docs doesn't need it; keeps the backend dependency-light and fast to deploy (no model download, no vector DB service). |
| Contract terms hardcoded as structured overrides rather than parsed live | Only 2 contracts exist in the pack; these are load-bearing numbers (fees, credits, SLA minutes) that must be exactly right, not left to LLM text extraction on every call. |
| Simplified business-hours calendar (Mon–Fri 09:00–18:00 IST, no holidays) | The SLA targets reference "business hours/days" without defining a calendar; a reasonable fixed assumption, documented rather than silently guessed. |
| In-memory conversation + actions store (JSON-lines log for durability) | Appropriate for a single-instance demo; a production deployment would use a real database and would need this to survive restarts/scale horizontally. |
| Mock auth via a signed-but-passwordless session token | The brief explicitly allows mocking authentication; the token's *integrity* (HMAC signature, tamper-evident) is real, only the identity-proofing step is mocked. |
| Internal dashboard is deterministic/rule-based, not LLM-generated | Reliability requirement from the brief itself ("a confidently incorrect answer... would quickly reduce adoption") — pattern detection that could hallucinate a false spike is worse than no detection. |

---

## Product Note

### Which additional problem I addressed

**Problem 1 (Proactive Issue Detection)**, via the `/internal` dashboard. I chose this over a
deeper Problem 2 build-out because Problem 2 (trust/reliability) is already load-bearing in the
*minimum requirements* — the brief explicitly asks the required chatbot to handle source
precedence, conflicts, and uncertainty — so the trust work is already threaded through
`business_rules.py`, the retrieval scoping, and the escalation-first system prompt described
above. Problem 1 is genuinely new surface area (an internal, cross-account, aggregate view) that
better demonstrates a second capability rather than restating the same one.

The dashboard currently flags: open tickets breached or within an hour of their SLA deadline
(using the same account/contract-aware SLA logic as the chatbot); tickets with
security/credential-exposure language (auto-P1 regardless of the SLA timer); tickets that
cluster to a known product issue (KI-208 bulk-upload, KI-211 webhook delay), including whether a
cluster spans multiple customers; and — specifically — tickets that *look* like a new incident
(SwiftShip still shows BOOKED after pickup) but fall inside KI-211's documented 20-minute
webhook-lag window, which are called out separately as "verify before treating as new" rather
than silently either ignored or falsely escalated.

### What I'd build next, prioritized

1. **Real identity + role-based access** — replace the mock login with real auth (e.g. an
   identity provider), and for the internal side, real staff roles/permissions instead of a
   single shared staff token. This is the single biggest gap between this demo and something I'd
   put in front of real customer data.
2. **Aggregate credit-cap tracking** — Northstar's ₹5,000/month service-credit cap can't
   currently be verified from the data pack (no running total exists); the calculator flags it
   as a caveat but can't enforce it. Needs a ledger of issued credits.
3. **Streaming responses** — the current chat call is request/response; for longer multi-tool
   answers, streaming the agent's progress (including live tool-use badges) would feel much more
   responsive.
4. **A real business calendar** — holidays, per-account working hours, not just a fixed
   Mon–Fri 9–6 assumption.
5. **Richer, still-deterministic clustering** on the insights dashboard — today it's keyword/known-issue matching; a next step would be lightweight text-similarity clustering of *new* (not-yet-known) recurring complaints, so genuinely novel spikes get caught too, not just ones matching an already-logged known issue.
6. **An internal chatbot** on top of the same tool layer, for staff to investigate across
   accounts (the brief allows either or both; I scoped to the customer-facing bot plus the
   dashboard, not a second full chatbot).

### What I intentionally left out

- An internal support/operations *chatbot* (as opposed to the dashboard) — out of scope for
  this submission's time budget; the tool layer and business rules are already reusable for one.
- Real payment/credit issuance — the system computes eligibility and amount and can escalate for
  a human to actually issue it; it never moves money.
- Persisted, cross-restart conversation history — conversations live in backend memory for the
  demo.
- A production-grade vector store — see the trade-offs table above.

### Success metric

**Percentage of customer chat sessions resolved without a human escalation being created**,
tracked against a secondary guardrail (customer-reported "this answer was wrong" rate on
resolved sessions, once feedback capture exists). Resolution rate alone can be gamed by an agent
that confidently answers everything; pairing it with an accuracy/complaint signal keeps the
metric honest to the brief's actual concern — an agent that resolves a lot of tickets *and* is
trusted, not just one that resolves a lot of tickets.

---

## AI Tool Usage

This project was built with **Claude Code**, used for the full build: reading and structuring
the assessment brief and data pack, designing the architecture, writing the backend (FastAPI
app, business rules, retrieval, agent loop, tools) and frontend (React/Vite chat UI and
insights dashboard), writing and running the `pytest` business-rule test suite, and running
local smoke tests (health check, login, access-control check, insights) against the live
backend and frontend dev servers.

Note this is separate from the *runtime* model choice: the chatbot itself runs on **Google
Gemini** (`gemini-2.5-flash` by default, via `google-genai`), not Claude — swapped in after
starting the build, since Google AI Studio currently offers a free API tier while Anthropic's
API requires a paid balance with no trial credits. Claude Code (the build tool) and Gemini (the
deployed agent's model) are unrelated choices; only the latter affects what the shipped app
actually calls at runtime.

## Demo video

Not included in this automated build — see the submission requirements for what to cover
(architecture, live demo, key decisions) when recording it.
