# Product Requirements Document (PRD): VisionFlow — Kitchen Hygiene & Food Safety QA

**Version:** `v1.1` (Phase 1 AI Spike Locked)
**Status:** Locked — Verified by Phase 1 AI Feasibility Spike
**Target:** Production-ready v1 MVP & Real-Restaurant Pilot

---

## 1. Overview & Problem Statement

Restaurants, cloud kitchens, and food manufacturing facilities rely on CCTV cameras to enforce food safety and hygiene compliance (gloves, hairnets, masks). Today, this monitoring is done **manually**:

- Dedicated staff watch 4–8 kitchen camera feeds for 10+ hours/day, leading to **human fatigue and missed violations**.
- When a violation is spotted, the monitor manually takes a screenshot and sends it over **unstructured WhatsApp messages** to a branch/staff manager.
- There is **no centralized audit trail**, no cooldown/deduplication, and no structured tracking of repeat violations or disciplinary actions.

**VisionFlow** automates continuous kitchen CCTV monitoring using local pre-trained computer vision, surfaces only actionable violation snapshots to a Human-in-the-Loop QA reviewer, and dispatches structured alerts with evidence to branch managers.

---

## 2. Target Users & Roles (RBAC)

| Role | Who They Are | Core Responsibility |
| :--- | :--- | :--- |
| **`qa_reviewer`** | QA Monitor / Hygiene Auditor | Reviews AI-flagged violation snapshots in seconds (`Confirm` or `Dismiss`). Ensures **Human-in-the-Loop** verification so no staff member is penalized purely by automated AI. |
| **`branch_manager`** | Branch / Staff Manager | Receives escalated confirmed violations with evidence snapshots, logs corrective/disciplinary actions (`verbal_warning`, `written_warning`, `penalty`), tracks repeat compliance trends per kitchen/shift, and exports audit reports. |
| **`admin`** | System / Operations Admin | Manages kitchens/cameras (`RTSP` sources), user accounts/roles, and global hygiene policy settings. |

---

## 3. Core User Flows

### Flow 1 — One-Time Kitchen & Camera Setup (`admin`)
1. Register each kitchen/station (e.g., `Kitchen 1 - Prep`, `Kitchen 2 - Packing`, `Kitchen 3 - Grill`) with its `RTSP` stream URL (credentials masked in logs and API responses).
2. Toggle which supported v1 hygiene rules are active for that kitchen.
3. Activate monitoring (happens once; no daily manual video uploads required).

### Flow 2 — Continuous Background Monitoring (Automated System)
1. A dedicated worker samples frames from active kitchen `RTSP` streams (locally simulated via `MediaMTX` + `FFmpeg` during development/demo).
2. Frames are sent to the `inference-grpc` service running a local pre-trained YOLO-Hygiene model.
3. The Rule Engine checks active kitchen rules, applies temporal confirmation + **Redis cooldown deduplication** (preventing alert spam for the same ongoing incident), draws bounding boxes onto an **annotated evidence snapshot**, and stores a violation record in `pending_review` state.

### Flow 3 — QA Review & Escalation (`qa_reviewer`)
1. QA opens the **Violations Inbox** showing `pending_review` cards (kitchen name, timestamp, rule violated, confidence, and evidence snapshot).
2. QA clicks **Dismiss** (false alarm) or **Confirm & Escalate** (optionally adding a staff/shift note).
3. On confirmation, the Notification Dispatcher automatically sends a structured alert (kitchen, time, violation type, evidence snapshot) to the `branch_manager` via **Webhook / Telegram**.

### Flow 4 — Manager Action & Compliance Audit (`branch_manager`)
1. Manager reviews confirmed violations and logs the action taken (`verbal_warning`, `written_warning`, `penalty`).
2. Dashboard displays per-kitchen violation counts, violation-type breakdown, and QA confirmation rate.
3. Manager exports structured compliance reports (`CSV` / `JSON`).

### Flow 5 — On-Demand Clip Analysis (Secondary Pilot / Audit Flow)
1. To evaluate VisionFlow on an existing restaurant DVR before connecting live `RTSP`, a user uploads a recorded `.mp4` clip.
2. The same async pipeline + Rule Engine processes the clip and populates the Violations Inbox and audit reports.

---

## 4. v1 Supported Hygiene Criteria (Locked via AI Spike)

Verified in [AI_FEASIBILITY_SPIKE.md](file:///Users/omarhamdyi.ai/3i/vision-flow/docs/AI_FEASIBILITY_SPIKE.md) using **`KhawlaQuraan/hairnet-gloves-yolov8-v5`** (`best.pt`, `83.65 MB`, `~601 ms` CPU mean latency, default `conf >= 0.45`):

- **Gloves Compliance (`no_gloves`):** Maps from model class **`Bare Hand`** (Severity: `high`). Compliant **`Glove`** detections are annotated for QA context.
- **Headwear / Hairnet Compliance (`no_hairnet`):** Maps from model class **`Bare Hair`** (Severity: `medium`). Compliant **`Hairnet`** detections are annotated for QA context.
- *(Note: Face mask detection was dropped from v1 after the spike showed construction/industrial PPE models do not generalize to kitchen scenes; mask/dropped-food rules move to v2 custom fine-tuning.)*

---

## 5. Scope Boundaries

### In-Scope (v1 MVP & Real-Restaurant Pilot)
- Multi-kitchen `RTSP` monitoring + local `MediaMTX` RTSP stream simulator for reproducible demos.
- Local pre-trained YOLO-Hygiene inference over `gRPC` (zero cloud API cost, zero rate limits, CPU-capable).
- Decoupled async pipeline: `FastAPI` + `RabbitMQ` + dedicated `Worker` + `PostgreSQL` + `Redis` (cooldown locks, rate limiting, cache-aside).
- Human-in-the-Loop Violations Inbox, evidence snapshot viewer, manager action logging, and Webhook/Telegram escalation.
- Secondary recorded `.mp4` clip analyzer.
- Production hardening: `/health/live` & `/health/ready`, structured JSON logging, secret validation, non-root Docker, `docker compose up --build`, pytest suite + GitHub Actions CI.

### Out-of-Scope / Non-Goals (v2 Roadmap)
- **Custom Model Training / Fine-Tuning:** Complex behaviors (e.g., dropped food, bare-hand food contact) require custom labeled datasets. Every `Confirm` / `Dismiss` in v1 builds a labeled snapshot dataset for v2 fine-tuning.
- **Conversational AI Agent:** Direct 1-click Inbox actions + deterministic notifications are faster, cheaper, and 100% deterministic compared to a chat agent.
- **Face Recognition / Biometric Employee ID:** Excluded due to overhead CCTV angles, hairnets/masks occluding faces, and workplace privacy concerns. Handled in v1 via `kitchen + exact timestamp + optional QA/manager note`.
- **Kubernetes Manifests:** Deferred beyond v1; single-command Docker Compose + CI is prioritized for reliability and pilot portability.

---

## 6. Success Metrics & Real-Restaurant Pilot Plan

- **Audit Time Reduction:** Shift hygiene review reduced from ~45–60 min of manual scrubbing to **< 5 min** of Inbox triage.
- **Alert Deduplication:** Redis cooldown ensures **at most 1 incident** per rule/kitchen per cooldown window (no alert fatigue).
- **Pilot Rollout (Shadow Mode):** First 48 hours at a pilot restaurant run in **Shadow Mode** (logging `pending_review` violations without live manager alerts) to calibrate confidence thresholds and cooldowns with the QA reviewer before enabling live escalation.

---

## 7. Living Document / Iteration Log

| Version | Date | Milestone | Summary of Changes |
| :--- | :--- | :--- | :--- |
| `v1.0` | 2026-12-27 | Phase 0 Discovery | Initial PRD capturing Kitchen Hygiene QA problem, personas, 5 core flows, v1 scope/non-goals, and Shadow Mode pilot plan. |
| `v1.1` | 2026-12-27 | Phase 1 AI Spike | Locked `KhawlaQuraan/hairnet-gloves-yolov8-v5` (`Bare Hand` → `no_gloves`, `Bare Hair` → `no_hairnet`), `conf >= 0.45`, `~601 ms` CPU latency; dropped `no_mask` to v2. |
