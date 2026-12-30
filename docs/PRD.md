# Product Requirements Document (PRD): SightQA — Kitchen Hygiene & Food Safety QA

**Version:** `v1.2` (Synced with Live v1 Implementation)
**Status:** Implemented — Live Docker Compose Stack
**Target:** Multi-Tenant Kitchen Hygiene Monitoring MVP

---

## 1. Overview & Problem Statement

Restaurants and cloud kitchens rely on CCTV cameras to enforce food safety and hygiene compliance (gloves compliance). Monitoring cameras manually leads to **human fatigue and missed violations**, while manual screenshots sent over chat lack centralized audit trails and per-camera history.

**SightQA** automates continuous kitchen CCTV monitoring, surfaces flagged violation snapshots to an **Organization Admin** in **Alerts Review**, and dispatches confirmed alerts with evidence directly to **Telegram**.

---

## 2. Target Users & Roles (Multi-Tenant RBAC)

| Role | Who They Are | Core Responsibility |
| :--- | :--- | :--- |
| **`super_admin`** | Platform Owner | Manages tenant organizations (suspend/activate) and views platform-wide KPIs in **Platform Admin**. |
| **`admin`** | Restaurant / Organization Admin | Manages their organization's live cameras, Pause/Resume state, per-camera **Telegram** channels, **Alerts Review** (`Confirm` / `Dismiss` with shift notes), and **Dashboard** analytics. |

---

## 3. Core User Flows

### Flow 1 — Organization & Camera Setup (`admin`)
1. Register an account via **Create Account** (automatically provisions an isolated restaurant organization).
2. Add a live kitchen camera (`Branch Name`, `Camera Name`, `RTSP URL`, and optional `Alert Channel` `telegram://<chat_id>`), or use the built-in **`Stream Simulator [TESTING]`** to broadcast a local `.mp4` clip as a live RTSP stream.
3. Toggle **⏸ Pause / ▶ Resume** directly inside any camera's workspace at any time.

### Flow 2 — Continuous Background Monitoring (Automated System)
1. The `worker` samples `1280:-2` (720p) frames from active cameras every `5` seconds (`LIVE_SAMPLE_INTERVAL_SECONDS=5`).
2. Frames are sent over `gRPC` to `inference-grpc` (`YOLOv8s-Worldv2` locally, or `Gemini Vision` `gemini-3.5-flash-lite` when `GEMINI_API_KEY` is configured).
3. When a `Bare Hand` violation is detected outside the per-camera **Redis cooldown window** (`15s` default), the worker draws bounding boxes onto an annotated evidence snapshot and records a `pending_review` violation.

### Flow 3 — Alerts Review & Telegram Escalation (`admin`)
1. Admin opens **Alerts Review** (or clicks **Inspect** inside a specific camera workspace, which scopes the inbox strictly to that camera) showing per-camera grouped alerts (`#1`, `#2`, `#3`...).
2. Admin inspects the evidence snapshot, optionally writes a **QA / Shift Note**, and clicks **Dismiss** (false positive) or **Confirm & Notify**.
3. On confirmation (provided an Alert Channel is configured on the camera), RabbitMQ routes the event to `notifier`, which sends the photo + structured details (`Restaurant`, `Branch`, `Camera`, `Time`, `Note`) to **Telegram**.

### Flow 4 — Monthly Dashboard Analytics & Soft-Delete Retention
1. Dashboard displays Compliance Rate, Active Cameras, Pending Reviews, Total Alerts, Trend Chart, and Camera History across `Today / 2D / 7D / 30D`.
2. Deleting a camera soft-deletes it (`deleted_at`), removing it from **Live Cameras** and **Alerts Review** while preserving its historical alerts in the **Dashboard** (`REMOVED / Archived`).

---

## 4. v1 Supported Hygiene Criteria

- **Gloves Compliance (`no_gloves`):** Detects **`Bare Hand`** violations (Severity: `high`) and annotates compliant **`Glove`** detections for context.
- **Pluggable Model Interface:** Runs local `YOLOv8s-Worldv2` on CPU by default or `Gemini Vision` (`gemini-3.5-flash-lite`) via `GEMINI_API_KEY` behind the same `gRPC` contract, ready for custom fine-tuned `.pt` weights in `v2`.

---

## 5. Scope Boundaries

### In-Scope (v1)
- Multi-tenant SaaS (`Super Admin` + per-restaurant `Organization Admin` isolation).
- Live `RTSP` monitoring + built-in `MediaMTX` `Stream Simulator [TESTING]` + live browser viewing.
- Decoupled async pipeline: `FastAPI` + `RabbitMQ` + `Worker` + `PostgreSQL` + `Redis` (rate limiting, cache-aside, per-camera cooldowns) + `gRPC` inference + `Notifier` (`Telegram`).
- Soft-delete camera retention for monthly Dashboard analytics.
- Production hardening: `/health/live` & `/health/ready`, masked RTSP credentials, secret validation, non-root Docker, `docker compose up --build`, and `pytest` suite.

### Out-of-Scope / Future Work (`v2`)
- **Custom Model Fine-Tuning & Multi-Class PPE:** Train custom weights for gloves, transparent gloves, hairnets, and aprons.
- **Per-Person Tracking (`ByteTrack` / `DeepSORT`):** Upgrade from per-camera Redis cooldowns to per-person track deduplication.
- **Cloud Object Storage:** Migrate local `storage/` and `uploads/` volumes to S3 / MinIO with pre-signed URLs.
- **Observability & CI/CD:** Prometheus/Grafana metrics and GitHub Actions CI pipelines.

---

## 6. Living Document / Iteration Log

| Version | Date | Milestone | Summary of Changes |
| :--- | :--- | :--- | :--- |
| `v1.0` | 2026-12-27 | Phase 0 Discovery | Initial PRD capturing Kitchen Hygiene QA problem and core flows. |
| `v1.1` | 2026-12-28 | Phase 1 AI Spike | Benchmarked 4 local models (`AI_FEASIBILITY_SPIKE.md`) and selected `YOLOv8s-Worldv2` behind `gRPC`. |
| `v1.2` | 2026-12-30 | Live v1 Shipped | Synced PRD with 2-role Multi-Tenant SaaS, per-camera Telegram alerts, optional Gemini Vision, Pause/Resume, and soft-delete Dashboard analytics. |
