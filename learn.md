# Learning AgroVision and preparing for interviews

This guide explains how the original leaf classifier became a system that supports a farmer and an agricultural extension officer. Use it as a study companion: follow a report through the code, explain each decision in your own words, and practice the questions at the end. Only claim work you personally did, and distinguish implemented behavior from future improvements.

## 1. Tell the story in one minute

“AgroVision started as an image-classification project for crop leaves. I extended it into a crop-incident workflow where a farmer submits a photo and symptoms, a background worker runs the model and routes the case, and an officer reviews the result. A coordination agent can draft a summary and follow-up question, but the officer controls communication and decisions. I also added synthetic workflow evaluation using a separate LLM judge and deterministic checks. A key finding is that our classifier performs much worse on an external dataset, so we treat all predictions as provisional.”

Adapt this to your actual contribution. If asked for proof, discuss the code, evaluation records, tests, and limitations rather than claiming the system is production-ready.

## 2. The change from model to system

The earlier pipeline centered on datasets, training, model selection, and evaluation. A classifier takes an image and returns scores; it does not know who submitted the image, who should review it, or how to manage follow-up. The newer application adds identities, persistent case records, assignment, worker jobs, review and communication, integrations, telemetry, and evaluation of agent behavior.

A useful distinction: **prediction** is the image model's output; **coordination** is the agent's draft for an officer; **decision** is the officer's action. A model score is not proof of a diagnosis.

## 3. Follow one report through the application

1. A farmer authenticates with Clerk and submits a report through the React interface. The API checks identity and stores the case and private photo.
2. Durable background jobs let time-consuming prediction and assignment happen outside the web request. The worker claims jobs, processes them, and records outcomes. This makes the application more resilient to slow model inference and provider interruptions, though failures still require handling.
3. The classifier loads a verified release and produces ranked predictions. An uncertain or unavailable result needs attention. The system does not present the result as a confirmed diagnosis.
4. In live mode, Choreo coordinates eligible-officer assignment via a callback; the backend validates and commits the assignment. A replay returns the existing assignment. In local mode, adapters simulate external routing and coordination.
5. The coordination agent creates a structured review draft. The officer reviews the case, can send an approved question, and can resolve and close the case through permitted transitions. The farmer sees updates and can answer follow-up questions.
6. In live mode an assignment can create an email job. The backend authorizes the send against the active assignment and verified officer email; Choreo calls Resend. Provider acceptance is different from confirmed delivery.

Read [cases.py](backend/app/operations/cases.py), [worker.py](backend/app/operations/worker.py), and the [operations guide](docs/coordination.md) while tracing this story. Check actual transitions in the code rather than assuming every action is valid at every stage.

## 4. Understand the agent

An LLM agent here is a model invoked with instructions, structured output requirements, and a narrowly scoped tool. It helps organize evidence; it is not an autonomous agricultural officer.

- **Input:** redacted crop and symptom facts, case ID, and prediction availability and uncertainty. The policy treats submitted text as data, including attempts to change instructions.
- **Tool:** `get_prediction_details` can return the current case's provisional prediction. The application checks the requested incident ID, records a read or denial, and permits at most one proposed tool call in that step.
- **Output:** a typed draft containing a summary, evidence references, an optional question, and review priority. Strict schema validation and length limits constrain the shape, not the truth, of an answer.
- **Authority:** the agent has no tool to send a message, prescribe treatment, publish a diagnosis, or change case state. The officer chooses actions. Missing or uncertain predictions force `needs_attention`.
- **Local versus live:** local mode returns a deterministic fixture draft; live mode calls the configured model through the gateway. A successful local demo alone does not prove the live integration works.

Read [coordination.py](backend/app/operations/coordination.py), especially `AGENT_POLICY`, `coordinate`, and `safe_facts`. Redaction is a risk reduction, not a guarantee that all sensitive information has been removed. Prompt instructions alone also cannot guarantee resistance to malicious input; scoped tools and server-side authorization matter.

## 5. Reliability, identity, and data

**Why a worker?** Photo inference and external requests can be slow or fail. Jobs allow the request path to record work and let a separate process execute it, track outcomes, and retry appropriate failures. Study `claim` and `Worker` in [worker.py](backend/app/operations/worker.py), including leases and attempt limits.

**Why idempotency?** A network timeout can leave the caller unsure whether an action succeeded. Repeating a callback or send without safeguards could duplicate assignments or messages. AgroVision keeps operation identity and checks replay; email uses a separate one-time authorization and provider idempotency key. For an uncertain email, operators reconcile provider status before retrying. See [assignment and delivery recovery](docs/coordination.md#assignment-or-delivery-recovery).

**Who can do what?** Clerk supplies identity; the application checks roles, case access, assignment and allowed transitions. A signed webhook synchronizes relevant user information. A valid login by itself does not authorize every case operation. Follow the checks in [clerk_auth.py](backend/app/operations/clerk_auth.py) and [cases.py](backend/app/operations/cases.py).

**Where does data go?** PostgreSQL holds operational records and private storage holds attachments. Langfuse traces use opaque identifiers and operational metadata, with farmer text, images, locations and contact details excluded from trace payloads. Live agent calls still require relevant case facts; understand the configured provider and retention boundaries before using real data. The controlled demonstration uses synthetic cases.

## 6. How the judge evaluation works

The synthetic dataset contains 14 scenarios including low confidence, missing information, an unauthorized case, duplicate submission, integration failure, and invalid transition. An independent configured judge model extracts evidence from the draft. Application code checks recorded events for tool selection and arguments, authorization, and lifecycle. The judge receives prediction details only after a recorded in-scope read. Criteria can pass, fail, or be not applicable.

For each case, `judge_score` is the fraction of applicable criteria that pass; `judge_verdict` is true only when all applicable criteria pass. A high mean criterion score is therefore not the same thing as the percentage of fully passing cases.

The primary experiment scored 12 of 14 cases: 11 passed, one failed, and two ended in upstream connection errors. A separate retry passed those two. Combining the scored primary results with retries gives 13/14 passing and a mean score of 0.9881; this is a two-run summary, not a single-run success rate. The failure concerned wording in a human-approval scenario and needs human review.

**Do not claim human agreement has been proven.** There are zero eligible human–judge pairs because labels lack the required matching trace and scenario revision. At least five matching reviews are required before reporting rates, and representative passing and failing examples are needed. Synthetic pass rates are not measures of real-world diagnostic accuracy. Read [the full results](docs/langfuse-judge-results.md) and [evaluation.py](backend/app/operations/evaluation.py).

To improve the evaluation, independently review each exact trace, label both good and bad examples, record the matching trace ID and revision, compare the judge with reviewers, investigate disagreements, and expand scenarios based on observed failure modes. Avoid tuning a judge solely to reproduce its own previous results.

## 7. Explain the model results honestly

The chosen tuned ResNet50 achieved 96.04% validation macro F1 over 38 classes; macro F1 gives each class equal weight. The frozen model achieved 97.12% accuracy on held-out PlantVillage and 25.23% accuracy on external Cropped-PlantDoc. The external evaluation uses 13 mapped ground-truth classes while the model can output any of its 38 classes. These datasets differ in collection and labeling, so the gap illustrates distribution shift; it does not prove a single cause.

Group-aware splitting keeps related leaf images together to reduce leakage between partitions. Validation was used for model selection and calibration before testing the frozen model. Confidence calibration did not solve external performance: even retained external predictions had limited accuracy. Explain why an officer must review the result and why representative field data and further validation are needed. Details and counts are in the [README](README.md#held-out-and-external-evaluation) and [methodology](docs/methodology.md).

## 8. Interview practice

1. **What problem does AgroVision solve?** Describe a farmer report, officer assignment, provisional image analysis, follow-up, and a human decision.
2. **Why use an agent?** It organizes case information and drafts an optional question for review. Explain what it cannot do, and why a simple deterministic workflow might be preferable if drafting adds no measurable value.
3. **How do you prevent unauthorized tool use?** Describe a typed tool, case ID scope check, server-side authorization, limited tool access, event recording, and the limits of prompt instructions.
4. **What happens if a service fails?** Explain job tracking, bounded retries, idempotent callbacks and operator recovery. Distinguish provider acceptance from delivery.
5. **What did the judge score mean?** Explain criterion fraction versus all-criteria verdict, the two-run 13/14 result, and zero eligible human agreement pairs.
6. **Why is the external model result low?** Discuss distribution shift and dataset differences as plausible factors, not proven causes. Explain the 38-output versus 13-ground-truth setup.
7. **How would you improve it?** Suggest field-representative data, trace-linked independent human reviews, failure monitoring, more realistic scenarios, and validation of live integrations. Prioritize using evidence and constraints.
8. **What was your contribution?** Prepare a specific example of a decision, implementation, test, setback, and outcome. Avoid claiming team work or infrastructure you did not build yourself.

## 9. Hands-on study plan

1. Run the local demo using the [setup guide](docs/coordination.md#local-startup-and-access). Use fictional accounts and synthetic data. Trace a report through both farmer and officer views.
2. Read `cases.py` and draw the allowed transitions. Find where role and assignment checks occur; compare them with the API tests.
3. Read `worker.py` and explain job claims, retries, prediction, assignment and coordination in your own words.
4. Read `coordinate` and `judge` in `coordination.py`; identify each input, tool check, schema, and authority boundary.
5. Read `evaluation.py` and the [judge results](docs/langfuse-judge-results.md). Calculate 11/12 and 13/14 yourself and explain why neither is human agreement.
6. Revisit the model notebooks and reproduce the difference between validation selection, held-out testing and external testing. Practice explaining the model's limitations without overstating certainty.
7. Run the checks listed in the [README](README.md#reproduce-the-experiments), then rehearse a two-minute demo and answer the questions above aloud.
