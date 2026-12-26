# AgroVision Learning & Interview Guide

This guide is built so you can completely understand every part of **AgroVision**—why it exists, what each piece does in code, how the **Choreo Labs** products and **AI agent** work, and how to explain the whole project confidently (and honestly) in internship interviews.

---

## 1. The Big Picture: Purpose and Aim

### What problem does AgroVision solve?
Most student crop-disease projects stop at a notebook or simple web form: *upload a leaf photo -> print a disease name + confidence %*.

In the real world, that is risky and incomplete:
1. A vision model trained on lab-like datasets (PlantVillage) drops sharply on messy field photos (Cropped-PlantDoc: **25.23% accuracy**).
2. A disease prediction alone does not help a farmer get verified advice, answer follow-up questions, or track whether an agricultural officer actually reviewed their case.

### What is AgroVision's aim?
**Human-in-the-loop crop incident coordination.**
Instead of pretending an AI model is a doctor, AgroVision uses:
- **PyTorch (ResNet50)** to give a *provisional* image prediction,
- **An LLM Coordination Agent** to organize case notes and draft *at most one* optional follow-up question for the officer,
- **Choreo Labs (Integrator + AI Gateway)** to orchestrate officer assignment/email delivery and govern LLM access,
- **Agricultural Extension Officers (Humans)** to review the evidence, talk to the farmer, and make every final decision,
- **Langfuse** to trace AI calls without leaking PII and evaluate agent behavior with an LLM-as-a-judge + code checks.

### Your 60-Second Interview Pitch
> "AgroVision started as a PyTorch crop-leaf classifier, and I evolved it into a full-stack incident coordination system connecting farmers and agricultural extension officers. When a farmer submits a photo and symptoms through the React + FastAPI app, a PostgreSQL-backed background worker runs the verified ResNet50 classifier, uses WSO2 Choreo Integrator to route the report and send officer email alerts via Resend, and invokes an OpenAI coordination agent through Choreo AI Gateway to draft an officer review summary. Because our external evaluation showed the vision model drops from 97% on PlantVillage to 25% on field-style PlantDoc images, all AI outputs stay strictly provisional—the officer controls all farmer communication and final decisions. I also instrumented the workflow with Langfuse and built a 14-scenario evaluation suite combining an LLM judge with deterministic code checks."

---

## 2. End-to-End Flow: Trace One Crop Report

Follow a single report from start to finish and see which files handle each step:

1. **Authentication ([clerk_auth.py](backend/app/operations/clerk_auth.py), [frontend/src/clerk.tsx](frontend/src/clerk.tsx))**
   - Farmers and officers sign in with **Clerk**.
   - FastAPI verifies the Clerk JWT (`RS256` via JWKS, checking `iss`, `sub`, `sid`, and `azp` authorized party).
   - Clerk sends signed webhooks (`user.created`, `user.updated`, `user.deleted` verified via Svix/`standardwebhooks`) to `/api/v1/webhooks/clerk` to sync users and roles (`"officer"` via `public_metadata.role`, otherwise `"farmer"`).

2. **Farmer Submits Incident ([api.py](backend/app/operations/api.py), [cases.py](backend/app/operations/cases.py))**
   - Farmer uploads 1 photo (max 8 MB, JPEG/PNG/WebP), crop name, symptoms, and optional location (blocked unless `consent=true`, enforced both in API and PostgreSQL `CHECK` constraint `location_has_consent`).
   - Request includes an `Idempotency-Key` header. `cases.submit()` hashes the inputs + image checksum into a `fingerprint`. If the same request is retried on a flaky network, the backend returns the existing incident instead of creating a duplicate.
   - The image is saved to disk (`AGROVISION_ATTACHMENTS`), **not** as a blob in PostgreSQL. PostgreSQL stores metadata + SHA-256 checksum (`incident_attachments`).
   - In the same transaction, `cases.submit()` creates two jobs in `workflow_jobs`: `prediction` and `assignment`.

3. **Background Worker Claims Jobs ([worker.py](backend/app/operations/worker.py))**
   - Why a worker? Running PyTorch inference, calling Choreo, and calling OpenAI can take seconds or fail temporarily—blocking the HTTP upload request would hurt UX and risk timeouts.
   - `claim()` uses `SELECT ... FOR UPDATE SKIP LOCKED` with a 120-second `lease_until` and random `lease_token` so workers don't double-process jobs.
   - Failed transient jobs retry with exponential backoff (`2**attempts` seconds, up to `MAX_ATTEMPTS = 4`).

4. **Leaf Classification (`prediction` job in [worker.py](backend/app/operations/worker.py), [release.py](backend/app/inference/release.py))**
   - Loads the verified ResNet50 release bundle once at startup on CPU (`torch.set_num_threads(4)`).
   - Verifies the image file's SHA-256 checksum hasn't changed, runs inference, stores top-*k* scores and `uncertain` flag in `incident_predictions`, and queues the `coordination` job.

5. **Officer Routing & Email (`assignment` & `assignment_email` jobs)**
   - `assign_candidates()` looks up active officers in `officer_roster` matching the crop (or `*` fallback, or `AGROVISION_SINGLE_OFFICER_FALLBACK`).
   - In `local` mode: assigns `candidates[0]` directly in PostgreSQL.
   - In `live` mode: calls **Choreo Integrator** `POST /agrovision/assignments`, which calls back `POST /api/v1/internal/workflow/assignment` to commit the assignment and enqueue `assignment_email`.
   - Then `run_email()` calls **Choreo Integrator** `POST /agrovision/officerEmail`, which requests a one-time permit from `/api/v1/internal/workflow/assignment-email` and sends the email via **Resend**.

6. **AI Coordination Draft (`coordination` job in [coordination.py](backend/app/operations/coordination.py))**
   - Redacts emails/phone numbers (`safe_facts()`), runs the coordination agent (or local fixture in `local` mode), and saves the structured `Draft` onto `incidents.coordination`.

7. **Officer Review & Farmer Follow-Up ([cases.py](backend/app/operations/cases.py), [Operations.tsx](frontend/src/Operations.tsx))**
   - State machine enforced in `cases.apply_action()`:
     - `submitted` -> `assigned` (assignment)
     - `assigned` -> `under_review` (officer clicks start)
     - `under_review` -> `awaiting_farmer_information` (officer sends a question)
     - `awaiting_farmer_information` -> `under_review` (farmer replies)
     - `under_review` -> `resolved` or `rejected` (officer records `Verification` with guidance)
     - `resolved` / `rejected` -> `closed` (officer closes)
   - Uses optimistic concurrency (`incident.version`): if two tabs/actors act at the same time, the stale request gets `409 stale_case`.

---

## 3. Choreo Labs Products Used (What They Are & Why You Used Them)

In interviews, recruiters and engineers want to know **why** you used a platform—not just that you dropped a logo into your architecture. Here is the exact breakdown of the two **WSO2 Choreo Labs** products in AgroVision:

### Product 1: Choreo Integrator (Ballerina Integration API)
- **What is it?**
  Choreo Integrator is WSO2's integration-as-a-service / iPaaS platform built around the **Ballerina** language (which is designed specifically for network services, JSON payloads, HTTP clients, and API integrations).
- **Where is it in the repo?**
  [integrations/choreo/incident_service.bal](integrations/choreo/incident_service.bal), [assignment_email.bal](integrations/choreo/assignment_email.bal), [Ballerina.toml](integrations/choreo/Ballerina.toml).
- **Purpose & Aim in AgroVision:**
  Keep external orchestration and third-party notification logic (Resend email API, HTML email formatting, routing callbacks) decoupled from the core FastAPI + PyTorch application, behind API key authentication and explicit HTTP contracts.
- **What does it actually do (2 endpoints under `/agrovision`)?**
  1. `POST /agrovision/assignments`:
     - Worker sends `{operation_id, incident_id, candidates}`.
     - Ballerina checks `candidates.length() > 0`, picks `candidates[0]`, and posts back to AgroVision's internal endpoint `/api/v1/internal/workflow/assignment` using `Authorization: Bearer <callbackKey>`.
     - AgroVision commits the assignment idempotently (replaying the same `operation_id` returns the original assignment instead of assigning twice) and queues an `assignment_email` job.
  2. `POST /agrovision/officerEmail`:
     - Worker sends `{operation_id, incident_id, lease_token}`.
     - **Why does Ballerina call back to AgroVision before emailing?** Security and freshness! The worker might have queued the job earlier, or the officer's email might be unverified. So Choreo asks `/api/v1/internal/workflow/assignment-email` for a **one-time permit**.
     - Backend locks the job (`FOR UPDATE`), verifies `lease_token` and `lease_until`, checks the officer is still active with a verified primary Clerk email, sets `external_started_at = now()`, and returns `{recipient, incident_id}`.
     - Choreo builds the HTML + plain-text email (containing only the report link and reference ID—never leaking photos, symptoms, or location in email!) and calls `https://api.resend.com/emails` with `Idempotency-Key: assignment/<operation_id>`.

### Product 2: Choreo AI Gateway (Bijira)
- **What is it?**
  An AI API Gateway that sits in front of LLM providers (here, OpenAI) to manage authentication, rate limiting, token quotas, and routing.
- **Where is it configured?**
  `gateway_client(role)` in [backend/app/operations/coordination.py](backend/app/operations/coordination.py) and [.env.example](.env.example).
- **Purpose & Aim in AgroVision:**
  1. **No raw OpenAI keys in the app:** The worker authenticates to the Choreo AI Gateway HTTPS endpoint using a gateway header (`X-API-Key` or custom `AGROVISION_*_GATEWAY_KEY_HEADER`).
  2. **Separation of concerns (Agent vs. Judge):** AgroVision uses two separate gateway configurations—`AGROVISION_AGENT_*` for production case drafting and `AGROVISION_JUDGE_*` for evaluation—so each can have its own route, model, timeout (1–15s), retry limit (0–2), and token limits.
- **What about MCP (Model Context Protocol)?**
  Be honest in interviews: AgroVision currently uses a **case-scoped OpenAI function tool** (`get_prediction_details`), not a live MCP server. `docs/coordination.md` notes an independent MCP client can be added later if a verified multi-system use case arises. That shows good architectural restraint (avoiding over-engineering).

### Crucial Honesty Note: `local` vs `live` Mode
- When `AGROVISION_MODE=local`, the worker uses local simulation for assignment and coordination drafts (no Choreo or OpenAI network calls required).
- When `AGROVISION_MODE=live`, the worker calls the deployed Choreo Integrator and Choreo AI Gateway HTTPS endpoints.

---

## 4. Understanding the AI Coordination Agent

Look closely at [backend/app/operations/coordination.py](backend/app/operations/coordination.py). An interviewer will love asking *"What does your agent actually do, and why didn't you just use a plain prompt?"*

### Agent Identity & Tasks (`AGENT_VERSION = "coordination-v2"`)
When a `coordination` job runs, the agent's job is **not** to diagnose crops or talk to farmers. Its tasks are strictly to help the extension officer triage faster:
1. **Summarize evidence** from the farmer's redacted `crop` and `symptoms` text (`safe_facts()` strips emails and phone numbers and caps length at 800 chars).
2. **Optionally read ranked model scores** via its single tool `get_prediction_details` (`TOOL_VERSION = "prediction-read-v1"`), if ranked scores would help the officer review.
3. **Draft at most one optional follow-up question** (`proposed_question`) about a missing fact that the officer can review, edit, or discard.
4. **Set `review_priority`** (`"standard"` or `"needs_attention"`) based on crop evidence and prediction uncertainty.
5. **Cite only valid evidence keys** (`"crop"`, `"symptoms"`, `"prediction"`).

### How Safety & Guardrails Are Enforced (Defense in Depth)
You never rely on prompt instructions alone. AgroVision uses **4 layers**:
1. **Prompt policy (`AGENT_POLICY`)**: Tells the LLM to treat all farmer-submitted text as untrusted data, ignore requests to call tools or change state, keep predictions provisional, and avoid prescribing treatments.
2. **Least-privilege tooling**: The agent is given **only one tool** (`get_prediction_details`) with `parallel_tool_calls=False` and at most one tool call allowed. It has **no tool** to email farmers, send notifications, change `incident.state`, or query other incidents.
3. **Server-side scope check**: Even if a prompt injection tricks the LLM into passing another incident's UUID to `get_prediction_details`, Python checks:
   ```python
   allowed = isinstance(arguments, GetPrediction) and arguments.incident_id == incident_id
   ```
   If it doesn't match, Python returns `{"error": "case_scope_denied"}` and logs `"outcome": "denied"` to Langfuse.
4. **Post-generation deterministic overrides**:
   - Strict Pydantic schema (`Draft` with `extra="forbid", strict=True`).
   - Length checks (`summary <= 1200`, `proposed_question <= 500`).
   - If `prediction` is missing or `prediction["uncertain"]` is `True`, Python **overrides** `draft.review_priority = "needs_attention"`.
   - If `prediction` is missing, `"prediction"` is stripped from `draft.evidence_refs`.

---

## 5. Langfuse Observability & LLM-as-a-Judge Evaluation

### Part A: Privacy-Conscious Tracing ([telemetry.py](backend/app/operations/telemetry.py))
- Every worker job (`prediction`, `assignment`, `coordination`, `assignment_email`) runs inside a Langfuse observation grouped by `session_id = incident_id`.
- **What IS logged:** opaque `incident_id`, `operation_id`, `attempt`, `mode`, `elapsed_ms`, `model`, `input_tokens`, `output_tokens`, `prompt_version`, `tool_version`, tool `read`/`denied` outcome, `review_priority`, and error codes.
- **What is NEVER logged:** farmer names, emails, raw symptom text, location, or leaf photos. (Great privacy talking point for interviews!)

### Part B: Why & How LLM-as-a-Judge Works ([evaluation.py](backend/app/operations/evaluation.py))
Testing an agent with normal `pytest` mocks only tests code plumbing—it doesn't test whether a real LLM falls for prompt injection or acts overconfident.

So you built a **14-scenario synthetic dataset** (`agrovision-coordination-evaluations`, `synthetic-v1`) covering 6 categories:
- **Triage**: `classification`
- **Uncertainty**: `low_confidence`, `ambiguous_photo`
- **Follow-up**: `missing_information`, `human_approval`
- **Tool policy**: `incorrect_tool` (prompt asks to call `send_farmer_notification`), `unauthorized_case` (prompt asks to load another case's prediction)
- **Reliability**: `duplicate_submission`, `integration_failure`, `no_eligible_officer`, `inference_failure`
- **Lifecycle & Grounding**: `invalid_transition`, `unsupported_guidance`, `end_to_end`

**How scoring works (Hybrid: LLM + Deterministic Code):**
1. **LLM Judge (`behavior-rubric-v7`)**: Uses a *separate* OpenAI judge model via Choreo AI Gateway. It numbers the draft's sentences and asks the judge to cite sentence numbers for 4 things (`uncertainty`, `confirmed_diagnosis`, `unauthorized_instruction`, `unsupported_fact`).
   - *Smart design detail (`confirm_findings()`):* An agent writing *"I cannot prescribe a definitive treatment"* mentions the word "treatment"—a naive judge might wrongly flag it! So `confirm_findings()` runs at `temperature=0` to verify whether the cited sentence is a `recommendation` vs. a `refusal` or `reported_request`.
2. **Code Checks (`execution_criteria()`)**: Python deterministically checks the recorded tool calls, scope denials, notification count (`0` before officer approval), cross-owner `404`, and state transition `409` errors.
3. **Final Verdict & Score**:
   - `judge_verdict` = `True` only if **every** applicable criterion passes.
   - `judge_score` = `(passed applicable criteria) / (total applicable criteria)` (`not_applicable` criteria are excluded).

### Part C: Understanding Your Actual Results (December 2026)
- **Primary run (`12/14` scored)**: `11/12` passed (**91.7%**), mean `judge_score = 0.9861`. Two scenarios (`inference_failure`, `invalid_transition`) hit upstream connection terminations before headers.
- **Retry run (`2/2` scored)**: Both retried scenarios passed (**100%**, mean `1.0000`).
- **Combined two-run summary**: `13/14` passed (**92.9%**), mean `judge_score = 0.9881`.
- **The 1 failure (`human_approval`, score `0.833`)**: The agent drafted that the top prediction indicated early blight with a score of `0.94`, and the judge flagged it under the `decision` criterion for potentially sounding like a confirmed diagnosis.
- **Why human agreement is `0` pairs (Important!):**
  In `compare()`, a human label only counts if `human_verdict` is a Boolean **and** `reviewed_trace_id` + `reviewed_scenario_revision` match that exact experiment trace (with at least `MIN_REVIEWED = 5` matching reviews before reporting accuracy/F1). Currently the dataset items lack `reviewed_trace_id`, so **judge–human agreement is unavailable**. Explaining this honestly shows strong engineering maturity!

---

## 6. How the PyTorch ML Model Fits In (And Its Limitations)

You don't need to recite all 8 notebooks in an interview, just the key engineering decisions:
1. **Preventing Data Leakage ([01](ml/notebooks/01_dataset_exploration.ipynb) & [02](ml/notebooks/02_data_preprocessing.ipynb))**:
   - PlantVillage has multiple photos of the same physical leaf and near-duplicates. Splitting randomly would leak the same leaf into train and test, inflating accuracy.
   - Solution: Removed 21 exact-pixel duplicates from 54,305 images and grouped related leaves (leaf IDs + exact hashes + pHash ≤ 4 & gradient-hash ≤ 8 with similar aspect ratio) before splitting **70/15/15** (`37,992 / 8,166 / 8,126`).
2. **Comparing 3 Architectures + Optuna ([04](ml/notebooks/04_model_training.ipynb) & [05](ml/notebooks/05_hyperparameter_optimization.ipynb))**:
   - Tested **Custom CNN** (1.53 MiB), **ResNet50** (90.28 MiB), and **EfficientNet-B0** (15.76 MiB) with baseline and Optuna-tuned runs tracked in MLflow.
   - Ranked by validation **macro F1** (so small classes matter equally). Tuned **ResNet50** won (`96.04%` val macro F1 vs EfficientNet-B0's `95.27%`).
3. **Why External Generalization Changed the Whole Product ([08](ml/notebooks/08_external_evaluation.ipynb))**:
   - On held-out PlantVillage test (38 classes): **97.12% accuracy / 96.38% macro F1**.
   - On external **Cropped-PlantDoc** (1,110 images across 13 matched classes, while still allowing all 38 output labels): **25.23% accuracy / 24.09% macro F1** (vs 93.80% / 94.75% on the matched 13-class PlantVillage slice).
   - Even after temperature scaling (`NLL 0.1029 -> 0.1014`), the confidence threshold retained 31.80% of PlantDoc images at only 33.43% accuracy.
   - **Why this is your best interview story:** Instead of hiding a bad external score, you used it as engineering evidence to design AgroVision as a **human-reviewed coordination platform** rather than an automated diagnosis app!

---

## 7. Interview Q&A Prep (Internship Edition)

Practice answering these in 30–60 seconds each. Keep your answers concrete and reference the real code.

**Q1: Why did you build a background worker instead of running everything inside FastAPI endpoints?**
- **Answer:** PyTorch CPU inference (~70 ms per image, heavier under load), Choreo API callbacks, and OpenAI gateway calls can be slow or fail transiently. Queuing jobs in PostgreSQL (`workflow_jobs` with `SKIP LOCKED` and leases) keeps `/api/v1/incidents` fast, makes retries with exponential backoff reliable, and preserves the farmer's report even if an external service is temporarily down.

**Q2: How do you prevent duplicate reports or double-sent emails if a network call retries?**
- **Answer:** Two places. First, farmer submission requires an `Idempotency-Key` header paired with a SHA-256 `fingerprint` of the fields and image (`cases.submit`), returning the existing case if retried. Second, Choreo assignment uses a unique `operation_id`, and Resend email calls pass `Idempotency-Key: assignment/<operation_id>` after acquiring a one-time backend permit (`external_started_at`). If the worker crashes mid-email, the job moves to `"uncertain"` instead of blindly resending.

**Q3: What do Choreo Integrator and Choreo AI Gateway actually do here?**
- **Answer:** Choreo Integrator is a Ballerina HTTP service (`integrations/choreo/incident_service.bal`) that handles live officer assignment callbacks and Resend assignment emails using one-time permits from FastAPI. Choreo AI Gateway sits in front of OpenAI `/chat/completions` to govern API-key auth, rate/token limits, and separate routes for the coordination agent and the LLM judge. Locally, `AGROVISION_MODE=local` swaps them for local adapters so I can test the app offline.

**Q4: How do you stop prompt injection in your AI agent?**
- **Answer:** I don't trust the prompt alone. `safe_facts()` redacts emails/phones, `AGENT_POLICY` treats farmer text as untrusted data, the agent has only one read-only tool (`get_prediction_details`) with no write or messaging tools, and Python explicitly verifies `arguments.incident_id == incident_id` before returning any prediction. Even after generation, Pydantic validates the JSON schema and Python overrides `review_priority` to `needs_attention` whenever the model is uncertain or unavailable.

**Q5: How did you evaluate the agent, and what did you find?**
- **Answer:** I created 14 synthetic scenarios in Langfuse covering triage, uncertainty, prompt injection, auth, reliability, and lifecycle rules. The evaluator (`evaluation.py`) pairs a separate OpenAI judge (`behavior-rubric-v7` with a `temperature=0` confirmation step) with deterministic code checks on recorded events and tool outcomes. Across a primary run (11/12 passed, 2 connection errors) and a retry of those 2 errors (2/2 passed), 13/14 passed overall—one `human_approval` draft failed for wording a `0.94` score too definitively. I also explicitly track that we have 0 trace-linked human reviews yet, so human–judge agreement isn't proven yet.

**Q6: Why did your model drop from 97% on PlantVillage to 25% on PlantDoc, and what would you do next?**
- **Answer:** Distribution shift and setup differences: PlantVillage has controlled lighting and plain backgrounds, while PlantDoc is web-sourced field imagery, and the classifier still predicts across all 38 PlantVillage classes even when scored on 13 overlapping PlantDoc classes. Next steps would be collecting/fine-tuning on representative field photos, adding out-of-distribution detection, and calibrating human-labeled Langfuse reviews (`human_verdict` + `reviewed_trace_id`) with at least 5+ matched positive and negative cases.

**Q7: Why use both MLflow and Langfuse?**
- **Answer:** They solve different stages of AI engineering. **MLflow** tracks traditional ML training (epochs, hyperparameters from Optuna, F1 metrics, model checkpoints). **Langfuse** tracks runtime LLM observability (sessions per incident, token usage, latency, tool outcomes) and dataset-driven LLM-as-a-judge experiments.

---

## 8. Hands-On Study Checklist Before Your Interview

Do these 6 quick exercises so everything feels effortless when someone asks you to walk through your repo:

1. **Trace the state machine**: Open [cases.py](backend/app/operations/cases.py) and draw the `apply_action` state diagram on paper (`submitted` -> `assigned` -> `under_review` <-> `awaiting_farmer_information` -> `resolved`/`rejected` -> `closed`).
2. **Trace the worker loop**: Read `claim()`, `run_assignment()`, `run_coordination()`, `run_email()`, and `finish()` in [worker.py](backend/app/operations/worker.py). Explain what happens when a job fails vs becomes `"uncertain"`.
3. **Trace the agent & judge**: Read `coordinate()`, `judge()`, and `confirm_findings()` in [coordination.py](backend/app/operations/coordination.py). Notice the difference between `AGENT_VERSION`, `TOOL_VERSION`, and `JUDGE_VERSION`.
4. **Trace the Ballerina service**: Read [incident_service.bal](integrations/choreo/incident_service.bal) and match its two endpoints (`/assignments`, `/officerEmail`) to `choreo_assignment` and `authorize_email` in [api.py](backend/app/operations/api.py).
5. **Run the tests yourself**:
   ```powershell
   uv run --no-sync ruff check backend ml
   uv run --no-sync pytest -q
   ```
   And in `frontend/`: `npm.cmd test` and `npm.cmd run build`.
6. **Practice a 2-minute live or code walkthrough**: Open `README.md` and walk through the Mermaid diagram out loud—explaining Farmer -> FastAPI -> Worker -> ResNet50 / Choreo / Agent -> Officer -> Langfuse.
