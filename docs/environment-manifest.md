# Platform environment manifest (P07)

AI demo videos: `DEMO_VIDEO_PORTFOLIO_URL` is a public URL pattern containing
`{subdomain}`, used on outro cards. Empty defaults to
`https://{subdomain}.livefolio.site/`. Platform Terraform supplies the configured
portfolio domain or distribution address. Preview-stack-only variables
`DEMO_VIDEO_BUCKET`, `DEMO_VIDEO_PLAN_ARN`, `DEMO_VIDEO_FILM_ARN` and
`DEMO_VIDEO_API_URL` are wired by Terraform. Optional `DEMO_VIDEO_PLAN_MODEL` picks the
planning model (default `amazon.nova-pro-v1:0`; the worker role may also use Nova Lite). The backend continues to use
`PREVIEW_API_BASE_URL` and `PREVIEW_API_REGION`; it gains no S3, Polly or Step
Functions permissions. Its route allowlist must include `/v1/demo-videos/*`.

> **Integration update, 2026-11-15:** the preview API is now deployed at
> `https://yjnjp1r95b.execute-api.us-east-1.amazonaws.com/dev` (us-east-1,
> AWS_IAM/SigV4). See [the platform/preview handoff](integration/platform-preview-handoff-2026-11-15.md)
> for the current route policy, application wiring and deployment order. Set
> `PREVIEW_SYNC_ENABLED=true` in the deployed backend after migration
> `0006_preview_sync`; it defaults false for local development. The older
> "missing preview API" entries below describe the pre-integration baseline.

> **Publishing update, 2026-11-19:** the owner has one Publish action. It builds only the live projects whose settings changed (through the preview service), writes the portfolio as static files (`published/<name>/site.json` and media) to a private S3 bucket, and switches the live version only when every step succeeded. Visitors read those files through CloudFront; the backend serves only the owner's screens and live-project control. New variables: `PUBLISH_WORKER_ENABLED`, `PUBLISHED_BUCKET`, `PUBLISHED_DIR` (local only), `PUBLISHED_DISTRIBUTION_ID` (backend) and `VITE_PUBLISHED_BASE` (frontend build, `/published` in AWS). The design, costs and deployment steps are in [infrastructure/platform/docs/backend-deployment.md](../infrastructure/platform/docs/backend-deployment.md).

> **Status: review required.** Implements [P07 (#7)](https://github.com/mohamad-alaalami/LiveFolio/issues/7). Per CONTRACTS.md §7 this manifest needs approval from Hasan Haidar and Mohamad Al Aalami before automation depends on it. It was generated from the code on `main` at commit `d779f10` (through A29) and records what the code does today. It changes no contract.

**Evidence levels**

- **Verified:** implemented, and CI checks it on `main`.
- **Implemented, not integration-tested:** present in code, never run in AWS or against RDS, S3 or a real Cognito pool.
- **Documented only:** described in a document or issue, not in code.
- **Missing:** not in the repository and not yet decided.

[infrastructure/platform/tests/check_env_manifest.py](../infrastructure/platform/tests/check_env_manifest.py) keeps [.env.example](../.env.example) and the code in agreement. [check_cognito_plan.py](../infrastructure/platform/tests/check_cognito_plan.py) checks the Cognito Terraform against the code.

## Artifact interfaces

| Item | Value | Source | Evidence |
| --- | --- | --- | --- |
| Backend container port | `8000` | [apps/api/Dockerfile](../apps/api/Dockerfile) `EXPOSE` and uvicorn `--port` | Verified (CI starts the image) |
| Backend health probe | `GET /health`, HTTP 200, `{"status":"ok"}`, no authentication | [apps/api/main.py](../apps/api/main.py) | Verified |
| Session endpoint | `GET /api/session` with `Authorization: Bearer <access token>`; returns `subject` and `role` (`developer` or `admin`); `Cache-Control: no-store` | main.py | Implemented, unit-tested |
| Backend image build context | `apps/api/` (`make docker-build`) | [Makefile](../Makefile) | Verified |
| Backend start command | `python -m uvicorn main:app --host 0.0.0.0 --port 8000`, user `10001:10001` | Dockerfile | Verified |
| Frontend build | `npm run build` produces `apps/web/dist/` (Node 22.12 or newer) | [package.json](../package.json) | Verified |
| Migration command | `python -m alembic upgrade head` from the directory holding `alembic.ini` (`/app` in the image, `apps/api` locally via `make db-migrate`) | Dockerfile, alembic.ini | Implemented. Tested against local PostgreSQL 17 only |
| Database engine | PostgreSQL (CI and local tests use 17) | A02 notes, CI service | Implemented, not integration-tested on RDS |
| Production routing | The production frontend origin must send `/api/*` and `/health` to the backend with the `Authorization` header forwarded and caching disabled | README (A05), `apps/web/src/useAccount.ts` | Documented only. Decided at I04/I05 |
| Public portfolio address | A published portfolio is served by the frontend at **`/p/<name>`** on the site's own address (works with no domain). With `VITE_PORTFOLIO_DOMAIN` set, `<name>.<domain>` also works. The page then calls `GET /api/public/portfolios/<name>` | `apps/web/src/main.jsx`, `PublicPortfolio.tsx`, `apps/api/publication.py` | Implemented, unit-tested. Because `/p/<name>` is a deep link into a single-page app, the static hosting must answer unknown paths with `index.html` (CloudFront custom error response), which is an I05 requirement |

## Environment variables

Read by the code today. Nothing else is read.

### Backend

| Variable | Read by | Value comes from | Evidence |
| --- | --- | --- | --- |
| `COGNITO_ISSUER` | `main.py` | Terraform output `cognito_issuer`: `https://cognito-idp.us-east-1.amazonaws.com/<user pool ID>`. The API requires `https`, fetches keys from `<issuer>/.well-known/jwks.json` | **Verified** against the dev pool on 2026-11-14 (real tokens accepted, tampered and ID tokens refused) |
| `COGNITO_CLIENT_ID` | `main.py` | Output `cognito_app_client_id`. Checked against the token's `client_id` claim | **Verified**, same run |
| `COGNITO_ADMIN_GROUP` | `main.py` | Output `cognito_admin_group` (`admins`) | **Verified**: adding a user to the group made `/api/session` return `admin` after the next login |
| `COGNITO_ADMIN_SUBJECT` | `main.py` | Terraform `cognito_admin_subject`; the exact Cognito subject for `hassanft10@gmail.com` | Admin access requires both this subject and `admins` membership, including for still-valid older tokens from another former group member |
| `DATABASE_URL` | `portfolio_entry.py` (every request), `migrations/env.py` | RDS connection string from Secrets Manager (decided at I06) | Implemented. Not run against RDS |
| `RESERVED_PORTFOLIO_SUBDOMAINS` | `portfolio_entry.py` | Comma-separated hostnames users may not claim; platform sets the list with DNS (I04) | Implemented |
| `PREVIEW_API_BASE_URL`, `PREVIEW_API_REGION` | `admin.py` and project preview routes | HTTPS URL of the preview control API and its region (`us-east-1`). Requests are SigV4-signed with the backend's AWS credentials. The EC2 role needs `execute-api:Invoke` on the exact routes. With either unset, preview operations answer 503 | Implemented and integration-tested against a mocked preview API; configure before AWS use |
| `PREVIEW_SYNC_ENABLED` | `main.py`, `preview_sync.py` | Set to `true` after migration `0006_preview_sync`, preview API connectivity and IAM access are configured. The background reconciler completes builds, handles retirement and retains referenced secret versions | Disabled by default |
| `MONITORING_AWS_REGION`, `MONITORING_EC2_INSTANCE_ID`, `MONITORING_PREVIEW_CLUSTER_NAME`, `MONITORING_PLATFORM_LOG_GROUP`, `MONITORING_PREVIEW_OPERATIONS_LOG_GROUP` | `monitoring.py` (admin monitoring page) | Region `us-east-1`; the backend's EC2 instance ID; the preview ECS cluster name; the platform log group; the preview operations log group. Without the region, or without the value a section needs, that section answers "not configured". The instance role needs `cloudwatch:GetMetricData` (not resource-scopable) and `logs:FilterLogEvents` on each configured log group. The preview log group is denied by the platform permissions boundary, see the boundary proposal | Implemented, unit-tested. Never run against real CloudWatch |
| `PORTFOLIO_MEDIA_BUCKET` or `PORTFOLIO_MEDIA_DIR` | `media_storage.py` via `image_assets.py` | Private S3 bucket name (I07) in AWS; a directory locally. The bucket wins | Implemented, not run against S3 |
| `PORTRAIT_CHECK_REGION` | `portrait_check.py` via `image_assets.py` | AWS region of Amazon Rekognition (`us-east-1`, set by Terraform). When set, a portrait upload is refused unless it shows one clear face and no unsuitable content (two Rekognition calls, about $0.002 per upload; the image is not stored by Rekognition). Unset locally: no check. The instance role needs `rekognition:DetectFaces` and `rekognition:DetectModerationLabels` (not resource-scopable) | Implemented, unit-tested with a fake client. Not run against real Rekognition |
| `IMAGE_ALT_TEXT_REGION` | `alt_text.py` via `image_assets.py` | AWS region of Amazon Bedrock (`us-east-1`, set by Terraform). When set, each project image upload gets suggested alt text from Amazon Nova Lite (`amazon.nova-lite-v1:0`, about $0.0001 per image); the owner can edit it. If Bedrock fails the upload still succeeds without alt text. The instance role needs `bedrock:InvokeModel` on that one model | Implemented, unit-tested with a fake client |
| `CHAT_GUARDRAIL_ID`, `CHAT_GUARDRAIL_VERSION` | `chatbot.py` | The Bedrock Guardrail (and its published version) that screens the "Ask about me" chatbot: harmful content, prompt attacks, coding/homework help, questions about other people. Set by Terraform. Unset locally: the bot still answers, with its prompt rules only. The instance role needs `bedrock:ApplyGuardrail` on that guardrail | Implemented, unit-tested with a fake client |
| `MONITORING_PREVIEW_BUILD_LOG_GROUP` | `failure_explainer.py` via `publish_pipeline.py` | CodeBuild log group of live-project builds (`/livefolio/dev/preview-builds`, set by Terraform). When a build fails during Publish, Lumi reads the end of that build's log (redacted) and replaces the generic reason with why it failed and one fix (Nova Lite, region `IMAGE_ALT_TEXT_REGION`). The instance role reads it with `logs:FilterLogEvents`, through the same read-only carve-out as the other preview log groups | Implemented, unit-tested with fake clients |
| `PROJECT_VIDEO_BUCKET` or `PROJECT_VIDEO_DIR` | `media_storage.py` via `project_video.py` | Same | Same |

Behavior to know:
- With no `COGNITO_*` variable set, the API starts and `/health` works, but protected routes answer 503. With only some set, it refuses to start. Without `DATABASE_URL`, database routes answer 503.
- The API expects Cognito **access** tokens (RS256, `token_use` `access`, `client_id` claim). Admin rights come from `cognito:groups` containing `COGNITO_ADMIN_GROUP`.
- The media code uses `boto3` with the default AWS credential chain, so the EC2 instance role must allow `s3:PutObject` and `s3:GetObject` on the media bucket and nothing else. Reads return a presigned URL valid for 5 minutes. The region should be `us-east-1`.
- The backend must reach `cognito-idp.us-east-1.amazonaws.com` over HTTPS to fetch signing keys. A private subnet without NAT cannot.
- The backend checks token signatures only. After logout or token revocation, an access token issued earlier is still accepted until it expires (at most 60 minutes). A group change also takes effect only at the user's next login.
- The default Cognito email sender is limited to 50 emails per day for the whole AWS account (sign-up codes, resends and password resets all count). It can be exhausted by abuse; Amazon SES removes the cap.

### Frontend build (public values, compiled into the static files)

| Variable | Read by | Value comes from | Evidence |
| --- | --- | --- | --- |
| `VITE_COGNITO_DOMAIN` | `useAccount.ts` | Output `cognito_managed_login_domain` (HTTPS origin of the Cognito domain) | **Verified** on 2026-11-14: `auth.js` ran the real code flow with PKCE against the dev pool and the real backend. Browser rendering and the email flows (sign-up confirmation, password reset) are not yet tested |
| `VITE_COGNITO_CLIENT_ID` | `useAccount.ts` | Output `cognito_app_client_id` | **Verified**, same run |
| `VITE_PORTFOLIO_DOMAIN` | `main.jsx`, `Publication.tsx` | Output `portfolio_domain` (`livefolio.site`): each portfolio is its own website, `<name>.<domain>`. DNS at Cloudflare (output `portfolio_dns_records`, DNS only). Empty locally: `/p/<name>` is used | Implemented, unit-tested |
| `VITE_PORTFOLIO_SITE` | `main.jsx`, `Publication.tsx` | Output `portfolio_site_url`: the portfolio distribution's own address. With a domain set, `<origin>/<name>` and `/p/<name>` on the builder redirect to `<name>.<domain>`. Empty locally | Deployed |
| `VITE_BUILDER_SITE` | `main.jsx` | Output `site_url` (`https://livefolio.site/`): the builder's one address. Builder pages on `www` or the CloudFront address redirect there. DNS at Cloudflare (output `site_dns_records`, DNS only). Empty locally | Implemented |

The frontend uses Cognito managed login with the authorization code flow and PKCE, scope `openid` only, and calls `/oauth2/authorize`, `/signup`, `/forgotPassword`, `/oauth2/token` and `/logout`. The redirect and sign-out URL is the page's own URL (`origin + pathname`), so it must be registered exactly, with a trailing slash. `vite.config.js` serves the dev server (port 5173) and the preview server (port 4173) on `127.0.0.1`, and the README tells developers to open them there. The pool registers `http://127.0.0.1:5173/` and `http://127.0.0.1:4173/`, plus the `localhost` spellings of the same two URLs. AWS's API reference says Cognito allows plain HTTP for `localhost`, `127.0.0.1` and `[::1]`; some older guide pages mention only `localhost`, so the first sign-in test after deployment must be done on `127.0.0.1`.

`TEST_DATABASE_URL` is read only by tests and is not part of a deployment.

## Not in the code yet

| Concern | Status | Who decides |
| --- | --- | --- |
| Separate migration and runtime database credentials | **Documented only** (A02 notes) | Application owners with the platform owner, at I06 |
| Parameter Store paths | **Missing** | Preview owner and application owners (CONTRACTS §5, §6) |
| Preview API hosting and IAM | **Proposed only** (API Gateway HTTP API with `AWS_IAM`, in the preview revision document on the `HJ` branch). Not deployed | Preview owner, application owners and platform owner |
| CORS | **Not needed so far.** The browser calls the backend on its own origin (`/api`), and Cognito directly | Revisit if the API gets its own hostname |
| Frontend production URL | **Missing.** Needed as a Cognito callback URL | Platform, at I04/I05 |

## Platform decisions in this manifest

Made by the platform owner, within the AWS scope.

| Decision | Value |
| --- | --- |
| Region | `us-east-1` |
| Admin group | `admins`. Granted by hand with an IAM principal. No self-service path and no public admin sign-up |
| Cognito | One user pool per environment, Essentials tier, self-service sign-up for developers, a public app client with no secret, a Cognito-hosted domain |
| `DATABASE_URL` | AWS Secrets Manager. Never in the repository, an image or a log. Delivery to the container is decided at I03/I06 |

## Running the checks

```sh
python infrastructure/platform/tests/check_env_manifest.py
python -m unittest discover -s infrastructure/platform/tests
```

The first fails if the code reads a variable that `.env.example` lacks, if `.env.example` lists one no code reads, if a secret-like value is not an obvious placeholder, or if the Dockerfile port differs from `8000`.

### Admin preview diagnostics, 2026-11-19

| Variable | Read by | Meaning |
|---|---|---|
| `MONITORING_PREVIEW_TASK_LOG_GROUP` | `preview_diagnostics.py` | The preview container log group (`/livefolio/dev/preview-tasks`). Admin-only `GET /api/admin/monitoring/projects/{id}/logs` reads one project's streams (`project/<id>/`) from it: at most 180 minutes, 200 lines, 400 characters per line, 40,000 characters in all, 3 pages, 20 requests a minute per process. Likely secrets are masked (best effort). Nothing is copied to PostgreSQL or S3. Without it the page answers "not configured". |
| `MONITORING_PREVIEW_OPERATIONS_LOG_GROUP` | `monitoring.py` | Set to `/livefolio/dev/control-api` in the dev deployment. Structured error records only; whether the preview service emits them is not yet verified. |

The instance role gets `logs:FilterLogEvents` on exactly these two groups. The permissions boundary carries a read-only carve-out for them (see `infrastructure/platform/docs/backend-deployment.md`).
