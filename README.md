<<<<<<< HEAD
# Shortsmith

A local-first video studio: upload a long video, find compelling moments, and export captioned 9:16 shorts. Built with **React + TypeScript, FastAPI, Redis/RQ, faster-whisper, OpenCV, librosa, and FFmpeg**.

## Run on Windows

Install Docker Desktop with its WSL2 backend and start it. In PowerShell, from this folder:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open **http://localhost:3000**. API docs: http://localhost:8000/docs.

The first image build installs media and ML dependencies. The first video job downloads the Whisper model into a persistent volume. CPU transcription can be slower than the source video. Start with a short spoken video; `base` is the default multilingual model. `small` can improve transcription at higher CPU/memory cost.

```powershell
docker compose logs -f worker
docker compose down
```

Stopping the stack preserves uploads, job records, exports, Redis, and model downloads. `docker compose down -v` permanently removes those volumes, so use it only when you intend to erase all studio data.

## What it does

1. Streams an upload to temporary disk, checks its size and media metadata, and stores the source.
2. Creates a durable job in SQLite and queues it in Redis. The web request does not run transcription or rendering.
3. Extracts mono audio and transcribes locally with faster-whisper word timestamps.
4. Uses transcript hooks, speech density, and librosa RMS audio energy to rank candidate moments. An optional LLM reranks a bounded shortlist.
5. Chooses non-overlapping moments in your configured range (30–60 seconds by default), close to your target and sentence boundaries. Short sources may yield fewer clips.
6. FFmpeg extracts each clip and normalizes frame timing. OpenCV tracks a prominent face and smooths the crop, resetting on strong scene changes. Optional active-speaker landmarks, two-speaker stacking, center crop, and full-frame fit are available.
7. Burns grouped, timestamped captions into 720×1280 H.264/AAC MP4s and exposes previews and downloads.

YouTube Studio remains the default publishing workflow. Optional private YouTube Data API uploads require your own OAuth consent and authorization; see [docs/YOUTUBE.md](docs/YOUTUBE.md).

## Configuration

Copy `.env.example` to `.env`; never commit credentials. Defaults need no cloud account or paid API. Restart services after changing environment variables.

| Variable | Purpose |
| --- | --- |
| `LLM_API_KEY` | Optional key for an OpenAI-compatible chat completions API. |
| `LLM_BASE_URL` | API base including `/v1`; the app appends `/chat/completions`. |
| `LLM_MODEL` | Model/deployment name accepted by your provider. |
| `STORAGE_BACKEND` | `local` (default) or `azure`. |
| `AUTH_ENABLED` | false by default. Enable local multi-user login and ownership enforcement; local mode remains a single-user studio. |
| `AUTH_ADMIN_USERNAME` | Initial administrator username, admin by default. Used only when the accounts table is empty. |
| `AUTH_ADMIN_PASSWORD` | Initial administrator password, at least 12 characters. Required to bootstrap auth; stored as salted scrypt in SQLite. Remove from the environment after bootstrap. |
| `SESSION_SECURE` | false for local HTTP. Set true with HTTPS; session/CSRF cookies then require HTTPS. Session cookies are HttpOnly and SameSite=Strict. |
| `SESSION_HOURS` | Session lifetime, 12 hours by default (1–168). Sessions are revocable and checked on every request and SSE iteration. |
| `PUBLIC_ORIGIN` | Expected browser origin, e.g. https://localhost:3443. Enforces Host and mutation Origin checks; empty derives the local origin from the request. |
| `UPLOAD_RATE_PER_HOUR` | Per-user upload attempt limit, 20 by default. Login attempts are separately limited to 10 per client address per five minutes. |
| `USER_STORAGE_MB` | Per-user retained object quota, 10240 MB by default. Includes source, exports, thumbnails and partial attempts allocated by this version. |
| `USER_ACTIVE_JOBS` | Per-user active job/upload limit, 3 by default. Paused jobs count toward the limit. |
| `MEDIA_THREADS` | FFmpeg decoder/encoder/filter thread cap, 2 by default (1–16). |
| `MEDIA_TIMEOUT_SECONDS` | Per-media-subprocess wall/CPU time limit, 1800 seconds by default (10–14400). |
| `MEDIA_MEMORY_MB` | Linux media-child address-space limit, 2048 MB by default. Windows native runs use thread/time limits; Docker also constrains memory/CPU/PIDs. |
| `OTEL_ENDPOINT` | Optional full OTLP HTTP traces endpoint (for example http://collector:4318/v1/traces). Empty disables export. No external collector is required. |
| `TLS_ENABLED` | nginx switch used by compose.https.yaml; false by default. Enables TLS 1.2/1.3 on container port 8443. |
| `TLS_CERT_FILE / TLS_KEY_FILE` | Host paths to a certificate chain and private key for compose.https.yaml. Mount read-only and make the key readable only by the nginx runtime UID. |
| `E2E_BASE_URL` | Playwright-only base URL; defaults to http://127.0.0.1:3150 for the isolated browser test stack. |
| `YOUTUBE_ENABLED` | `false` by default. Enables explicit private uploads using per-user OAuth tokens; see docs/YOUTUBE.md. |
| `YOUTUBE_CLIENT_SECRETS` | Local OAuth Desktop client JSON path, used by the authorization CLI only. |
| `FACE_LANDMARK_MODEL` | Optional local MediaPipe `.task` path for active-speaker lip landmarks. Empty/unavailable falls back to prominent-face tracking. MediaPipe is installed in the worker; run `scripts/download_face_model.py` to fetch the public model once. |
| `WHISPER_MODEL` | `base` by default. |
| `WHISPER_DEVICE` / `WHISPER_COMPUTE_TYPE` | `cpu` / `int8` by default. GPU use also needs CUDA container dependencies and GPU passthrough, not supplied by this CPU image. |
| `MAX_UPLOAD_MB` | 2048 by default. nginx derives its multipart body limit from this value with 1 MB of overhead. |
| `MAX_VIDEO_SECONDS` | 7200 by default. |
| `DATA_DIR` | Shared SQLite, object, and temporary-work directory; `./data` natively, `/data` in Compose. API and worker must use the same directory. |
| `REDIS_URL` | Queue connection; `redis://localhost:6379/0` natively, `redis://redis:6379/0` in Compose. |
| `HF_HOME` | Hugging Face model cache; `/models` in the Compose worker, persisted in the `whisper-models` volume. |
| `RETENTION_DAYS` | Days after a job finishes before its source and all exports become eligible for cleanup. `0` (default) preserves media indefinitely. Applies when the cleanup command runs, not automatically. |
| `JOB_MAX_RETRIES` | Maximum automatic retries for transient connection/time-out failures per manual attempt; `2` by default, `0` disables, maximum `10`. Invalid media/configuration and rendering failures require manual retry. |
| `JOB_RETRY_DELAY_SECONDS` | First automatic retry delay, `15` seconds by default (1–3600); subsequent delays double. The worker must run with `--with-scheduler`. |
| `AZURE_STORAGE_ACCOUNT_URL` | Optional Azure Blob account URL; used with Azure identity when no connection string is set. |
| `AZURE_STORAGE_CONTAINER` | Private blob container, `shortsmith` by default. |
| `AZURE_STORAGE_CONNECTION_STRING` | Optional Azure connection string; keep it out of source control. |
| `AZURE_TENANT_ID` / `AZURE_CLIENT_ID` / `AZURE_CLIENT_SECRET` | Optional service-principal credentials consumed by Azure DefaultAzureCredential; managed identity is preferred when hosted. |

The LLM endpoint must support chat completions with JSON-object output. Transcript excerpts are sent to that provider only when an API key is configured and Automatic selection is selected. Local scoring keeps transcripts local. Failed/invalid LLM requests fall back to local scoring with a visible explanation. Scores are editorial heuristics, not view predictions.

If LLM suggestions fall back, read the specific warning: exhausted API credits/quotas, rejected keys, rate limits, model/endpoint errors, and invalid output have distinct messages. Raw provider messages are never shown or logged because they can contain credentials. `credit_balance_exhausted` requires adding API credits in the provider's billing settings; changing the key or rebuilding the app cannot restore an exhausted credit balance. After changing `.env`, recreate services with `docker compose up -d api worker web` so the worker receives the new settings. Existing clips retain their historical warnings; create a new job or re-render a clip after fixing the provider account.

For Azure Blob Storage, follow **[docs/AZURE.md](docs/AZURE.md)**. Azure OpenAI endpoints vary by API style; use an endpoint supporting the documented compatible request format or adapt the HTTP client in `selection.py`.

For Firebase Hosting and the Google Cloud migration plan, see **[docs/FIREBASE.md](docs/FIREBASE.md)**. Hosting is configured for the `youtubeshort-webapp` Firebase project (`short-webapp`) and expects the API on Cloud Run; database, authentication, object storage, and queue migrations remain separate work.

## Development

Use Python 3.11 with FFmpeg and FFprobe on PATH. On Windows, use Docker/WSL2 for the RQ worker, which uses POSIX process handling.

```sh
docker compose up -d redis
```

Redis has no published port by default. For native API development, run a separate local Redis or explicitly add a loopback-only Redis port mapping. Then:

```sh
cd backend
python -m venv .venv
# Activate the virtual environment for your shell.
pip install -r requirements.txt
uvicorn app.main:app --reload
# Separate Linux/WSL terminal, from backend:
rq worker --url redis://localhost:6379/0 --serializer json --with-scheduler video
```

Settings are read from the process environment and the current working directory's `.env`. If running natively from `backend`, place a local `.env` there or export the variables.

```sh
cd frontend
npm ci
npm run dev
```

Vite proxies `/api` to port 8000. Run checks:

```sh
cd frontend
npm run build
# From the project root:
docker compose exec api python -m pytest tests -q
```

Backend tests cover interval boundaries, non-overlap, invalid LLM output, fallbacks, subtitle escaping, storage, persistence, upload enqueueing, downloads, byte ranges, and actual FFmpeg rendering. Media tests skip when FFmpeg/FFprobe are unavailable.

For a real model smoke test without Redis, set `DATA_DIR` to a disposable directory, optionally set `HF_HOME` to a model cache, and run `python scripts/smoke_pipeline.py path/to/spoken-video.mp4` from the root. This runs the actual worker function and saves one completed job and clip. It can download the configured Whisper model on first use.

### Job controls and retention

The job screen offers **Cancel job** for queued/running work and **Retry from source** for failures. Retry reuses the retained upload, starts processing from the beginning, and records a new attempt. Attempts, requeues, and last-attempt processing time are visible. Transient connection failures retry with bounded exponential delays; timeouts that kill the RQ worker, bad media, and rendering/configuration failures remain failed for review. Error details stay in worker logs; the browser gets a sanitized explanation.

Cancellation is cooperative: queued work will be skipped, and running work enters `canceling` until it reaches a checkpoint. FFmpeg subprocess waits and frame rendering check frequently; a model download, inference segment, or storage request may have to finish first. Canceled or superseded workers cannot publish completed clips. Pause saves the transcript and completed clips. Resume continues from that checkpoint and restarts any interrupted clip; it is not frame-exact continuation.

The browser receives stages, percentages, and terminal states over `/api/events` using Server-Sent Events. The server checks durable state once per second, sends health/heartbeat events every 15 seconds, and sends a fresh snapshot on reconnect. nginx buffering is disabled for API responses. Job GET endpoints remain available for scripts.

To enforce retention, set `RETENTION_DAYS` and run:

```sh
docker compose exec api python -m app.cleanup --dry-run
docker compose exec api python -m app.cleanup
```

Schedule that command with your host scheduler if desired. It removes the source, completed exports, and partial exports for terminal jobs at or beyond the cutoff. Job records remain with status `expired`; their media and transcript are removed, and retry is disabled. For old records without completion timestamps, the last update or creation time is used. Active jobs are protected. An interrupted deletion remains `expiring` and is retried on the next cleanup run, even if retention is subsequently disabled.

Each cleanup run also removes abandoned application temporary directories older than 24 hours, independently of `RETENTION_DAYS`. OS file leases protect live uploads, previews, and worker directories. Unrecognized directories and legacy temporary directories without leases are left untouched. Normal failures clean their temporary files immediately. Automatic retry requires the scheduler flag already included in Compose.

### CI and end-to-end verification

GitHub Actions runs the frontend production build, all backend tests inside the Python 3.11/FFmpeg image, and an isolated Compose end-to-end test. The test generates original speech with eSpeak NG, uploads a 40-second fixture through nginx, runs real Whisper `tiny.en` and FFmpeg, observes completion over SSE, then downloads and probes the resulting vertical video and audio. No API key is used. Initial execution needs network access to download images, dependencies, and the Whisper model. Compose 2.24.4 or later is needed for the test override file.

Run the same test locally with a separate, disposable project:

```sh
docker compose -p shortsmith-ci -f compose.yaml -f compose.e2e.yaml up --build --abort-on-container-exit --exit-code-from e2e
docker compose -p shortsmith-ci -f compose.yaml -f compose.e2e.yaml logs --no-color
docker compose -p shortsmith-ci -f compose.yaml -f compose.e2e.yaml down -v
```

The final command deletes **only that test project's** volumes. The override publishes no ports, uses `.env.example` instead of your credentials, and forces local storage and selection. CI retains service logs on success or failure.

### Verification performed

- October 17/18, 2026, after Phases 2–5: all **70 backend tests** passed on Windows with local FFmpeg/FFprobe and in the final Python 3.11 Linux Docker image as the non-root runtime user. Coverage includes actual exports, caption/cut timelines, framing fallbacks, ownership/roles/CSRF, concurrent quotas, lifecycle/checkpoint resume, retention, and evaluation metrics/fallbacks.
- Frontend ESLint, **6 Vitest tests**, and the production build passed. Final frontend and backend Docker builds passed. All backend configuration fields are documented in the environment table.
- The final isolated Compose test passed: generated 40-second spoken fixture, nginx upload, Redis/RQ, real CPU Whisper tiny.en, SSE progress, and download/probe of a captioned 720×1280 H.264/AAC export. No paid API was used.
- **2 Playwright/Chrome tests passed** covering upload, download, a single-clip edit/re-render, decoded preview readiness, service diagnostics, persisted themes, and live System appearance. Screenshots were inspected for the editor and dark/light studio. Chrome is used because the test Chromium build lacked H.264 codecs.
- A separate HTTPS stack passed trusted-certificate verification with a temporary self-signed test certificate, login, Secure/HttpOnly/SameSite cookies, CSRF rejection, logout invalidation, security headers, and immutable hashed-asset cache headers. This was a local TLS test, not an external deployment.
- The actual MediaPipe face-landmark model initialized successfully in the non-root CPU worker. Multi-person lip-tracking/framing quality has not been visually validated on labeled footage.
- The offline production-selector evaluation ran natively and in Docker. The synthetic baseline recovered 3 of 8 good moments (precision@2/recall 0.375); all good moments were present in the candidate pool. LLM evaluation was skipped, and its success/failure paths were tested with mocks.
- The running local studio's root-owned data volume caused SQLite write failures. SQLite was backed up before ownership repair; service/browser checks then passed, preserving all 3 existing jobs and 9 exports. Idle RQ heartbeat checks were corrected to use the worker TTL.
- Not run: hosted GitHub Actions, live Azure, successful live LLM ranking/metadata, YouTube OAuth/upload, an OTLP collector, or a separately fault-injected live RQ retry scheduler. External TLS/OIDC deployment was not performed; the implemented optional authentication uses local password accounts. Review real footage and captions before publishing.

## Scope and deployment

The default remains a single-user local studio bound to `127.0.0.1`. Optional multi-user accounts enforce ownership on every media route; see the security and deployment instructions below before external access.

API and worker must share the persistent `/data` volume for SQLite metadata and temporary processing space, even with Azure Blob Storage enabled. Use PostgreSQL and separate durable coordination for multi-host deployments. Jobs have a four-hour processing timeout. The library detects failed/abandoned queue jobs; retained failed sources can be retried. Cancellation, bounded connection retries, and explicit retention cleanup are available as described above. Keep enough disk space for uploads and intermediate video files. Accounts, ownership, quotas, checkpoint pause/resume, and optional OpenTelemetry are available. This remains a single-host deployment, not a distributed multi-tenant service.

Prominent-face framing remains the default. Optional active-speaker mode uses local lip landmarks and speech timing; profiles, occlusion, and multi-person panels may need center/fit mode. Captions and clip choices should be reviewed before publishing. The Azure preview route proxies files through the API and temporarily downloads an export per request; larger deployments should use authenticated short-lived blob access instead.

## References

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper): local transcription and word timestamps.
- [FastAPI uploads](https://fastapi.tiangolo.com/tutorial/request-files/): multipart file handling.
- [RQ workers](https://python-rq.org/docs/workers/): separate background processing.
- [librosa RMS](https://librosa.org/doc/0.11.0/generated/librosa.feature.rms.html): audio energy features.
- [Azure Blob Storage Python quickstart](https://learn.microsoft.com/azure/storage/blobs/storage-quickstart-blobs-python): storage authentication and permissions.

## Clip quality controls (Phase 2)

Choose a minimum, target, and maximum duration (5–180 seconds; default range 30–60). Sentence ends guide selection, then word timestamps trim silent edges. Optional cleanup removes gaps over 0.8 seconds and explicit um/uh/erm/hmm hesitations; captions use the exact same edit timeline. The resulting export may be shorter than the selection range. Classic, word-highlight, and bold captions reserve space at the bottom and right for Shorts controls. Exports apply FFmpeg loudnorm (-16 LUFS, -1.5 dBTP).

Whisper VAD remains enabled. Model/compute choices are per job; unsupported hardware combinations fail visibly. Active-speaker framing combines speech intervals with normalized lip-aperture changes and tracked face positions. It is a heuristic, not identity recognition or diarization. Set FACE_LANDMARK_MODEL to enable local MediaPipe landmarks; missing models or tracking errors fall back visibly. Two-speaker mode stacks the two prominent detected faces and falls back to one face when necessary.

Phase 2 verification: frontend build and all 37 backend tests passed, including actual FFmpeg cut/concatenation exports, all five framing modes (active mode fallback), and caption timeline checks. Multi-person landmark tracking quality has not been visually validated on labeled footage.

## Editing and publishing (Phase 3)

Use **Edit clip** to preview the source, adjust trim handles, correct timestamped caption words, change framing/presets, and re-render only that clip. Existing sibling clips are preserved. Title and description are editable. The optional metadata switch sends a bounded transcript excerpt to your configured LLM; no key or invalid results produce local titles/descriptions/hashtags and a midpoint thumbnail. A suggested frame is extracted as a JPEG. The theme picker offers Light, Dark, and System buttons, remembers your choice, and follows live device appearance changes in System mode. Dark styling covers fields, framing choices, alerts, dialogs, and navigation.

Phase 3 verification: frontend production build and 41 backend tests passed. Tests cover edit bounds, sibling preservation during re-render, metadata fallback, and disabled/duplicate YouTube upload guards. Live YouTube OAuth/upload and browser interaction remain unverified at this stage.

## Security and deployment (Phase 4)

Set AUTH_ENABLED=true and a strong AUTH_ADMIN_PASSWORD, then restart. The first request bootstraps the administrator and assigns existing unowned/local jobs to that administrator. Studio status lets admins create users, assign viewer/editor/admin roles, and disable accounts. Viewer accounts can only read their own media; editors can manage their own jobs; admins additionally manage accounts but cannot browse other users’ media. Disabling an account, changing its password or role, and logging out revoke sessions. The user ID shown in account management is also used for per-user YouTube authorization. Authentication can be omitted only for the original loopback-only single-user mode.

Uploads have durable per-user rate and concurrent-job limits. Storage allocation is transactional and counts source, output, thumbnail, and partial-attempt objects. Failed writes may conservatively retain a reservation until that job is deleted or expires. Delete media from the job screen to reclaim quota. Existing pre-auth metadata is migrated at bootstrap; old untracked orphan files should be reviewed manually. The status panel reports states, failure reasons, requeues, and recorded processing time. API/worker/Redis/storage/FFmpeg paths have health checks. Optional OpenTelemetry exports request status and worker-operation spans without transcript text, filenames, credentials, or raw exceptions.

For HTTPS, supply certificate/key paths, AUTH_ADMIN_PASSWORD, and PUBLIC_ORIGIN in .env, then run `docker compose -f compose.yaml -f compose.https.yaml up --build`. The example exposes only https://localhost:3443 on loopback and removes the direct API port. Use a trusted certificate for the intended hostname and keep SESSION_SECURE=true. For external access, place an authenticated TLS edge in front or deliberately change the HTTPS binding; set PUBLIC_ORIGIN to that exact external origin and preserve HTTPS through the proxy. Never publish the plain API/Redis ports. The app provides local password accounts; OIDC is not implemented.

Runtime containers are non-root. New named volumes inherit the image directory ownership. **Existing root-owned Phase 1 volumes need a one-time ownership migration** before starting the new images: stop the stack and run `docker compose run --rm --no-deps --user root --cap-add CHOWN api chown -R 10001:10001 /data` and `docker compose run --rm --no-deps --user root --cap-add CHOWN worker chown -R 10001:10001 /models`. These commands are limited to the mounted application volumes. Back up SQLite/media first. nginx runs on unprivileged ports and derives its multipart body limit from MAX_UPLOAD_MB. Hashed assets are cached; HTML/API responses are not. Docker base images are digest-pinned and Python direct dependencies are version-pinned; rebuild deliberately when applying updates.

For the optional face model, run `python scripts/download_face_model.py .tools/face_landmarker.task` on the host, then `docker compose cp .tools/face_landmarker.task worker:/models/face_landmarker.task`; ensure UID 10001 can read it and set FACE_LANDMARK_MODEL=/models/face_landmarker.task. Inference then runs locally.

Run frontend checks with `npm run lint`, `npm test`, and `npm run build`. The Playwright test expects the isolated Compose stack plus compose.browser.yaml on port 3150 and a generated fixture at frontend/tests/fixtures/fixture.mp4. It exercises upload, download, theme switching, and a single-clip edit/re-render against the real backend. CI generates and copies the fixture before running Chrome (H.264/AAC codec support is needed). Install it with `npx playwright install --with-deps chrome`.


## Selection evaluation (Phase 5)

Run `python scripts/evaluate_selection.py --output evaluation/current.json` with backend dependencies installed. The versioned synthetic set labels 16 good/bad moments with editorial rationales. The script calls the production selector, records precision, recall, NDCG and temporal overlap, and compares optional LLM reranking only with explicit `--llm`. Missing credentials skip it; provider failures are visibly marked as fallback. See [docs/EVALUATION.md](docs/EVALUATION.md) for the baseline, limitations, and guidance for adding independently labeled real footage. No new environment variables or cloud services are required.

Phase 5 verification: all 59 backend tests passed on Windows and non-root Linux; frontend lint, six unit tests, and production builds passed. The offline baseline was generated without an LLM call.

### Troubleshooting backend connectivity

Open **Studio status** for API, Redis, worker, storage/SQLite, FFmpeg, and FFprobe checks. A working API with unavailable storage is different from an unreachable API; the upload screen reports the failing service, while interrupted SSE updates reconnect automatically and offer a Reconnect button. Inspect `docker compose ps` and `docker compose logs --tail 100 api worker` for details. Idle worker health uses RQ's heartbeat TTL to avoid false alarms.

If logs show `attempt to write a readonly database` after upgrading from a root runtime, use the backed-up ownership migration described above. Setting the container user to root is unnecessary. The October 17/18 local repair backed up SQLite before migrating the existing application volumes and preserved uploaded media.


LLM diagnostics follow-up: the configured key/model/endpoint matched the running worker. One minimal request returned HTTP 429 `credit_balance_exhausted` / `insufficient_quota`. No user transcript was sent in that diagnostic request. Provider-specific warnings and secret-safe logging were added and deployed. All 70 backend tests passed on Windows and non-root Linux; API health passed after deployment. Successful live generation remains unverified until API credits are available. Frontend and end-to-end suites were not repeated for this backend-only diagnostics change.

## Expanded Clip Editor

Open **Edit clip** to review just the selected interval, scrub its timeline, or enter trim times to 0.01 seconds. Changing either boundary resets the selection preview. Playback stops at the end; Restart returns to the start. Edited exports preserve the selected boundaries unless silence cleanup is enabled.

The editor supports 9:16, 16:9, 1:1 and 4:5 aspect ratios; face/active/stacked framing, fit and manual crop with zoom and position; corrected captions; customizable text overlays; 0.5–2× speed; 0–200% audio volume; and video/audio fades. Choose 360–1080 pixels on the short edge, MP4 (H.264/AAC) or WebM (VP9/Opus), and draft/standard/high quality. The live preview shows trim, crop, single-word captions, overlay, speed and visual fades. Face tracking, grouped captions, silence cleanup, audio fades and gain above 100% are applied during rendering and are identified in the preview note. Font rendering can vary between the browser and the export server.

**Generate both with AI**, **Regenerate title**, and **Regenerate description** use the configured OpenAI-compatible LLM to paraphrase the selected transcript's main topic, with instructions against copying dialogue or inventing facts. Generation is explicit and sends only a bounded transcript excerpt from the selected interval. Missing credentials and provider failures show errors while preserving current text. Suggestions for a superseded selection are discarded, and edits typed during generation are preserved. Review all suggestions for accuracy. The renderer uses the reviewed fields without requesting new AI metadata.

**Open thumbnail generator** extracts four frames from the selected interval locally in the browser. Customize optional text, font, size, color, placement and gradient/banner/clean styles; regenerate frames or request an AI title as cover text. Select a frame and download a 1280 × 720 JPEG. **Use this thumbnail** stages it in the editor; **Render this clip** saves that custom cover with the clip and queues rendering. Canceling the editor discards a staged thumbnail. Custom covers survive subsequent renders. Older jobs still need retained word timestamps for editing.

Validation for this update includes backend API and real FFmpeg export tests, frontend interaction tests, and an isolated browser editor test. The browser test uses mocked service responses and real source-video decoding; it does not invoke a paid LLM. Successful live LLM generation still depends on a configured provider with available credits.
=======
# shortsmith-ytshort
A youtube short creation tool
>>>>>>> aa2221367a1a1c4e32f8064cce19378779b827a5
