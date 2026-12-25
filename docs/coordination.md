# AgroVision controlled demonstration

Use fictional accounts and synthetic cases. The farmer submits a photo and symptoms, then
follows updates in AgroVision. Choreo picks an eligible officer from the ordered demonstration
roster and calls the application to commit the assignment. The existing classifier returns
provisional scores. A coordination draft can help the officer frame a question. The officer
chooses what to send and decides the outcome of the case.

## Local startup and access

1. Start Docker Desktop in Linux container mode. Add a generated `POSTGRES_PASSWORD` to
   `.env`, using URL-safe characters for the default DSN. `.env.example` lists the available
   configuration. Use `AGROVISION_DATABASE_URL` for an explicitly encoded or managed DSN.
2. Follow the [README steps](../README.md#run-agrovision-locally) to mount the verified
   ResNet50 release and start Compose. The migration job applies Alembic before the application
   starts, and both the database and private attachments have named volumes.
3. Complete [Clerk setup](#set-up-clerk) and add an officer to the routing roster.
4. Open [AgroVision](http://localhost:8080), choose **Report a crop issue**, and create a farmer
   account. Submit a synthetic case. In a separate browser profile sign in as the officer.
   Start review, send a follow-up question, answer as the farmer, then publish the officer's
   decision. Check the farmer timeline and notification inbox. Local mode uses the mounted
   model and simulated assignment and coordination.

The internal `GET /api/v1/ready` reports the database and model details. Before a release demo,
check `fixture: false` and confirm the expected `model_version` from inside the backend
container. The public web proxy serves the report workflow and blocks diagnostic routes.

## Set up Clerk

1. Create a Clerk application. For testing, use a Development instance. Enable email sign-up and
   email verification in Clerk. Use the same Clerk instance for the publishable key, issuer, and
   webhook. [Clerk React setup](https://clerk.com/docs/react/getting-started/quickstart)
2. In the project's ignored `.env` for Compose, or your deployment settings, configure:

   | Variable | Value |
   | --- | --- |
   | `VITE_CLERK_PUBLISHABLE_KEY` | The publishable key from Clerk's **API keys** page. This value is public and is set when the frontend is built. |
   | `CLERK_ISSUER` | The HTTPS origin of the instance's Frontend API under **Domains** in Clerk, for example `https://example.clerk.accounts.dev`. Use the Clerk host, with no path. |
   | `CLERK_AUTHORIZED_PARTIES` | Exact origins used in the browser, comma-separated without trailing slashes. `http://localhost:8080` and `http://127.0.0.1:8080` are separate origins, and the local template allows both. Include the tunnel origin if users open the app through it. |
   | `CLERK_WEBHOOK_SIGNING_SECRET` | The signing secret for the specific webhook endpoint in the next step. Put this only in the backend secret store or ignored local `.env`. |

3. In Clerk **Webhooks → Add Endpoint**, use
   `https://<agrovision-host>/api/v1/webhooks/clerk` and subscribe to `user.created`,
   `user.updated`, and `user.deleted`. For localhost, forward an HTTPS tunnel to port
   `8080` and use the tunnel hostname in the endpoint URL. Copy the endpoint's signing secret
   into the backend configuration. [Clerk webhook setup](https://clerk.com/docs/guides/development/webhooks/syncing)
4. Back up the existing database before upgrading. Run `docker compose up -d --build` to apply
   the Alembic migration and build the frontend with its Clerk key. The migration keeps case
   records and identifiers, disables legacy demo users, and removes local passwords and sessions.
   A Clerk account with a matching email starts with its own identity. Recovering access to
   historical demo cases requires an explicit account migration.
5. Open `/incidents/sign-up` and create your farmer and officer accounts. In Clerk **Users**,
   select the officer, open **Metadata**, and set **Public metadata** to include
   `{"role":"officer"}`. An absent or null role is a farmer. Officer access starts after
   the signed update is applied. Check Clerk's webhook deliveries for a `204` if the app stays
   on account setup, and replay a failed delivery after correcting its configuration. For users
   created before the webhook was configured, trigger a profile update in Clerk to sync them.
6. For a single-officer installation, set `AGROVISION_SINGLE_OFFICER_FALLBACK=true` on the backend
   and worker. A sole active officer with no roster entries can then receive reports for any crop.
   Explicit crop restrictions still apply. With multiple active officers, configure the roster.
   Copy the officer's Clerk user ID and configure their routing. For example, use the same ID
   for a specific crop and as a fallback, or use a second officer for the fallback:

   ```powershell
   docker compose exec worker python -m app.operations.operator roster --officer user_REPLACE_ME --crop tomato --priority 10
   docker compose exec worker python -m app.operations.operator roster --officer user_REPLACE_ME --crop '*' --priority 100
   ```

## Deploy the Choreo integrations

1. Build `integrations/choreo` with `bal build` using the recorded Ballerina version. Import
   that package into Choreo Integration as an HTTP API and deploy it to a development environment.
   Configure API key protection. The build uses [Integration as API](https://choreolabs.com/documentation/integration/latest/get-started/quickstarts/build-integration-api/)
   and the [Resend email API](https://resend.com/docs/api-reference/emails/send-email).
2. Set `backendBaseUrl` to the reachable HTTPS AgroVision ingress. Map `callbackKey` to the
   backend's `AGROVISION_CALLBACK_KEY` secret. In **Development → Configure**, set
   `publicBaseUrl` to the external HTTPS origin of the web app without a trailing slash.
   Use the tunnel origin if it serves the app on port 8080. Include that origin in
   `CLERK_AUTHORIZED_PARTIES` when signing in through it.

   - In Resend **API Keys**, create a key with **Sending access**. Store it in Choreo as
     `resendApiKey` using the padlock. [Resend key permissions](https://resend.com/docs/dashboard/api-keys/permissions)
   - The default `resendFrom` is `AgroVision <onboarding@resend.dev>`. The assigned officer's
     verified primary Clerk email must match the Resend account email for this sender.
     To reach other officers, verify a domain in Resend and set `resendFrom` to an address
     on that domain. [Resend test domain](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain)
   - Remove obsolete email settings and secrets from the Choreo environment. Deploy the new
     integration and upgrade the application together with submissions paused. Back up the
     database and attachments first. Run `docker compose up -d --build` for the app.
     Migration `0003_assignment_email` preserves delivery history and retires old jobs.
     Trigger a fresh Clerk profile update for each existing officer and confirm a signed
     `user.updated` delivery returned 204. This syncs the primary address verification status.
3. Set `AGROVISION_MODE=live` in the application. Set `AGROVISION_CHOREO_URL` to the deployed
   base URL including the service base path, `AGROVISION_CHOREO_KEY` to the integration API key,
   and `AGROVISION_CHOREO_KEY_HEADER` to the configured header if it differs from `X-API-Key`.
   Expose the web proxy through a TLS ingress for the demonstration. PostgreSQL and the model
   worker are internal. The API authenticates callbacks independently of web sessions.
   Use `AGROVISION_MIGRATION_DATABASE_URL` for the schema owner and
   `AGROVISION_DATABASE_URL` for a role granted only the required operational table and
   sequence access. Inject both DSNs as environment secrets.
4. Provision the Choreo AI Gateway runtime and OpenAI provider in the chosen organization.
   Create separate application routes or credentials for the agent and judge. Configure
   `AGROVISION_AGENT_*` and `AGROVISION_JUDGE_*` values with the HTTPS base URLs, model IDs, and
   gateway keys. Use the base path that precedes `/chat/completions`. Set each
   `AGROVISION_AGENT_GATEWAY_KEY_HEADER` and `AGROVISION_JUDGE_GATEWAY_KEY_HEADER` to the header
   listed in its deployed gateway route's **Security** settings, such as `API-Key`.
   Both default to `X-API-Key`. Enable authentication and
   token limits at the gateway. Check strict JSON responses, the agent's read tool, denied calls,
   and limits on the deployed route. [OpenAI gateway configuration](https://choreolabs.com/documentation/bijira/cloud/ai-gateway/llm/quick-start-guide/)
5. Submit a new report as a farmer. Verify the officer's in-app assignment, the Resend
   message ID in the worker status, and the email in the officer's inbox. Open **Review report**
   and confirm Clerk returns the officer to that report after sign-in.

Keep external credentials in the environment secret stores. The repository supplies the workflow
package and application settings. Deployment still depends on a connected project, account
entitlements, network reachability, and provisioned AI Gateway, Resend, and Langfuse credentials.
The application uses a case-scoped OpenAI read tool. An independent MCP client can be added
when there is a verified use case for it.

## Assignment emails

In live mode the Choreo assignment callback commits the assignment, in-app notices and one
email job per report in the same transaction. Replaying that callback returns the original
assignment. Local mode, unassigned reports, previous assignments, farmer replies, follow-up
questions and review decisions generate no assignment emails.

The worker calls `/officerEmail` with the job ID, report ID and lease token. Choreo requests
one-time authorization at `/api/v1/internal/workflow/assignment-email`. The backend checks
the active assignment, officer role and verified primary Clerk email at send time. Choreo
posts HTML and plain text to Resend with the operation ID as an idempotency key. The message
includes the reference and a protected report link. The photo, symptoms and location stay in
AgroVision. A `done` job with a provider message ID means Resend accepted the message. Check
Resend for delivery or bounce events. The report stays assigned throughout.

## Assignment or delivery recovery

```powershell
docker compose exec worker python -m app.operations.operator status <incident-id>
docker compose exec worker python -m app.operations.operator retry-assignment <operation-id>
```

When a case is awaiting assignment, check the roster and the Choreo callback before retrying.
The retry uses the original operation ID, and the backend allows only an eligible officer and
one active assignment. Check `officer_email_unavailable` against the officer's Clerk profile.
For `resend_http_403`, check the sender, account address and key permissions. The worker
retries transient failures before authorization up to four total attempts. If delivery is
uncertain, check Resend and the officer's inbox first. Record confirmed receipt with
`reconcile-email <operation-id> received`. Use
`reconcile-email <operation-id> confirmed-unsent` after establishing that the provider did not
accept the first attempt. One-time email authorization is stored before dispatch.

If the worker reports `model_unavailable`, verify the mounted release and restart the backend
and worker with a non-fixture model. For an open report, use
`docker compose exec worker python -m app.operations.operator retry-prediction <operation-id>`
with the failed prediction job ID. A successful retry refreshes the existing review notes.

## Langfuse evaluation and manual labels

Set the HTTPS `AGROVISION_LANGFUSE_URL` and its project key pair. Worker traces have opaque case
IDs, job codes, model/prompt identifiers, token usage, and timings. The worker keeps farmer
text, images, location and contact details out of trace payloads. Control data retention and
telemetry key permissions at the project level. The evaluator uses a separate configured OpenAI
model through AI Gateway. The judge extracts evidence from the draft for decision, grounding,
and escalation checks. It sees prediction details only after a recorded in-scope read.
AgroVision checks tool selection, arguments, authorization, and lifecycle against recorded
events. The score is the fraction of applicable criteria that pass.

```powershell
docker compose exec worker python -m app.operations.evaluation seed
docker compose exec worker python -m app.operations.evaluation run demo-v1 /tmp/demo-v1.json
docker compose cp worker:/tmp/demo-v1.json ./state/demo-v1.json
docker compose exec worker python -m app.operations.evaluation compare /tmp/demo-v1.json
```

Use a dataset-writing credential only for `seed`. The runner needs dataset reads, experiment
traces and score writes. New scenarios start with `metadata.human_verdict: null`. In the
Langfuse dataset, open an item and inspect the experiment trace from the manifest. Edit the
following fields in Metadata.

- Set `human_verdict` to the JSON Boolean `true` or `false` using your own judgment.
- Set `reviewed_trace_id` to that execution's trace ID and `reviewed_scenario_revision` to the
  manifest revision. Optionally add `human_notes`, `review_status`, `reviewed_at`, and `reviewed_by`.

Keep `null` for unreviewed executions. The comparator checks the trace and revision and reports
agreement, accuracy, precision, recall, F1, confusion matrix and category and criterion counts.
Report counts below five matching human reviews. Rates at that sample size or with an undefined
denominator have a null value. A new run gets a new trace and requires its own review.
The [Langfuse dataset editor](https://langfuse.com/docs/evaluation/experiments/datasets) and
[experiment API](https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk) document
the supported workflow.

## Verification

- Backend unit and API checks run with `uv run --locked --extra cpu pytest -q`.
- In `frontend`, run `npm test` and `npm run build`. Set `AGROVISION_E2E_URL` and the
  `AGROVISION_E2E_FARMER_EMAIL`, `AGROVISION_E2E_FARMER_PASSWORD`, `AGROVISION_E2E_OFFICER_EMAIL`,
  and `AGROVISION_E2E_OFFICER_PASSWORD` values for the synced Clerk accounts, then run
  `npm run test:e2e`. Use a dedicated Clerk test instance with email and password sign-in.
  The authenticated browser test skips without the account credentials. Optionally set `AGROVISION_E2E_CHANNEL=msedge` to use an installed Edge.
- Before the live demo, rerun the workflow with the real release and live Choreo callback,
  verify the officer's email receipt, run the strict agent and judge requests, manually edit a Langfuse
  verdict as Boolean false, and verify it is excluded from judge input and preserved after reruns.
  Repeat a submitted event and rehearse a failed assignment. Confirm existing case reads remain
  available during a provider interruption.

The local verification used Compose PostgreSQL, the verified ResNet50 release, and a real
browser to submit a case, complete officer review and follow-up, and inspect its notifications.
It used local assignment and coordination adapters. The Choreo Ballerina package compiled,
and API tests checked callback replay and one-time email authorization. Gateway schema and
tool handling were checked with a simulated endpoint. Cloud deployment, Resend delivery, and
Langfuse labeling remain live acceptance checks.

## Back up and recover

Pause ingress writes and drain the worker before taking a paired PostgreSQL and attachment backup.
Use `pg_dump -Fc` inside the database container and `tar -C /attachments -czf ... .` inside the
backend container. Copy the two files out of the containers and store them with restricted
access. For a restore drill, start an isolated database and attachment volume, restore the
custom-format dump with `pg_restore --no-owner`, restore attachment objects by their original
keys, and inspect a synthetic case through the API. Keep the model archive and its release
metadata with the deployment record. The original model artifacts and MLflow history have their
own backup and distribution terms.
