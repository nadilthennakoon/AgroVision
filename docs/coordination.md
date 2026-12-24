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
6. Copy the officer's Clerk user ID and configure their routing. For example, use the same ID
   for a specific crop and as a fallback, or use a second officer for the fallback:

   ```powershell
   docker compose exec worker python -m app.operations.operator roster --officer user_REPLACE_ME --crop tomato --priority 10
   docker compose exec worker python -m app.operations.operator roster --officer user_REPLACE_ME --crop '*' --priority 100
   ```

## Deploy the Choreo integrations

1. Build `integrations/choreo` with `bal build` using the recorded Ballerina version. Import
   that package into Choreo Integration as an HTTP API and deploy it to a development environment.
   Configure API key protection. The build uses [Integration as API](https://choreolabs.com/documentation/integration/latest/get-started/quickstarts/build-integration-api/)
   and the [Ballerina email library](https://central.ballerina.io/ballerina/email/latest).
2. Set `backendBaseUrl` to the reachable HTTPS AgroVision ingress. Map `callbackKey` to the
   backend's `AGROVISION_CALLBACK_KEY` secret. Set `publicSignInUrl` and the designated
   `sandboxRecipient` in **Development → Configure**. Configure one email transport.

   - **Mailtrap Sandbox via HTTPS.** In Mailtrap, open **Email Testing → Sandboxes**, select the
     inbox, and copy the number at the end of the API send endpoint from **Integration → API**.
     Set it as `mailtrapSandboxId` in Choreo. Create a token with access to that sandbox in
     Mailtrap **Settings → API Tokens**. Save it using the Choreo padlock on
     `mailtrapApiToken`. Setting these two values selects the HTTPS transport.
     [Mailtrap Sandbox API](https://docs.mailtrap.io/developers/email-sandbox/send-test-emails/send-email-including-templates)
   - **SMTP.** Set `smtpHost`, `smtpPort`, `smtpUsername`, and `smtpPassword`. The transport
     defaults to implicit TLS on port 465. For STARTTLS, set `smtpImplicitTls=false` and use the
     provider's port. With Mailtrap Sandbox SMTP, use `2525` with STARTTLS.
     [Mailtrap SMTP settings](https://mailtrap.io/fake-smtp-server/)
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
   gateway keys. Use the base path that precedes `/chat/completions`. Enable authentication and
   token limits at the gateway. Check strict JSON responses, the agent's read tool, denied calls,
   and limits on the deployed route. [OpenAI gateway configuration](https://choreolabs.com/documentation/bijira/cloud/ai-gateway/llm/quick-start-guide/)
5. Set `AGROVISION_SANDBOX_EMAIL_ENABLED=true` in the live acceptance environment after
   configuring the sandbox inbox. Any Clerk farmer can opt in on a synthetic report.
   AgroVision queues at most one sandbox email per farmer account. Choreo sends it to its
   configured `sandboxRecipient` and includes the case reference and sign-in link. Verify the
   callback, the in-app notice, and the email in the sandbox inbox.

Keep external credentials in the environment secret stores. The repository supplies the workflow
package and application settings. Deployment still depends on a connected project, account
entitlements, network reachability, and provisioned AI Gateway, email sandbox, and Langfuse credentials.
The application uses a case-scoped OpenAI read tool. An independent MCP client can be added
when there is a verified use case for it.

## Assignment or delivery recovery

```powershell
docker compose exec worker python -m app.operations.operator status <incident-id>
docker compose exec worker python -m app.operations.operator retry-assignment <operation-id>
```

When a case is awaiting assignment, check the roster and the Choreo callback before retrying.
The retry uses the original operation ID, and the backend allows only an eligible officer and
one active assignment. If email delivery is uncertain, check the sandbox inbox and provider
logs first. Record confirmed receipt with `reconcile-email <operation-id> received`. Use
`reconcile-email <operation-id> confirmed-unsent` after establishing that the provider did not
accept the first attempt. One-time email authorization is stored before dispatch.

## Langfuse evaluation and manual labels

Set the HTTPS `AGROVISION_LANGFUSE_URL` and its project key pair. Worker traces have opaque case
IDs, job codes, model/prompt identifiers, token usage, and timings. The worker keeps farmer
text, images, location and contact details out of trace payloads. Control data retention and
telemetry key permissions at the project level. The evaluator uses a separate configured OpenAI
model through AI Gateway and receives only synthetic case facts, policy, output, and execution
evidence.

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
  verify the sandbox receipt, run the strict agent and judge requests, manually edit a Langfuse
  verdict as Boolean false, and verify it is excluded from judge input and preserved after reruns.
  Repeat a submitted event and rehearse a failed assignment. Confirm existing case reads remain
  available during a provider interruption.

The local verification used Compose PostgreSQL, the verified ResNet50 release, and a real
browser to submit a case, complete officer review and follow-up, and inspect its notifications.
It used local assignment and coordination adapters. The Choreo Ballerina package compiled,
and API tests checked callback replay and one-time email authorization. Gateway schema and
tool handling were checked with a simulated endpoint. Cloud deployment, sandbox delivery, and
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
