# Handoff: AI demo video (feature #6)

You are implementing a feature in LiveFolio, a portfolio builder. You have no earlier
context; everything you need is here or in the repository. Read this whole file before
writing code. Product decisions in section 2 were made by the product owner and are
final: do not change them. Technical choices in section 4 are strong recommendations;
if the code proves one wrong, choose the closest working option and say why in your
final report.

## 0. Ground rules

- The git repository is `C:\Users\HP\LiveFolio\LiveFolio` (Windows 11, Git Bash and
  PowerShell 7). Work on the current `main`. Commit locally when the feature is complete
  and every check in section 9 passes. **Do not push, run `terraform apply`, or deploy**
  unless the user tells you to in this session.
- AWS: account 750544086628, region **us-east-1 only**, CLI profile `livefolio`. The AWS
  CLI is at `"/c/Program Files/Amazon/AWSCLIV2/aws.exe"` and is not on PATH. In Git Bash,
  set `MSYS_NO_PATHCONV=1` for arguments that start with `/`. Read-only AWS calls (describe,
  list, a one-off `polly synthesize-speech` or `bedrock-runtime converse` to test a prompt)
  are fine. Anything that creates or changes AWS resources needs the user's explicit OK.
- Never paste or handle AWS keys.
- The account is on the **AWS free plan**:
  - Bedrock has no cross-Region inference, so use in-region Amazon Nova models. Use
    `amazon.nova-lite-v1:0`, as the rest of the code does.
  - MediaConvert, Textract and Translate are unavailable.
  - Before building on **Amazon Polly** and **AWS Step Functions**, confirm both work
    on this account with one read-only or trivial call each, e.g.
    `aws polly describe-voices --engine neural` and `aws stepfunctions list-state-machines`.
    If either is blocked, stop and tell the user.
- Match the existing code style: small modules, plain-English user text with no em
  dashes, comments that explain *why*, and the existing CSS/component patterns.
- Keep user-facing copy short and friendly. The editor's helper character is **Lumi**
  (see `apps/web/src/Lumi.tsx`); the video feature is presented as a Lumi feature.

## 1. What exists today (read these first)

Monorepo layout:

| Path | What it is |
|---|---|
| `apps/web` | React 19 + Vite 8 (TypeScript). Editor (`PortfolioBuilder.tsx`), public portfolio (`PublicPortfolio.tsx`), project page (`ProjectPage.tsx`), templates (`PortfolioTemplate.tsx`, `templateLayouts.tsx`). Tests: `src/landing.test.js` (node:test, server-rendered markup). |
| `apps/api` | FastAPI + psycopg3 + Alembic. One module per feature, registered in `main.py`, **and listed in the `Dockerfile` COPY lines and `.dockerignore`** (a new module missing there breaks production). Migrations in `migrations/versions` (latest is `0013_chatbot.py`). |
| `apps/preview` | The **preview control API** (FastAPI on Lambda behind an IAM-auth API Gateway), its service layer (`livefolio_preview/service.py`), ECS/Fargate runtime, deployment worker Lambdas. Tests in `apps/preview/tests`. |
| `infrastructure/platform` | Terraform for the backend (EC2), Cognito, CloudFront, Bedrock Guardrail, etc. |
| `infrastructure/previews` | Terraform for previews: its own VPC (public subnets, no NAT), ECS cluster, ECR, CodeBuild, DynamoDB, SQS, Lambdas, API Gateway. **The demo video infrastructure goes here.** Read its `README.md`. |

The things this feature builds on:

- **Projects** (`apps/api/project_editor.py`): a project has `kind` set to `"regular"` or `"live"`.
  - Live projects have a `source` (repo, commit, Dockerfile path, port, health path).
  - Projects can also have `siteUrl`, `demoUsername` and `demoPassword`. The demo login
    is shown publicly to visitors, so it is never a real password.
  - Uploaded demo videos are handled by `PUT/GET/DELETE /api/projects/{id}/video`.
  - The video is stored by `project_video.store_video` at key
    `project-videos/{portfolio_id}/{project_id}/{uuid}.mp4` in the `PROJECT_VIDEO` bucket,
    and that key is saved in `projects.details->'videoKey'`.
  - An AI video the owner accepts must end up **exactly like an uploaded one**: same
    bucket, same key pattern, same `videoKey`. Then publishing and playback need no
    changes.
- **Where videos show** (commit `031d38f`, already done; do not undo it):
  - Videos never play on the main portfolio page.
  - Live projects, and projects with a video, have their own page.
  - On a live project's page, the video plays automatically while the live demo starts.
    When the demo is ready, a "Show the interactive demo" button switches to it.
  - "Watch demo video" sits beside "Launch live demo".
- **Live previews**: there is one preview container per project, shared by every visitor.
  - The backend calls the preview control API with SigV4 (`apps/api/admin.py`
    `preview_request`, `PREVIEW_API_BASE_URL`, `PREVIEW_API_REGION`).
  - The visitor flow is in `apps/api/public_previews.py`:
    1. `POST /v1/portfolio-visits` returns a `visitorSessionId` (`vs-<32 hex>`) and the timing policy.
    2. `POST /v1/previews/start` takes `{requestId, portfolioId, projectId, visitorSessionId, deploymentJobId}`.
    3. Poll `GET /v1/previews/{projectId}` until `READY`, which returns `previewUrl`
       (a public `https://<id>.cloudfront.net`).
    4. Keep the demo alive with `PUT /v1/visitor-sessions/heartbeat`.
  - `deployment_bindings(db, portfolio_id, ids)` gives the published deployment job ID.
  - Previews stop after the policy's idle timeout (5 to 10 minutes) once heartbeats stop.
  - The policy also caps running containers per portfolio (`maxRunningContainersPerPortfolio`)
    and can disable previews (`activationMode` `DISABLED`). Respect all of these.
- **Bedrock usage pattern**: `apps/api/lumi.py`, `failure_explainer.py` and `chatbot.py`.
  - All use Nova Lite via `bedrock-runtime` `converse`, with the region from env
    `IMAGE_ALT_TEXT_REGION` (the shared Bedrock region).
  - Each has a `_bedrock()` client factory that tests monkeypatch, and asks for JSON output.
  - `chatbot.py` is the newest and cleanest example: prompt rules, `parse_reply`,
    per-day quotas with an upsert in `take_quota`, and fakes in `tests/test_chatbot.py`.
  - `lumi._github_readme(...)` plus `chatbot._github_token_for(...)` fetch a project's README.
- **Review-before-apply UI pattern**: `apps/web/src/ResumeImport.tsx`. The AI proposes,
  the owner edits or deletes individual items, then confirms. Follow this pattern for
  plan review.
- **Lumi pop-ups**: `apps/web/src/DemoTips.tsx` shows a pop-up on events, with a
  "Don't show again" choice stored in localStorage. Publish state is polled in
  `apps/web/src/Publication.tsx`; `job.state === 'SUCCEEDED'` means a successful publish.
- **Filming technique to reuse**: `apps/web/landing-demos/record.mjs`.
  - Playwright-core drives Chromium.
  - Frames come from the Chrome DevTools screencast, with real timings.
  - A drawn pointer glides to an element, shows a press, and then the real click happens:
    see `pointer(page)`.
  - ffmpeg encodes H.264 MP4 with `yuv420p`, `-color_range tv` and `+faststart`. That
    script was made for silent landing videos; you will add audio.
  - Only MP4/H.264 is used, because VP9 WebM failed to decode in Edge.

## 2. Product decisions (final)

1. **Scope:** only **live** projects with a successful published deployment. Filming
   uses our own live preview, never `siteUrl`. Regular projects keep uploaded videos only.
2. **Script:** **AI drafts, owner edits.** Nova Lite proposes steps (what to click or
   type) and a narration line per step. The owner can edit narration, edit typed values,
   delete steps and reorder steps, then presses **Film**. Nothing is filmed before that.
3. **Length:** target **about 45 seconds**, including the intro and outro cards. Hard
   cap 60 seconds. That means about 4 to 6 steps and about 100 to 115 spoken words.
4. **Sound:** an **Amazon Polly neural voice** narrates, with **burned-in captions**
   (readable on mute).
5. **Voice:** **one fixed voice per language**; the owner does not pick a voice.
6. **Language:** the **owner picks** the narration and caption language; the default is
   English. Offer only languages that have a neural Polly voice. Nova writes the
   narration in that language.
7. **Trigger:**
   - A "Make AI demo video" button for live projects in the project editor.
   - **Plus**, after a successful publish, a Lumi offer for live projects that have no AI
     video yet: "Want a 45-second AI demo video of {project}?" with "Make one" and
     "Not now". "Not now" hides it for that project (localStorage).
   - Never automatic.
8. **Result:** the owner **previews it in the editor**, then chooses:
   - **Use as demo video**: replaces the project's current demo video. Confirm first if
     one exists.
   - **Discard**.
   - **Film again**: reopens the same plan for editing.

   Nothing becomes public until it is accepted, and the owner then publishes as usual.
9. **No re-voice:** changing narration after filming means filming again.
10. **Limits:**
    - **3 finished videos per project per day** and **10 per account per day**.
    - Show the remaining count beside the Film button.
    - Recommended counting rule: a run counts only when it produces a video, plus a hard
      cap of 6 film runs per project per day including failures. Also cap plan drafts at
      10 per project per day.
11. **Login:** if the app needs a login, the agent signs in with the project's
    `demoUsername` and `demoPassword`.
    - **Hide them**: blur the login fields on screen while typing.
    - The narration and captions never contain either value. Enforce this server-side:
      reject or strip any narration line that contains them.
12. **Failures while filming:**
    - **Skip the failed step, keep going, and explain after.** In plain words, say which
      steps were skipped and why, e.g. "Couldn't find the 'Add task' button."
    - If **more than half** of the steps fail, no video is made, and the owner sees the
      reasons.
13. **Polish:**
    - A visible **drawn pointer with a click ripple**.
    - A **2-second intro card**: project name and owner name, on the portfolio template's
      accent colour.
    - A **3-second outro card**: the portfolio address and the line "Launch the live demo
      on my portfolio".
    - No zoom effects.
14. **Sharing the demo:** filming uses the **same shared preview container** visitors use.
    - Don't restart it, and don't stop it at the end: stop sending heartbeats and let the
      idle timeout stop it.
    - If it isn't running, start it the way a visitor does and wait until it's `READY`.
      Cut the wait from the video.
15. **Progress:** a live step list in the editor while it's open, e.g. "Starting the demo",
    "Recording the voice", "Filming step 2 of 5", "Putting it together", "Done".
    No email; no Lumi "ready" message.
16. **AWS:** orchestrated by **Step Functions**, with Playwright and ffmpeg in a **Fargate**
    task. Infrastructure lives in the **previews** Terraform stack.

## 3. User flow

1. **Editor** (`ProjectsEditor.tsx`, live project, near the existing video upload): a
   Lumi-styled button labelled "Make AI demo video".
   - Disabled with a reason when the project isn't published live yet, previews are
     disabled, or the daily limit is reached.
2. **Panel opens:**
   - A language select (default English).
   - A short note: "Lumi opens your live demo, looks around, and writes a plan you can
     edit. About a minute."
   - A "Draft the plan" button.
3. **Planning progress:** Starting the demo, Looking around, Writing the plan.
4. **Plan editor:**
   - An ordered list of steps. Each shows its action in plain words (e.g. "Click
     'Add task'"), plus:
     - an editable narration textarea;
     - an editable value for type steps;
     - up and down buttons;
     - a delete button.
   - An estimated length is shown, as narration words at about 2.5 words per second plus
     action time plus 5 seconds of cards. It warns over 50 seconds and blocks over 60.
   - The intro and outro text is shown but not editable.
   - Buttons: "Film it (2 of 3 left today)" and "Cancel".
5. **Filming progress:** a live step list, as in 2.15.
6. **Result:**
   - A video player.
   - A list of skipped steps and their reasons, if any.
   - Buttons: "Use as demo video", "Discard" and "Film again".
   - If no video was made, the panel shows the reasons and "Edit the plan".
7. After "Use as demo video", the project shows "Demo video added" as with an upload. A
   hint says to publish so visitors see it.

All copy must be plain, short, and without em dashes.

## 4. Architecture (recommended)

### 4.1 Request path: reuse the preview control API

The backend already has permission to call the preview control API with SigV4. Add the
demo video endpoints **there**, so the platform backend needs no new IAM or network
access:

- `POST /v1/demo-videos/plans`:
  - Body: `{requestId, portfolioId, projectId, deploymentJobId, language, readme, description, projectName}`.
  - Starts the **plan** state machine execution and returns `{jobId}`.
- `POST /v1/demo-videos/films`:
  - Body: `{requestId, portfolioId, projectId, deploymentJobId, language, plan, intro, outro, login?}`.
  - Starts the **film** state machine execution and returns `{jobId}`.
  - `login` is passed only into the task input. Never log it.
- `GET /v1/demo-videos/{jobId}` returns:
  - `{kind, state, progress: {label, step, total}, plan?, result?: {videoUrl (presigned, short-lived), durationSeconds, skipped: [{index, reason}]}, error?}`.
- `DELETE /v1/demo-videos/{jobId}` stops a running execution and deletes its draft files.

The platform API (`apps/api/demo_video.py`, new) is the owner-facing layer:

- **Authentication:** reuse the `Owner` / `owner_portfolio` dependencies from `project_editor.py`.
- **Checks:** confirm the project is live and published, using `deployment_bindings`.
- **Inputs:** fetch the README (reuse `lumi._github_readme` and `chatbot._github_token_for`),
  and pass the template accent colour, owner name and portfolio address for the cards.
- **Quotas:** enforce them in Postgres.
- **Narration:** reject or strip any narration that contains the demo login values.
- **Accept:**
  - Download the finished MP4 from the presigned URL, with size and type checked by
    `project_video.matches_video_type`.
  - Store it with `store_video` under the normal key pattern, and set `details.videoKey`.
  - Then delete the draft.

Endpoints (prefix `/api/projects/{project_id}/ai-video`):

- `POST /plan`
- `POST /film`
- `GET /{job_id}`
- `POST /{job_id}/accept`
- `DELETE /{job_id}`
- `GET /limits`

### 4.2 Step Functions

Use two Standard state machines, `plan` and `film`, in `infrastructure/previews`. Each is
a short chain of Lambda and ECS RunTask (`.sync`) states, with retries on transient
errors and a catch that writes `FAILED` with a reason.

**Plan:**

1. Lambda: ensure the preview is running.
   - Create a visit session, call start with the deployment job, and poll status until
     `READY` (about 5 minutes max).
   - Reuse the service layer in `livefolio_preview` directly; don't call the HTTP API
     from inside its own stack.
   - Fail clearly on `DOMAIN_PENDING`, disabled previews or the container cap.
2. Fargate task in `scout` mode:
   - Open `previewUrl` while keeping the session alive with heartbeats.
   - Take a screenshot of the first page.
   - Collect up to about 60 visible interactive elements (role, accessible name, tag,
     input type, page) and the visible headings.
   - If a login form is present and demo credentials exist, sign in and collect the
     next page as well.
   - Write `scout.json` and `scout.png` to S3.
3. Lambda: call Nova Lite with the README excerpt, the project description, the scout
   JSON and the screenshot (as an image block). Save the plan as `plan.json`.

**Film:**

1. Lambda: ensure the preview is running (same as Plan step 1).
2. Lambda: run **Polly** per step, plus intro and outro lines.
   - Output MP3 or PCM audio, plus sentence speech marks.
   - The audio lengths decide how long each step is held on screen. Voice comes first,
     so filming can pace each step to its narration.
3. Fargate task in `film` mode:
   - Film each step with the screencast technique, drawn pointer and ripple.
   - Keep each step on screen at least as long as its narration.
   - Render the intro and outro cards as HTML pages in the same browser, at 1280x720.
   - Skip failed steps and record their reasons.
   - Run ffmpeg to:
     - concatenate the clips;
     - lay down the audio track, AAC at 128 kbps;
     - burn in captions from an ASS/SRT file built from the narration text and audio
       timings.
   - Write `video.mp4` (H.264, 1280x720, 30 fps, `+faststart`), a `poster.jpg` and
     `result.json`.
   - If more than half the steps fail, write only `result.json`.
4. Lambda: finalize the state: `READY` or `FAILED`, with reasons.

**Progress:**

- The task writes `progress.json` (label, step, total) to S3 as it goes.
- The status endpoint combines the execution status (`DescribeExecution`) with that file.
- The editor polls about every 2 seconds while the panel is open.

### 4.3 The filming container

- New directory `apps/demo-video/`: a Dockerfile, a Node (Playwright-core) filming script,
  and tests.
- **Base image:** the official Playwright image pinned by digest, plus ffmpeg (with
  libass), plus fonts that cover the narration languages (Noto Sans, Noto Sans Arabic for
  right-to-left captions).
- **ECR:** a new repository in the previews stack.
- **Task size:** 1 vCPU and 2 to 3 GB is enough; set a 10-minute task timeout.
- **Network and permissions:**
  - Runs in the previews VPC's public subnets with a public IP, like the preview tasks.
  - Outbound HTTPS only.
  - The task role may only read and write its own job's S3 prefix and call the heartbeat
    route. Pass the heartbeat in a way that fits the existing IAM pattern; look at how
    `ecs_runtime.py` and `runtime_policy.tf` scope roles.
- **Safety: the container films untrusted user apps.**
  - Allow navigation only within the `previewUrl` origin: intercept routes and abort
    every other top-level navigation and popup.
  - Run with no AWS credentials exposed to the page.
  - Cap the run time, and never type anything the plan didn't specify.
- **Login fields:** blur them by injecting CSS (`filter: blur(6px)`) on the username and
  password inputs before typing, and keep them blurred.

### 4.4 Plan format and the Nova prompt

`plan.json`:

```json
{
  "language": "en-US",
  "steps": [
    {"action": "click", "target": {"role": "button", "name": "Add task"}, "narration": "Joe's Taskline lets a team add tasks in one click."},
    {"action": "type", "target": {"role": "textbox", "name": "Task title"}, "value": "Prepare the demo", "narration": "..."},
    {"action": "login", "narration": "Signing in with the demo account."},
    {"action": "scroll", "narration": "..."},
    {"action": "goto", "path": "/reports", "narration": "..."}
  ]
}
```

Rules for the prompt (copy the JSON-output style from `chatbot.py`):

- **Targets:** each `target` must be one of the scouted elements, by role and name. The
  Lambda validates the reply and drops any step with an unknown target.
- **Steps:** 4 to 6 steps that show what the project does, in a sensible order. A step
  that types must type realistic sample data.
- **Narration:**
  - Third person about the owner, or neutral about the project.
  - One sentence per step, 18 to 24 words at most, about 100 to 115 words in total.
  - Never invent features that are not on screen or in the README.
- **Login:** the plan never includes the login values; `login` is its own action, and
  the task fills the fields.
- **Language:** write the narration in the requested language.

### 4.5 Polly voices (one fixed neural voice per language)

Verify with `aws polly describe-voices --engine neural` and drop any that aren't
available.

| Code | Voice |
|---|---|
| en-US | Joanna |
| fr-FR | Léa |
| es-ES | Lucia |
| de-DE | Vicki |
| it-IT | Bianca |
| pt-BR | Camila |
| tr-TR | Burcu |
| ar-AE | Hala |

Keep the list in one constant shared by the API (for the language select) and the Lambda.

### 4.6 Data and storage

- **S3:** a new private bucket in the previews stack for drafts.
  - Keys: `jobs/{jobId}/scout.json`, `scout.png`, `plan.json`, `audio/*`, `progress.json`,
    `result.json`, `video.mp4`, `poster.jpg`.
  - Lifecycle: delete after 7 days.
  - Block public access, enforce SSE, and allow TLS-only access, matching the existing
    buckets' settings.
- **Postgres:** migration `0014_demo_videos.py`, table `demo_video_jobs`:
  - `id`, `portfolio_id` (FK, cascade delete), `project_id` (FK, cascade delete)
  - `kind` (`plan`/`film`), `state`, `language`, `created_at`
  - `produced` bool
  - `plan` jsonb: the owner-edited plan that was filmed
  - `preview_job_id`: the control-API job ID
  - An index on `(project_id, created_at DESC)`.
  - Quotas are counted from this table for "today" (UTC).

### 4.7 Terraform (previews stack)

- Resources: ECR repository, ECS task definition, task and execution roles, a log group
  with 14-day retention, the S3 bucket, two state machines with their IAM roles, and the
  Lambda functions. Package the Lambdas like the existing ones (see `build_lambda.ps1`
  and the `lambdas/` folder).
- Give the control-API Lambda the `states:StartExecution`, `states:DescribeExecution`
  and `states:StopExecution` permissions, plus S3 access on the bucket.
- Add the new routes to `api.tf` with `AWS_IAM` auth. Make sure the platform backend's
  invocation permission covers them; see `backend_invocation_policy` and the platform's
  `preview_api_id` usage in `infrastructure/platform/backend_host.tf`.
- Extend `infrastructure/previews/tests/iam_render.tftest.hcl` and any IAM action
  allowlists (`validate_iam_actions.ps1`) for the new actions.
- Add any new backend env variables to `.env.example` and
  `docs/environment-manifest.md`. The manifest checker fails CI otherwise.

## 5. Frontend work

- **`apps/web/src/AiDemoVideo.tsx`** (new): the panel from section 3, using the Lumi
  avatar and styles. Put its styles in `design/editors.css` or a new imported CSS file.
- **`ProjectsEditor.tsx`:** the button for live projects, near the existing video upload.
  After acceptance, refresh the project's `hasVideo` / `videoVersion` the way an upload
  does (see the `changeVideo` handling).
- **Lumi publish offer:** when `Publication.tsx` sees `SUCCEEDED`, offer the video for a
  live project that has no AI video. Ask the API, or keep a small flag in `details`, as
  you see fit. "Not now" hides it per project in localStorage, like `DemoTips.tsx` does.
- **Tests:** keyboard and screen-reader basics (labels, `aria-live` progress), and tests
  in `landing.test.js` style for the panel's states: plan editing, the limit reached,
  the result with skipped steps, and no video made.

## 6. Things to get right

- **Never show or speak the demo login.** Blur the fields, strip it from narration, and
  keep it out of logs, the S3 files and the plan returned to the browser.
- **Narration is a guess until the owner reviews it.** The prompt forbids invented
  features, and the owner edits before filming.
- **Respect the shared preview:**
  - Use real visit sessions and heartbeats.
  - Count toward the running-container cap.
  - Never stop the container.
  - Honour `activationMode` `DISABLED`.
- **Idempotency:** use `requestId`-derived IDs (`uuid5`), like `public_previews.py`
  does, so a double click doesn't start two runs.
- **Partial failure:** a step that times out (about 10 seconds per action) is skipped
  and its reason is recorded. A crash in the task gives a clear `FAILED` with a short
  reason. The browser never shows a raw stack trace.
- **Cost:** a run is about 3 to 5 Fargate minutes plus about 800 Polly characters plus
  two Nova calls, so a few cents. The quotas keep the daily worst case small.
- **The landing page videos** (`apps/web/landing-demos`) are unrelated. Don't change them.

## 7. Out of scope

- Re-voicing without filming again.
- Choosing a voice.
- Zoom effects.
- Email or other notifications.
- Filming `siteUrl` or regular projects.
- Automatic filming on publish.
- Editing the video in the browser.

## 8. Suggested order

1. Check that Polly and Step Functions are available, and test the Nova plan prompt on
   one real scout output by hand with the CLI.
2. Build the filming container locally: scout and film modes against any local web app,
   with ffmpeg audio and captions. Get one good 45-second MP4.
3. Preview control API endpoints and Lambdas, with unit tests and fakes.
4. Terraform for the previews stack, passing `terraform validate` and the tests.
5. Platform API module, migration 0014, quotas, accept flow, and tests (unit and DB).
6. Frontend panel and Lumi offer, with tests.
7. Full checks (section 9), then commit locally.

## 9. Checks before you commit (all must pass)

Run these from `C:\Users\HP\LiveFolio\LiveFolio` in Git Bash. Docker Desktop must be
running, with the `livefolio-postgres` container started.

```sh
.venv/Scripts/python.exe infrastructure/platform/tests/check_env_manifest.py .
make test API_PYTHON=.venv/Scripts/python.exe
(cd apps/api && set -a && . ../../.env && set +a && ../../.venv/Scripts/python.exe -m pytest -q)
TEST_DATABASE_URL=postgresql://livefolio:livefolio@127.0.0.1:5432/livefolio_test \
  E2E_PYTHON_PATH=.venv/Scripts/python.exe \
  E2E_CHROMIUM_PATH="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" \
  npm run test:e2e
npm run build --workspace @livefolio/web
(cd infrastructure/previews && terraform fmt -check && terraform validate)
```

Notes:
- `make test` runs the web, infra and preview suites.
- Add your new container's tests to `make test` if they fit there.
- `apps/web/src/landing.test.js` sometimes fails on Windows with "Cannot read properties
  of null (reading 'useState')". Run it again; it is a known Windows-only issue.

## 10. Final report to the user

When done, reply with:
- what you built;
- the checks you ran and their results;
- anything you chose differently from this document, and why;
- the local commit hash.

Also list exactly what is still needed to go live:
- the push;
- `terraform plan` / `apply` for the previews stack, with the plan summary;
- building and pushing the container image;
- the backend deploy (`infrastructure/platform/scripts/deploy-backend.ps1`, which runs
  migration 0014);
- the frontend deploy (`deploy-frontend.ps1`);
- any platform Terraform change.

Don't do any of these without the user's explicit go-ahead.
