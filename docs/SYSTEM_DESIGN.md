# System & Architecture Design — VisionFlow Kitchen Hygiene QA

**Version:** `v1.0` (Phase 2 Design)
**Interactive FigJam Board:** [VisionFlow — Kitchen Hygiene System Design](https://www.figma.com/board/pHkIPraCpG0vgt9v4cmboK)
**Related Docs:** [PRD (v1.1)](file:///Users/omarhamdyi.ai/3i/vision-flow/docs/PRD.md) | [AI Feasibility Spike](file:///Users/omarhamdyi.ai/3i/vision-flow/docs/AI_FEASIBILITY_SPIKE.md)

---

## 1. System Architecture

VisionFlow decouples ingestion, scheduling, AI inference, and human review into independently scalable services:

```mermaid
flowchart LR
    subgraph client ["Clients"]
        webApp["QA & Manager Dashboard"]
    end
    subgraph gateway ["Edge Gateway"]
        nginxProxy["Nginx Reverse Proxy"]
    end
    subgraph service ["Core Services"]
        apiService["FastAPI Backend"]
        workerService["Async Vision Worker"]
        grpcInference["gRPC YOLO-Hygiene"]
        notifyService["Notification Dispatcher"]
    end
    subgraph datastore ["Data Stores"]
        postgresDb["PostgreSQL 16"]
        redisStore["Redis Cache & Locks"]
        snapshotStorage["Evidence Snapshots"]
    end
    subgraph async ["Message Broker"]
        rabbitMq["RabbitMQ Queue"]
    end
    subgraph external ["External Systems"]
        rtspCameras["Kitchen RTSP / MediaMTX"]
        alertChannels["Webhook / Telegram"]
    end

    webApp -->|"HTTPS REST"| nginxProxy
    nginxProxy -->|"Routes /api"| apiService
    apiService -->|"Reads & Writes"| postgresDb
    apiService -->|"Cache & Rate Limit"| redisStore
    apiService -->|"Serves Snapshots"| snapshotStorage
    apiService -.->|"Publishes Jobs"| rabbitMq
    rabbitMq -.->|"Consumes Jobs"| workerService
    workerService -.->|"RTSP: Pull Frames"| rtspCameras
    workerService <-->|"gRPC DetectFrame"| grpcInference
    workerService -->|"Cooldown Locks"| redisStore
    workerService -->|"Writes Violations"| postgresDb
    workerService -->|"Saves Snapshots"| snapshotStorage
    apiService -->|"Dispatches Escalation"| notifyService
    notifyService -.->|"Telegram/Webhook: Alert"| alertChannels
```

### Service Responsibilities & Ports

| Service | Role | Port / Exposure |
| :--- | :--- | :--- |
| **`nginx`** | Reverse proxy, static/dashboard serving, request buffering | `:8080` (public edge) |
| **`api`** (`FastAPI`) | REST API, JWT + RBAC, camera/violation/job CRUD, rate limiting, snapshot serving, notification trigger | `:8000` (internal) |
| **`worker`** | Consumes RabbitMQ clip jobs + runs continuous RTSP frame sampling loop for active cameras; applies Rule Engine & Redis cooldowns | Internal |
| **`inference-grpc`** | Runs local pre-trained `KhawlaQuraan/hairnet-gloves-yolov8-v5` (`best.pt`) over gRPC (`DetectFrame`) | `:50051` (internal) |
| **`postgres`** (`16-alpine`) | System of record for `users`, `cameras`, `violations`, `jobs` | `:5432` (host `5439`) |
| **`redis`** (`7-alpine`) | Cooldown locks (`SET NX EX`), API rate limiting, dashboard query cache-aside | `:6379` (internal) |
| **`rabbitmq`** (`3-management`) | Durable job queue for recorded `.mp4` clip analysis with manual ACKs | `:5672` / `:15672` |
| **`mediamtx`** | Local RTSP stream simulator for reproducible live-kitchen demos without physical CCTV | `:8554` (RTSP) |

---

## 2. Live Monitoring & QA Escalation Flow

```mermaid
sequenceDiagram
    title Live Monitoring & QA Escalation Flow
    participant RTSPCamera
    participant VisionWorker
    participant gRPCYOLO
    participant Redis
    participant Postgres
    participant QAReviewer
    participant FastAPI
    participant BranchManager

    VisionWorker->>RTSPCamera: Sample frame every 2s
    RTSPCamera-->>VisionWorker: Raw JPEG frame
    VisionWorker->>gRPCYOLO: DetectFrame via gRPC
    gRPCYOLO-->>VisionWorker: Bare Hand conf 0.71
    VisionWorker->>Redis: SET cooldown lock NX EX 120
    Redis-->>VisionWorker: Lock acquired
    VisionWorker->>Postgres: INSERT violation pending_review
    QAReviewer->>FastAPI: GET /api/v1/violations?status=pending_review
    FastAPI-->>QAReviewer: Violation card + snapshot URL
    QAReviewer->>FastAPI: POST /api/v1/violations/id/confirm
    FastAPI->>Postgres: UPDATE status confirmed + staffNote
    FastAPI-)BranchManager: Send Webhook/Telegram alert + snapshot
    BranchManager->>FastAPI: POST /api/v1/violations/id/action
```

---

## 3. Data Model (ERD) & Violation State Machine

```mermaid
erDiagram
    direction LR
    USERS ||--o{ JOBS : submits
    USERS ||--o{ VIOLATIONS : reviews
    CAMERAS ||--o{ VIOLATIONS : triggers
    CAMERAS ||--o{ JOBS : analyzes
    JOBS ||--o{ VIOLATIONS : produces

    USERS {
        int id PK
        string email UK
        string fullName
        string role "admin | qa_reviewer | branch_manager"
        datetime createdAt
    }
    CAMERAS {
        int id PK
        string name
        string branchName
        string rtspUrl "Masked in responses"
        json rulesEnabled "no_gloves, no_hairnet"
        bool isActive
        bool shadowMode
        datetime createdAt
    }
    VIOLATIONS {
        int id PK
        int cameraId FK
        int jobId FK "Nullable for live RTSP"
        string ruleType "no_gloves | no_hairnet"
        string label "Bare Hand | Bare Hair"
        float confidence
        string severity "high | medium"
        string snapshotPath
        string status "pending_review | confirmed | dismissed"
        int reviewedBy FK
        string staffNote
        string managerAction "none | verbal_warning | written_warning | penalty"
        datetime createdAt
    }
    JOBS {
        int id PK
        int ownerId FK
        int cameraId FK
        string title
        string videoSource
        string status "pending | processing | completed | failed"
        datetime createdAt
    }
```

### Violation Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> pending_review : AI detects rule violation + snapshot saved
    pending_review --> confirmed : QA Reviewer confirms (optional staffNote)
    pending_review --> dismissed : QA Reviewer marks false alarm
    confirmed --> action_logged : Branch Manager logs warning/penalty
    dismissed --> [*] : Stored as negative sample for v2 training
    action_logged --> [*] : Archived in audit report
```

---

## 4. API Contract Summary

- **Auth & RBAC (`/api/v1/auth/*`):**
  - `POST /register`, `POST /login` (rate-limited), `GET /me`.
  - Roles: `admin`, `qa_reviewer`, `branch_manager`.
- **Kitchens / Cameras (`/api/v1/cameras`):**
  - `POST /api/v1/cameras` (`admin`) — register kitchen, masked `rtsp_url`, `rules_enabled` (`["no_gloves", "no_hairnet"]`), `shadow_mode`.
  - `GET /api/v1/cameras` — list kitchens with masked RTSP credentials.
  - `PATCH /api/v1/cameras/{id}` (`admin`) — toggle `is_active`, `shadow_mode`, or active rules.
- **Violations Inbox & Audit (`/api/v1/violations`):**
  - `GET /api/v1/violations` — filter by `status`, `camera_id`, `rule_type`, `severity` (cached in Redis, invalidated on writes).
  - `GET /api/v1/violations/{id}/snapshot` — serve annotated evidence image.
  - `POST /api/v1/violations/{id}/confirm` (`qa_reviewer`, `admin`) — confirm violation + optional `staff_note`, trigger Webhook/Telegram alert unless camera is in `shadow_mode`.
  - `POST /api/v1/violations/{id}/dismiss` (`qa_reviewer`, `admin`) — mark false alarm.
  - `POST /api/v1/violations/{id}/action` (`branch_manager`, `admin`) — log `verbal_warning | written_warning | penalty`.
  - `GET /api/v1/violations/stats` & `GET /api/v1/violations/export` (`csv` / `json`).
- **On-Demand Clip Jobs (`/api/v1/jobs`):**
  - `POST /api/v1/jobs/upload` — upload `.mp4` clip, enqueue to RabbitMQ, return `202 Accepted`.
- **Observability:**
  - `GET /health/live` (process alive) & `GET /health/ready` (verifies Postgres, Redis, RabbitMQ, gRPC channel).

---

## 5. Capacity & Performance Math (Grounded in Phase 1 Spike)

- **Measured CPU Inference Latency:** `~601 ms` mean (`607 ms` p95) per `640x480` frame (`~1.66 FPS` max single-worker throughput).
- **Sampling Cadence:** `0.5 FPS` (**1 frame every 2 seconds**) per active kitchen camera.
- **Headroom:** A single `worker` + `inference-grpc` pair on a standard laptop CPU comfortably monitors **1–2 live kitchens** concurrently (`~30%–60%` CPU duty cycle) with zero GPU and zero API cost.
- **Horizontal Scaling:** Add `worker` and `inference-grpc` replicas behind gRPC/RabbitMQ when onboarding additional branches.

---

## 6. Production Failure Modes & Mitigations

| Failure Mode | Mitigation |
| :--- | :--- |
| **RTSP Stream Disconnect / Camera Reboot** | Worker catches FFmpeg/OpenCV read errors, logs structured warning, and retries with exponential backoff (`2s -> 4s -> 8s -> max 60s`) without crashing other cameras. |
| **Worker Crash Mid-Job** | RabbitMQ uses `manual ack` (`basic_ack` only after Postgres commit); unacked jobs are automatically redelivered on worker restart. |
| **Alert Fatigue / Duplicate Violations** | Redis `SET cooldown:{camera_id}:{rule_type} 1 NX EX 120` deduplicates continuous violations into 1 incident per 2-minute window. |
| **False Positives During Pilot Rollout** | Per-camera `shadow_mode=true` logs violations to Inbox for QA calibration while suppressing live manager notifications. |
| **Secret & Credential Leakage** | RTSP URLs with `user:pass@` are masked in all API responses and logs; API fails fast on startup if `ENV=production` uses the default `JWT_SECRET_KEY`. |
