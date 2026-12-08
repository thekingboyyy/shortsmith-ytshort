# Firebase and Google Cloud deployment

This repository is prepared to serve the React frontend from Firebase Hosting and proxy `/api/**` to a Cloud Run service named `shortsmith-api` in `us-central1`. Firebase confirms the project display name is `youtubeshort-webapp` and its project ID is `short-webapp`; the supplied web app configuration matches that project. The Hosting rewrite does not deploy or provision the API service.

## Current migration boundary

The application is not yet a Firebase-native backend. Firebase Hosting is configured, but the existing API still uses SQLite, Redis/RQ, local/Azure object storage, and locally managed accounts. The video worker depends on FFmpeg, faster-whisper, OpenCV, and librosa, so it must remain in a container service such as Cloud Run or another Google Cloud compute service. Firebase Functions are not a suitable place for that long-running media pipeline.

The provided Firebase web configuration is public client configuration. It identifies the Firebase project; it is not a server credential. Do not put service account keys, Gemini keys, or other secrets in frontend environment variables.

## Deploy the frontend

1. In Firebase Console, confirm that `youtubeshort-webapp` (project ID `short-webapp`) is the intended project, enable Firebase Hosting, and add the desired site/domain.
2. Install and sign in to the Firebase CLI, then build the static frontend and deploy Hosting from the repository root:

   ```powershell
   cd frontend
   npm ci
   npm run build
   cd ..
   firebase deploy --only hosting
   ```

3. Cloud Run requires a Cloud Billing account. This project currently shows the Spark plan; linking billing upgrades it to Blaze. Enable the Cloud Run API, then create and secure a Cloud Run service named `shortsmith-api` in `us-central1` before using API routes on the hosted site. It must be reachable by Firebase Hosting's server-side rewrite. Set the backend's `PUBLIC_ORIGIN` to the Firebase Hosting origin and `SESSION_SECURE=true` for HTTPS. Firebase Hosting's Cloud Run rewrite has a 60-second request limit, so large uploads must move to direct Cloud Storage uploads as described above.

The current upload endpoint accepts files up to 2 GB. Firebase Hosting rewrites are not a suitable large-video upload path. Before production use, migrate uploads to direct resumable Cloud Storage uploads using short-lived server-authorized upload sessions, then enqueue processing only after validating the uploaded object.

## Recommended service mapping

| Current responsibility | Google/Firebase destination | Migration work |
| --- | --- | --- |
| React static site | Firebase Hosting | Configured here; build and deploy required |
| User sign-in and identity | Firebase Authentication | Replace local username/password form, verify Firebase ID tokens in FastAPI, map Firebase UIDs to ownership and roles |
| Job/account metadata | Firestore | Port SQLite schemas and conditional lifecycle updates; use per-user authorization rules and indexes |
| Source videos, exports, thumbnails | Cloud Storage for Firebase | Port storage adapter; use private objects, UID-scoped rules, resumable uploads, lifecycle retention, and signed downloads |
| Redis/RQ queue | Cloud Tasks or Pub/Sub with Cloud Run workers/jobs | Preserve idempotency, retries, cancellation, progress, and durable job state |
| FFmpeg/Whisper processing | Cloud Run Jobs or container workers | Build and deploy the existing Python image; size CPU, memory, ephemeral disk, timeout, and concurrency for video workloads |
| Optional LLM reranking | Gemini API (or Vertex AI) | Existing OpenAI-compatible client can be configured for a compatible Gemini endpoint; keep credentials in Secret Manager and validate JSON output/fallback behavior |
| API hosting | Cloud Run | Configure service identity, minimum/maximum instances, request timeout, secrets, health checks, and access from Hosting rewrites |
| Logs and traces | Cloud Logging, Error Reporting, Cloud Trace | Connect existing application logs/OpenTelemetry and define retention/alerts |

## Security requirements before opening access

- Enable Firebase Authentication providers and restrict account creation to the intended audience.
- Change the frontend to send Firebase ID tokens; verify them server-side with Firebase Admin SDK. Never trust a UID supplied in request data.
- Migrate every ownership check and role check before turning off local authentication. Store roles in trusted server-controlled claims or protected Firestore documents.
- Add Firestore and Storage rules that require authentication and enforce ownership. Test rules in the Firebase Emulator Suite before deployment.
- Keep buckets private. Do not expose long-lived download tokens for source videos or exports.
- Store Gemini/Vertex and YouTube credentials in Secret Manager, grant access to the Cloud Run service identity only, and set quotas/budgets.
- Preserve upload quotas, rate limits, retention cleanup, and audit logs when moving state to managed services.

## AI configuration

The existing selector already calls a configurable OpenAI-compatible JSON chat endpoint. It can be pointed at a Gemini-compatible endpoint by setting `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY` on the backend service. These are server-side settings; do not expose them as `VITE_*` variables. Confirm the chosen Gemini model supports the app's JSON-object response format and review data handling before sending transcript excerpts to a hosted model. The local scoring path remains available when no key is configured.

## Remaining work

This setup intentionally does not claim that Firestore, Firebase Authentication, Cloud Storage, Cloud Tasks, or Gemini are wired into the application. Those migrations need coordinated backend changes and data migration. Existing local job records and stored media are not copied automatically by Firebase Hosting deployment.
