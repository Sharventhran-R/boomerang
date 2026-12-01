# Boomerang Security Architecture Blueprint
**Phase 10.1 — Technical Security Architecture & Control Specifications**

---

## 1. Security Architecture Overview

The Boomerang security architecture establishes defense-in-depth across the application's presentation, application, data, and asynchronous processing tiers. It is designed to maintain high availability and seamless community collaboration while rigorously defending against spam, location stalking, credential theft, recovery fraud, and resource exhaustion.

```text
                                 [CLIENTS]
                   Flutter Android / iOS / Desktop Web
                                     │
                             (TLS 1.3 / HTTPS)
                                     ▼
               ┌───────────────────────────────────────────┐
               │         API GATEWAY / INGRESS             │
               │  - Reverse Proxy (Nginx / Cloudflare)     │
               │  - IP Rate Limiting & TLS Termination     │
               │  - Security Headers (HSTS, CSP, XFO)      │
               └─────────────────────┬─────────────────────┘
                                     │
                                     ▼
               ┌───────────────────────────────────────────┐
               │          FASTAPI APPLICATION CORE         │
               │  ┌─────────────────────────────────────┐  │
               │  │ Rate Limiting & Quota Middleware    │  │
               │  └──────────────────┬──────────────────┘  │
               │                     ▼                     │
               │  ┌─────────────────────────────────────┐  │
               │  │ Authentication & Session (JWT)      │  │
               │  └──────────────────┬──────────────────┘  │
               │                     ▼                     │
               │  ┌─────────────────────────────────────┐  │
               │  │ Authorization & Ownership Guards    │  │
               │  └──────────────────┬──────────────────┘  │
               │                     ▼                     │
               │  ┌─────────────────────────────────────┐  │
               │  │ Location Privacy & Obfuscation      │  │
               │  └──────────────────┬──────────────────┘  │
               │                     ▼                     │
               │  ┌─────────────────────────────────────┐  │
               │  │ Image Sanitization Pipeline (EXIF)  │  │
               │  └──────────────────┬──────────────────┘  │
               │                     ▼                     │
               │  ┌─────────────────────────────────────┐  │
               │  │ Report Creation Quota Service       │  │
               │  └─────────────────────────────────────┘  │
               └─────────┬───────────────────────┬─────────┘
                         │                       │
           (PostgreSQL Wire / PostGIS)       (S3 API / TLS)
                         │                       │
                         ▼                       ▼
            ┌─────────────────────────┐ ┌─────────────────┐
            │ PostgreSQL 16 + PostGIS │ │ MinIO / AWS S3  │
            │ - Quota Reservations    │ │ - Sanitized     │
            │ - Atomic Outbox Events  │ │   Photos        │
            │ - Fuzzed vs Raw Geoms   │ └─────────────────┘
            │ - User Data & Auth      │
            └────────────┬────────────┘
                         │
                  (aiokafka / TLS)
                         │
                         ▼
            ┌─────────────────────────┐
            │ Apache Kafka KRaft 3.8  │
            │ - Sanitized Event Bus   │
            └────────────┬────────────┘
                         │
             ┌───────────┴───────────┐
             ▼                       ▼
   ┌───────────────────┐   ┌───────────────────┐
   │ Matching Worker   │   │ Push Dispatcher   │
   │ (PostGIS Engine)  │   │ (FCM v1 / WebPush)│
   └───────────────────┘   └───────────────────┘
```

---

## 2. Authentication & Session Boundaries

### 2.1 Token Lifecycle & Cryptographic Specifications
1. **Access Tokens**:
   - Format: Stateless JSON Web Token (JWT), signed with `HS256` or `RS256` using `settings.SECRET_KEY`.
   - Expiration: Strict 15-minute window (`ACCESS_TOKEN_EXPIRE_MINUTES = 15`).
   - Standard Claims:
     - `sub`: User UUID string.
     - `type`: Fixed value `"access"`.
     - `iat`: Issued-at UTC timestamp.
     - `exp`: Expiration UTC timestamp.
     - `jti`: Unique token UUID (for emergency revocation tracking).
2. **Refresh Tokens**:
   - Generation: Cryptographically secure 256-bit entropy via `secrets.token_urlsafe(32)`.
   - Storage: Raw refresh tokens are **never stored** in the database. The database records `UserSession.refresh_token_hash = sha256(token)`.
   - Expiration: 30 days (`REFRESH_TOKEN_EXPIRE_DAYS = 30`).
   - Rotation: Single-use rotation on every `/api/v1/auth/refresh`. Calling refresh atomically revokes the existing session (`revoked_at = now()`) and issues a fresh refresh token and access token in the same transaction.
3. **Session Invalidation & Logout**:
   - Immediate refresh token revocation: `/api/v1/auth/logout` sets `revoked_at = now()` on the target session.
   - User-level token revocation timestamp: Introduce `User.tokens_invalid_before` timestamp. When a user changes password, logs out of all devices, or is suspended, `tokens_invalid_before` is updated to `now()`. Any access token issued prior to this timestamp is rejected immediately in `get_current_user`.

### 2.2 Password Policy & Hashing
- Algorithm: Argon2id via `argon2-cffi` (`ph = PasswordHasher()`).
- Complexity Requirements:
  - Minimum length: 10 characters.
  - Maximum length: 128 characters (prevents CPU denial of service during hashing).
  - Entropy check: Minimum Shannon entropy or rejection of top 10,000 common passwords.
  - No character class restrictions that encourage weak predictable substitutions (e.g. `P@ssword1!`).

---

## 3. Authorization Enforcement & BOLA/IDOR Defense

### 3.1 Declarative Authorization Pattern
FastAPI dependencies must explicitly enforce authorization boundaries rather than relying on ad-hoc controller code. Every route accessing a sensitive resource must pass through an authorization dependency:

```python
# Conceptual Dependency Pattern for Phase 10.2
async def require_report_owner(
    report_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Report:
    report = await report_service.get_report_by_id(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.created_by_user_id != current_user.id:
        raise HTTPException(
            status_code=403, detail="Not authorized to modify this report"
        )
    return report
```

### 3.2 Subsystem Authorization Matrices

#### Reports Subsystem
- **Create**: Any authenticated user within quota limits.
- **Read (Single/List)**: Public (with location obfuscation applied).
- **Update (Title/Description/Category/Location)**: Creator only, report must be `ACTIVE`.
- **Status Change**:
  - `ACTIVE` $\rightarrow$ `CANCELLED`: Creator only.
  - `ACTIVE` $\rightarrow$ `RESOLVED`: Creator only (or automatically via completed recovery request).
  - `RESOLVED` / `CANCELLED` / `EXPIRED`: Immutable terminal states.
- **Upload Image**: Creator only, report must be `ACTIVE`, max 5 images.
- **Delete Image**: Creator only.

#### Matches Subsystem
- **List Matches for Report**: Creator of the report only (`report.created_by_user_id == current_user.id`).
- **Get Match Detail**: Creator of `report_missing` OR creator of `report_found` only. All other users receive 403 Forbidden.

#### Recovery Requests Subsystem
- **Create**: Authenticated user, `report.status == ACTIVE`, requester $\neq$ report creator, no existing pending/accepted request.
- **View**: Requester OR Recipient (report creator) only.
- **State Transitions**:
  - `PENDING` $\rightarrow$ `ACCEPTED`: Recipient only.
  - `PENDING` $\rightarrow$ `REJECTED`: Recipient only.
  - `PENDING` $\rightarrow$ `CANCELLED`: Requester only.
  - `ACCEPTED` $\rightarrow$ `CANCELLED`: Requester or Recipient.
  - `ACCEPTED` $\rightarrow$ `COMPLETED`: Requires **mutual verification handshake** (see Section 7).

#### Notifications & Devices Subsystem
- **List/Read Notifications**: Target user only (`notification.user_id == current_user.id`).
- **Register Device**: Authenticated user; deactivates identical token on any other account. Max 10 active devices per user.
- **Deactivate Device**: Device owner only (`device.user_id == current_user.id`).

---

## 4. Report Creation Limits & Quota Architecture

### 4.1 Authoritative Business Policy
1. **Missing Reports**:
   - **Daily Limit**: Maximum 5 Missing reports per user per calendar day.
   - **Active Cap**: Maximum 10 simultaneously active Missing reports per user.
   - **Reset Timezone**: Midnight Asia/Kolkata (`UTC+05:30`).
   - **Non-Refundable**: Cancelling, deleting, expiring, or resolving a report consumes its slot permanently for that calendar day.
   - **Active Cap Accounting**: Only reports with `status == ACTIVE` count toward the 10 active cap.
2. **Found Reports (Progressive Trust Tiers)**:
   - **New Account Tier**: Maximum 5 Found reports per calendar day.
   - **Established Account Tier**: Maximum 15 Found reports per calendar day.
   - **Trusted Account Tier**: Maximum 30 Found reports per calendar day.
   - **No Unlimited Tier**: All tiers are strictly bounded.
   - **Single Item Invariant**: Each distinct physical item found must be reported individually. No multi-item batch reports.

### 4.2 Account Trust Progression Model
Progression between Found-report tiers is automatic, deterministic, and resistant to Sybil manipulation:

```text
               ┌───────────────────────┐
               │      NEW ACCOUNT      │ (Limit: 5 Found / day)
               └───────────┬───────────┘
                           │
                           │ Requirements:
                           │  - Account age >= 7 days
                           │  - Email verified (when available)
                           │  - >= 2 legitimate completed recoveries OR
                           │    >= 3 reports with non-spam status for 7+ days
                           │  - Zero moderation flags
                           ▼
               ┌───────────────────────┐
               │  ESTABLISHED ACCOUNT  │ (Limit: 15 Found / day)
               └───────────┬───────────┘
                           │
                           │ Requirements:
                           │  - Account age >= 30 days
                           │  - >= 5 successfully completed recoveries
                           │  - Profile completeness score 100%
                           │  - Positive community confirmation ratio >= 90%
                           │  - Zero active moderation strikes
                           ▼
               ┌───────────────────────┐
               │    TRUSTED ACCOUNT    │ (Limit: 30 Found / day)
               └───────────────────────┘
```

#### Anti-Gaming Principles
- Account age alone **never** elevates tier.
- Flooding the system with reports **never** increases trust (in fact, rapid creation triggers moderation review).
- Active abuse reports, rapid report-and-delete cycles, or rejected recovery claims immediately freeze or downgrade the user's tier.

### 4.3 Centralized Report Creation Quota Service Architecture

To prevent concurrency races (e.g. submitting 10 simultaneous requests to bypass the 5-report limit), quota enforcement must be transactional and centralized in PostgreSQL:

```text
POST /api/v1/reports
         │
         ▼
[Begin PostgreSQL Transaction]
         │
         ▼
[Lock User Quota Row / Advisory Lock: user_id]
         │
         ├─► Calculate user's current day in Asia/Kolkata (UTC+05:30)
         ├─► Query: Count active Missing reports (if type == MISSING)
         │   └─► If active >= 10: ROLLBACK & Return 422 ("Active report cap reached")
         │
         ├─► Query: Daily reports created today in Asia/Kolkata
         │   └─► If Missing created today >= 5: ROLLBACK & Return 429 ("Daily Missing quota reached")
         │   └─► If Found created today >= TierLimit: ROLLBACK & Return 429 ("Daily Found quota reached")
         │
         ▼
[Insert Report Record + Insert Outbox Event]
         │
         ▼
[Increment / Record Daily Consumption in Quota Table]
         │
         ▼
[Commit PostgreSQL Transaction]
```

#### Atomic Guarantees
- **Atomic Reservation**: The quota check, report insert, and quota recording execute in a single atomic database transaction.
- **Rollback Safety**: If report validation fails, image upload fails, or database constraint fails, the entire transaction rolls back; no quota slot is consumed.
- **Client Transparency**: The API response headers and a dedicated `/api/v1/reports/quota` endpoint provide the Flutter client with:
  - `missing_daily_remaining`: Integer (0–5).
  - `missing_active_remaining`: Integer (0–10).
  - `found_daily_remaining`: Integer (0–30).
  - `quota_resets_at`: ISO 8601 UTC timestamp of the next midnight in Asia/Kolkata.

---

## 5. Rate Limiting Architecture & Abuse Prevention (Phase 10.3)

Request frequency rate limits protect system resources and operate independently of business report quotas:

| Tier | Endpoints | Keying Strategy | Limit | Window | Failure Policy | Action on Exceed |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Auth Register** | `POST /api/v1/auth/register` | Client IP (`get_client_ip`) | 5 requests | 1 minute | Fail-Closed (503) | 429 Too Many Requests, `Retry-After` |
| **Auth Login IP** | `POST /api/v1/auth/login` | Client IP (`get_client_ip`) | 10 requests | 1 minute | Fail-Closed (503) | 429 Too Many Requests, `Retry-After` |
| **Auth Login Account** | `POST /api/v1/auth/login` | SHA-256(email) hash | 5 attempts | 1 minute | Fail-Closed (503) | 429 Too Many Requests, `Retry-After` |
| **Discovery (Anon)** | `GET /api/v1/reports` | Client IP (`get_client_ip`) | 10 requests | 1 minute | Fail-Open (degraded) | 429 Too Many Requests, `Retry-After` |
| **Discovery (Auth)** | `GET /api/v1/reports` | User ID + Secondary IP | 30 requests | 1 minute | Fail-Open (degraded) | 429 Too Many Requests, `Retry-After` |

### 5.1 Multi-Layer Rate Limiting Implementation
- **Perimeter Layer (Nginx / Cloudflare)**: Coarse IP rate limiting (protects against raw layer-7 DDoS).
- **Application Layer (Redis Sliding Window)**: Distributed sliding-window log via atomic Redis Lua script (`ZREMRANGEBYSCORE`, `ZCARD`, `ZADD`, `EXPIRE`).
  - RFC 6585 headers: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, `Retry-After`.
- **Client IP & Trusted Proxy Boundary (`app/core/security_ip.py`)**:
  - Direct connection host (`request.client.host`) is strictly authoritative for untrusted peers. If the direct peer is not in `TRUSTED_PROXIES`, any incoming `X-Forwarded-For` header is completely ignored to prevent spoofing.
  - Forwarded headers (`X-Forwarded-For`) are parsed via right-to-left traversal exclusively when received from configured trusted reverse proxies (`settings.TRUSTED_PROXIES`), stepping backward past trusted intermediate proxy hops to find the true client IP.
  - **Production Deployment Configuration Requirement**:
    - In containerized or reverse-proxy deployments (such as behind AWS ALB, Cloudflare, or Nginx Ingress), production operators **must explicitly configure** `TRUSTED_PROXY_IPS` (or environment variable `TRUSTED_PROXIES`) with the exact IP addresses or CIDR blocks of the trusted ingress proxies.
    - Default configuration is deliberately restrictive: `["127.0.0.1", "::1"]` (local loopback only).
    - **Security Rule**: Dangerously broad ranges such as `0.0.0.0/0` or `::/0` must NEVER be configured in `TRUSTED_PROXIES`. Trusting arbitrary networks allows attackers to spoof `X-Forwarded-For` and bypass IP-based rate limits.

### 5.2 Authoritative PostgreSQL Report Quotas & User Trust Tiers
Business report quotas are authoritative and enforced directly in PostgreSQL transactions with row locking (`SELECT ... FOR UPDATE`):
- **Missing Reports**:
  - Daily limit: Maximum 5 reports created per day.
  - Active cap: Maximum 10 simultaneously active (`ReportStatus.ACTIVE`) missing reports.
- **Found Reports (Tiered by `UserTrustTier`)**:
  - `NEW`: 5 found reports per day.
  - `ESTABLISHED`: 15 found reports per day.
  - `TRUSTED`: 30 found reports per day.
- **Quota Reset Boundary**: Authoritative midnight reset in Indian Standard Time (`Asia/Kolkata`, UTC+05:30).
- **Non-Refundable Durability**: Stored in `user_daily_quotas` table; resolving, cancelling, or deleting a report does not restore consumed daily creation quota.
- **Quota Status Endpoint**: `GET /api/v1/reports/quota-status` exposes real-time remaining quotas and `resets_at` timestamp.

---

## 6. Location Privacy & Spatial Security

### 6.1 Dual-Coordinate Model: Raw Incident vs Public Obfuscated
To resolve the critical vulnerability identified in `THR-LOCATION-001`, Boomerang must implement a strict separation between authoritative incident coordinates and public discovery coordinates:

```text
DATABASE MODEL (reports table):
┌────────────────────────────────────────────────────────────────────────┐
│ - location: GEOGRAPHY(POINT, 4326)         <- Precise incident point   │
│ - location_fuzzed: GEOGRAPHY(POINT, 4326)  <- Coarsened public centroid│
│ - location_accuracy: FLOAT                 <- Uncertainty radius (m)   │
└────────────────────────────────────────────────────────────────────────┘

API VISIBILITY RULES:
┌───────────────────────────┬────────────────────────────────────────────┐
│ Context                   │ Coordinates Returned in API Response       │
├───────────────────────────┼────────────────────────────────────────────┤
│ Public Discovery (GET /)  │ location_fuzzed ONLY (Coarsened to ~1 km) │
│ Report Details (Public)   │ location_fuzzed ONLY                       │
│ Report Creator (Own /me)  │ location (Exact raw GPS coordinates)       │
│ Accepted Recovery Counter │ ZERO in recovery payload; fuzzed in report │
│ Match List & Detail       │ location_fuzzed (for opposite party)       │
│ Notifications & FCM       │ ZERO raw coordinates in payload            │
└───────────────────────────┴────────────────────────────────────────────┘
```

### 6.2 Spatial Anti-Triangulation & Radius Restrictions
1. **Discrete Radius Quantization**:
   - `GeoSearchParams.radius_km` must reject arbitrary floating-point values (e.g. `1.23456 km`).
   - Permitted values: Strict whitelist `[1.0, 2.0, 5.0, 10.0, 25.0, 50.0]` km.
2. **PostGIS Query Hardening**:
   - Internal candidate indexing uses `ST_DWithin` on the GiST-indexed `location`.
   - The returned distance `distance_km` is rounded to the nearest $0.5\text{ km}$ for public callers, preventing distance-based intersection attacks.
3. **Map Anchor Disassociation**:
   - The Flutter client map center (search anchor) is never stored or associated with the user's account profile.
4. **Counterparty Privacy Shield**:
   - Accepting a recovery claim NEVER discloses raw incident coordinates to the counterparty. Recovery payload schemas (`RecoveryRequestReportResponse`) completely omit coordinate fields. When inspecting the associated report directly, counterparties receive coarsened coordinates (`location_fuzzed`) identical to public discovery.
5. **Explicit Approximate Coordinate Serialization (`is_approximate_location`)**:
   - `ReportResponse` and `MatchReportSummary` schemas include an explicit boolean flag `is_approximate_location`.
   - The flag is dynamically computed during serialization: strictly `False` when the authenticated caller is the author of the report, and `True` for unauthenticated or non-owner viewers.
   - Enables client applications to render transparent privacy indicators to end users.

### 6.3 Mobile Client Location Privacy & Permission Governance (Phase 10.6)
1. **Zero Background Location Tracking**:
   - The Flutter mobile client strictly enforces while-using-app location permissions. Background location modes (`NSLocationAlwaysAndWhenInUseUsageDescription`, `ACCESS_BACKGROUND_LOCATION`) are strictly forbidden and omitted.
   - iOS platform configuration explicitly declares `NSLocationWhenInUseUsageDescription`.
2. **Pre-Permission Education & Rationale Modal (`LocationRationaleSheet`)**:
   - Before invoking the native OS location permission prompt from an `unknown` permission state, the application presents a transparent explanation modal detailing why location access is requested and how differential privacy protects incident coordinates.
3. **Graceful Permission Degradation & Manual Fallback**:
   - If a user declines permission (`denied`, `deniedForever`) or device location services are disabled, the application does not block functionality or nag the user repeatedly.
   - Users are smoothly routed to interactive manual map exploration and text-based place search.
4. **In-App Privacy Disclosures & Settings**:
   - The application `SettingsScreen` includes dedicated privacy disclosures detailing the ~1.1 km Differential Privacy Grid, Counterparty Privacy Shield, and direct access to review location safeguards.

---

## 7. Recovery Verification & Handshake Security (Phase 10.5)

### 7.1 Two-Party Mutual In-App Confirmation Protocol (Option B)
To eliminate unilateral completion of recovery claims (`THR-RECOVERY-001`), the transition from `ACCEPTED` to `COMPLETED` requires independent mutual in-app confirmation by both participants:

```text
  MISSING ITEM OWNER (Alice)                  FOUND ITEM FINDER (Bob)
             │                                           │
             │─── 1. Recovery Request (PENDING) ────────►│
             │                                           │
             │◄── 2. Accept Request (ACCEPTED) ──────────│
             │                                           │
             │─── 3. In-Person Handover Occurs ──────────│
             │                                           │
             │ 4. Alice confirms handover                │
             │    POST /recovery-requests/{id}/confirm-handover
             │    [requester_confirmed_at = now()]       │
             │    [Status remains ACCEPTED]              │
             │                                           │
             │                                 5. Bob confirms handover
             │                                    POST /recovery-requests/{id}/confirm-handover
             │                                    [recipient_confirmed_at = now()]
             │                                    [Both confirmed under row-lock]
             │                                           │
             │◄── 6. Request Status: COMPLETED ──────────┤
             │       Report Status: RESOLVED             │
             │       Transactional Outbox: Emitted       │
```

#### Protocol Guarantees
1. **No Unilateral Resolution**: Neither participant can unilaterally transition an accepted recovery request to `COMPLETED`. Direct client `PATCH` with `status: COMPLETED` is strictly forbidden and rejected with HTTP 422.
2. **Dedicated Confirmation Endpoint**: `POST /api/v1/recovery-requests/{id}/confirm-handover` allows each authenticated participant to record their physical handover confirmation independently.
3. **Atomic Completion Under Row Locks**: Both `RecoveryRequest` and the associated `Report` rows are locked via `SELECT ... FOR UPDATE`. When the second participant's confirmation is registered, the request transitions to `COMPLETED`, the underlying report transitions to `RESOLVED`, and domain events (`recovery_request.updated`, `report.resolved`) are committed atomically to the transactional outbox table.
4. **Idempotence & Safety**: Subsequent confirmation calls by an already-confirmed party are idempotent no-ops and cannot trigger completion alone.
5. **Report Lifecycle Coupling**: Handover confirmation is rejected with HTTP 422 if the underlying report is no longer in `ACTIVE` status (e.g. cancelled, expired, or already resolved).
6. **Cancellation Option**: While awaiting confirmations, either participant can cancel the request via `PATCH` with `status: CANCELLED`, returning the report to available matching.
7. **Rate Limiting & Input Sanitization**:
   - Recovery request creation, updates, and confirmations are throttled at 10 requests per minute per user ID (with secondary IP ceiling) via the distributed Redis sliding-window limiter.
   - Text fields (`message`, `verification_response`) are strictly validated against null bytes and control characters, with HTML tags stripped to prevent XSS.

---

## 8. File Upload & Storage Security Pipeline

### 8.1 Triple-Gate Image Sanitization Pipeline

```text
Incoming UploadFile
       │
       ▼
[Gate 1: Header & Size Gate]
 ├─ Size <= 5 MB
 └─ Declared Content-Type in ["image/jpeg", "image/png", "image/webp"]
       │
       ▼
[Gate 2: Magic-Byte Signature Inspection]
 ├─ Read first 32 bytes
 ├─ Match against exact magic signatures:
 │   - JPEG: FF D8 FF
 │   - PNG:  89 50 4E 47 0D 0A 1A 0A
 │   - WebP: 52 49 46 46 (RIFF) + 57 45 42 50 (WEBP)
 └─ Reject any mismatch with 422 Unprocessable Content
       │
       ▼
[Gate 3: Safe Parsing & Decompression with Pillow]
 ├─ Inspect header dimensions: width <= 4096, height <= 4096, total_pixels <= 25,000,000
 ├─ Decompress image buffer in isolated memory
 ├─ Strip ALL EXIF, GPS, camera serial, and author metadata
 ├─ Re-encode image into clean, standardized WebP or JPEG buffer
 └─ Enforce extension matching verified image format (.webp / .jpg)
       │
       ▼
[Persist to MinIO/S3 Storage]
 Key: reports/{report_id}/{uuid.uuid4()}.{ext}
 Content-Type: verified mime (image/jpeg, image/png, image/webp)
 ACL: Private
```

### 8.2 Image Processing & Location Privacy Guarantees
1. **Magic-Byte Signature Verification**: Rejects any file whose initial bytes do not match standard JPEG (`\xFF\xD8\xFF`), PNG (`\x89PNG\r\n\x1a\n`), or WebP (`RIFF...WEBP`). Spoofed MIME types and mismatched extensions are rejected with HTTP 422.
2. **Decompression Bomb Protection**: Restricts dimensions to a maximum of 4096 x 4096 pixels and total pixels to 25,000,000 via Pillow's `MAX_IMAGE_PIXELS` to prevent memory exhaustion and DOS attacks.
3. **Streamed Chunk Bounding**: Reads multipart uploads in 64KB chunks, immediately aborting with HTTP 413 if the total file size exceeds 5 MB.
4. **Zero EXIF / Location Privacy**: Re-encodes uploaded images into a clean, newly constructed pixel canvas before saving. All EXIF metadata, GPS coordinates (`GPSInfo`), device serial numbers, software tags, and embedded text chunks are completely stripped.
5. **Orientation Transposition**: Calls `ImageOps.exif_transpose` prior to stripping metadata to ensure photos taken on mobile devices retain correct visual orientation.

### 8.3 Storage Architecture, Retrieval Authorization & Security Headers
1. **Private S3 Isolation**: The storage bucket (`settings.S3_BUCKET_NAME`) is private. Direct public access to S3/MinIO is prohibited.
2. **Backend-Generated Object Keys**: Stored objects are assigned server-generated paths: `reports/{report_id}/{uuid.uuid4()}.{ext}`. Path traversal sequences (`../`) are rejected with HTTP 400.
3. **Retrieval Endpoint (`GET /api/v1/reports/{report_id}/images/{image_id}`)**:
   - **Active Reports**: Publicly accessible; serves the sanitized, metadata-free image.
   - **Terminal / Inactive Reports**: If a report is CANCELLED, RESOLVED, or EXPIRED, access is restricted exclusively to the report creator (HTTP 403 for unauthorized callers).
   - **Hardened Security Headers**:
     - `Content-Security-Policy: default-src 'none'; sandbox`: Neutralizes SVG/HTML-based stored XSS risks.
     - `X-Content-Type-Options: nosniff`: Prevents MIME-sniffing attacks.
     - `Cache-Control: no-store`: Prevents browsers, intermediary caches, and CDNs from persisting status-dependent image responses that become restricted once a report transitions to a terminal state (RESOLVED, CANCELLED, EXPIRED).
     - `Content-Disposition: inline`: Enables safe rendering in Flutter image viewers.

### 8.4 Storage Resilience & Compensating Cleanup
1. **Compensating Rollback**: Because PostgreSQL and S3 do not share an ACID transaction, image upload uses compensating transactions. If `db.commit()` fails after putting an object into S3, `delete_image_from_s3` is immediately invoked on the uploaded key, preventing orphaned storage objects.
2. **Per-Report Image Limit & Concurrency**: Each report is limited to a maximum of 5 images. Upload transactions acquire an exclusive row lock (`SELECT ... FOR UPDATE`) on the parent report, serializing concurrent uploads and preventing race conditions from bypassing the 5-image ceiling.
3. **Rate Limiting**: Image uploads are throttled at 10 requests per minute per user ID (with secondary IP ceiling) via the distributed Redis sliding-window limiter.

---

## 9. Suspicious Activity & Moderation Architecture

### 9.1 Multi-Tier Severity Classification Policy
Boomerang adheres strictly to the rule: **Flag suspicious activity for human review rather than automatically blocking legitimate users.**

```text
┌─────────────────┬──────────────────────────────────────────┬─────────────────────────────┐
│ Severity Level  │ Trigger Conditions                       │ Enforcement Action          │
├─────────────────┼──────────────────────────────────────────┼─────────────────────────────┤
│ **LOW**         │ - Rapid search radius adjustments        │ - Log security audit event  │
│ (Monitor)       │ - User updates title/desc 3+ times in 1h │ - No user impact            │
├─────────────────┼──────────────────────────────────────────┼─────────────────────────────┤
│ **MEDIUM**      │ - 3+ failed recovery verification tries │ - Create `moderation_flag`  │
│ (Flag Review)   │ - Report created and cancelled < 5 min   │ - Notify moderation queue   │
│                 │ - High text similarity across categories │ - Normal user access kept   │
├─────────────────┼──────────────────────────────────────────┼─────────────────────────────┤
│ **HIGH**        │ - Submitting 5 recovery claims across    │ - Rate-limit recovery claims│
│ (Restrict Feat) │   different reports within 15 minutes    │ - Delay push notifications  │
│                 │ - 3+ reports flagged for spam by users   │ - Flag for human moderator  │
├─────────────────┼──────────────────────────────────────────┼─────────────────────────────┤
│ **CRITICAL**    │ - Exploit payload detected in image/text │ - Immediately freeze        │
│ (Escalate)      │ - Excessive Sybil registrations from IP  │   creation privileges       │
│                 │ - Credential stuffing pattern detected   │ - Escalate to Superadmin    │
└─────────────────┴──────────────────────────────────────────┴─────────────────────────────┘
```

### 9.2 Human-in-the-Loop Moderation Rules
- **No Automatic Permanent Bans**: Heuristic algorithms never permanently delete or ban accounts autonomously.
- **Automated Restrictions Are Bounded**: Automated restrictions are temporary (e.g. 1-hour or 24-hour claim pause) pending moderator determination.
- **Transparent Appeals**: Any restricted user receives a clear in-app status notice and can submit an appeal through the Flutter client.

---

## 10. Administrative Security & Governance (Milestone 1)

### 10.1 Role-Based Access Control (RBAC) Specification
Administrative access is strictly governed by server-enforced roles without relying on client-supplied inputs:
- `UserRole.USER`: Standard authenticated user with access to create/manage own reports, recovery requests, and complaints.
- `UserRole.ADMIN`: Elevated operator access with authority to inspect the moderation queue, execute enforcement actions, and query audit logs.

```text
                  ┌────────────────────────────────────────┐
                  │            USER REQUEST                │
                  └──────────────────┬─────────────────────┘
                                     │
                        (Bearer JWT Access Token)
                                     │
                                     ▼
                  ┌────────────────────────────────────────┐
                  │         get_current_user               │
                  │   - Verifies JWT signature & claims    │
                  │   - Validates session not revoked      │
                  └──────────────────┬─────────────────────┘
                                     │
                        ┌────────────┴────────────┐
                        ▼                         ▼
      ┌────────────────────────────────┐ ┌────────────────────────────────┐
      │     require_active_user        │ │        require_admin           │
      │ - Rejects if is_suspended=True │ │ - Rejects unless role==ADMIN   │
      │ - Returns 403 Forbidden        │ │ - Returns 403 Forbidden        │
      └────────────────────────────────┘ └────────────────────────────────┘
```

1. **Self-Promotion Prevention**: User registration and profile update schemas do not expose the `role` field. Any client-provided role attribute in payload bodies is silently dropped or rejected; new accounts always default to `UserRole.USER`.
2. **Operational Provisioning CLI**: Administrator accounts are provisioned via `scripts/promote_admin.py --email <email>`. The CLI runs in the server environment, verifies user existence, updates the role in PostgreSQL, and generates a corresponding `SecurityAuditLog` entry. No hardcoded admin credentials exist.
3. **Session Revocation & Temporary Suspension Expiry**:
   - When an admin suspends a user (`SUSPEND_USER`), the action strictly requires a future expiry timestamp (`suspended_until`) or duration (`suspension_days >= 1`).
   - Active sessions are immediately revoked (`UPDATE user_sessions SET revoked_at = now() WHERE user_id = target_user.id AND revoked_at IS NULL`). Active tokens are immediately rejected by `get_current_user` with HTTP 401 Unauthorized.
   - While actively suspended (`is_currently_suspended is True`), subsequent authenticated requests are rejected with HTTP 403 Forbidden.
   - **Automatic On-the-Fly Expiry Clearance**: When `suspended_until <= now`, `require_active_user`, `get_current_user`, and login automatically clear `is_suspended`, `suspended_until`, and `suspension_reason` in PostgreSQL, instantly unblocking user operations without requiring administrator intervention or manual database maintenance.
   - **Early Unsuspension**: Admins can unsuspend accounts early using `UNSUSPEND_USER`, which clears `is_suspended` and `suspended_until` while recording both the pre-existing and cleared states in `SecurityAuditLog`.

### 10.2 User Moderation Complaints & Invariants
Users can report suspicious content or abusive counterparties via `POST /api/v1/moderation/report`:
- **Categories**: `SPAM`, `FRAUD`, `DUPLICATE`, `HARASSMENT`, `POLICY_VIOLATION`.
- **Subject Types**: `REPORT`, `USER`, `RECOVERY_REQUEST`.
- **Self-Reporting Prevention**: Users cannot report their own reports or accounts (returns HTTP 422 Unprocessable Content).
- **Duplicate Prevention**: Enforced via PostgreSQL composite unique constraint `uq_moderation_complaint_reporter_subject (reporter_user_id, subject_type, subject_id)`. Re-submission returns HTTP 409 Conflict.
- **Complaint Rate Limiting**: Distributed Redis sliding-window limiter throttles complaints at 10 requests/minute per user ID with a secondary client IP ceiling.
- **Reporter Privacy Shield**: Reporter identities and individual complaint descriptions are strictly hidden from counterparties and only accessible to authorized administrators.

### 10.3 Moderation Queue & Case Grouping
To prevent queue flooding, complaints targeting the same subject are aggregated into a single active `ModerationCase`:
- **Case Grouping**: Multiple user complaints on the same item attach to an existing `OPEN` or `UNDER_REVIEW` case, incrementing `reporter_count` and adjusting priority.
- **Case Lifecycle**: `OPEN` -> `UNDER_REVIEW` -> `ACTION_TAKEN` | `DISMISSED`.
- **Admin Moderation Actions**:
  - `HIDE_REPORT`: Sets `Report.is_hidden = True`. Listing is excluded from public search and discovery; direct fetch returns HTTP 404 to public/non-owner users, while remaining accessible (with `is_hidden=True`) to the report creator and administrators.
  - `RESTORE_REPORT`: Sets `Report.is_hidden = False`, returning the listing to public discovery.
  - `SUSPEND_USER`: Sets `User.is_suspended = True` and sets a mandatory future `suspended_until` expiry timestamp, revoking all active sessions and blocking report creation and complaint submission.
  - `UNSUSPEND_USER`: Sets `User.is_suspended = False` and `User.suspended_until = None`, restoring account access early.
  - `DISMISS`: Resolves the moderation case without mutating the target entity.
  - `ADD_NOTE`: Appends internal administrative notes without modifying target status.
- **Concurrency & Concurrency Locking**: All action executions acquire row-level database locks (`SELECT ... FOR UPDATE`) on the target `ModerationCase` and target entities (`Report` or `User`), preventing race conditions.

### 10.4 Append-Only Administrative Audit Logging
Every moderation mutation transactionally commits an append-only `SecurityAuditLog` record:
- **Columns**: `id`, `admin_id`, `action`, `target_type`, `target_id`, `case_id`, `reason`, `before_state`, `after_state`, `ip_address`, `user_agent`, `created_at`.
- **Transactional Consistency**: The audit log record is created and committed in the exact same database transaction as the target entity mutation.
- **Database-Level Trigger Immutability**: Beyond the absence of application API mutation endpoints, PostgreSQL strictly enforces audit record immutability via trigger `trg_security_audit_logs_immutable` executing `prevent_security_audit_log_modification()` on `BEFORE UPDATE OR DELETE`. Any direct database modification or deletion attempt raises a PostgreSQL exception (`RAISE EXCEPTION`), ensuring tamper-proof audit trails.
- **Privacy & Secret Redaction**: Snapshots stored in `before_state` and `after_state` record only relevant status and flag attributes; password hashes, raw coordinates, and cryptographic tokens are strictly excluded.
- **Admin Audit Query API**: Administrators can inspect audit logs via `GET /api/v1/admin/moderation/audit-logs` (and alias `/api/v1/admin/audit-logs`) with filtering by action, target type, admin ID, and pagination. Non-administrators are rejected with HTTP 403 Forbidden.

---

## 11. Account Lifecycle, Deletion & Data Retention (Milestone 2)

### 11.1 Threat Boundary & Requirements
1. **Self-Service Authentication & Password Verification**: Account deletion is strictly authenticated (`DELETE /api/v1/users/me` and alias `POST /api/v1/users/me/delete`) and requires explicit password re-authentication (`verify_password`) and confirmation phrase validation (`'DELETE'` or `'DELETE ACCOUNT'`).
2. **Actor Authorization**: Users may only delete their own account. Any mismatch between token subject and requested ID is rejected with HTTP 403 Forbidden.
3. **Concurrency Locking & Idempotency**: Deletion acquires a row-level lock (`SELECT ... FOR UPDATE`) on the `User` row. If already deleted (`is_deleted=True`), the endpoint safely returns HTTP 200 without side effects.

### 11.2 Complete PII Scrubbing & Anonymization
To comply with GDPR/CCPA privacy standards while preserving PostgreSQL referential integrity across tables with `RESTRICT` foreign keys (`Report`, `RecoveryRequest`, `SecurityAuditLog`), Boomerang executes irreversible PII anonymization:
- **Display Name**: Scrubbed and replaced with `"Deleted User"`.
- **Email Address**: Scrubbed and replaced with an unroutable unique dummy address `deleted_{user.id.hex}@deleted.invalid`. This immediately releases the original email address for future clean re-registration and eliminates PII from logs and database dumps.
- **Password Hash**: Scrambled with a fresh unusable random string, permanently breaking any credential authentication.
- **Deletion Flags**: Sets `is_deleted = True` and records `deleted_at = datetime.now(UTC)`.

### 11.3 Session Revocation & Stale Token Invalidation
- **Session Revocation**: All active sessions are revoked immediately in PostgreSQL (`UPDATE user_sessions SET revoked_at = now() WHERE user_id = :id AND revoked_at IS NULL`).
- **Immediate Token Rejection**: `get_current_user`, `get_optional_current_user`, and `require_active_user` verify `user.is_deleted`. Any request with a previously issued JWT token is immediately rejected with HTTP 401 Unauthorized (`User account has been deleted`).
- **Login & Refresh Blocking**: `/api/v1/auth/login` and `/api/v1/auth/refresh` verify `user.is_deleted` and reject attempts with HTTP 401 Unauthorized.

### 11.4 Peripheral Data Purging & Cascading Invalidation
Within the same atomic database transaction:
- **Active Reports**: User's `ACTIVE` reports transition to `ReportStatus.CANCELLED`, `is_hidden = True`, and `hidden_reason = "Creator account deleted"`.
- **Active Recovery Claims**: Any pending or accepted recovery claims involving the user are cancelled (`status = CANCELLED` for requester; `status = REJECTED` for creator).
- **Peripheral Records Purged**:
  - `UserDevice`: Active FCM and APNS push tokens are deleted.
  - `NotificationPreference`: Custom notification configuration is deleted.
  - `Notification`: In-app notification messages are permanently removed.
  - `UserDailyQuota`: Daily rate-limiting quota counters are removed.

### 11.5 Transactional Outbox & Object Storage Cleanup
- **Atomic Outbox Event**: An event of type `user.deleted` (`AggregateType.USER`) is committed transactionally to `outbox_events` with the user ID, deletion timestamp, and all S3 image object keys associated with the user's cancelled reports.
- **Idempotent Asynchronous Cleanup**: Downstream consumer `handle_user_deleted_cleanup` invokes `delete_image_from_s3` for each image key. MinIO/S3 object deletions are idempotent (return 204 even if already deleted). Transient storage network failures raise an exception to enable standard consumer retry backoff.
- **Consumer Safeguards**: Consumers (matching engine, notification consumer, push dispatcher) verify `user.is_deleted` before processing events, preventing recreating database records or sending push notifications to deleted accounts.

### 11.6 Referential Integrity & Audit Immutability Preservation
- **Restricted Foreign Keys**: Hard-deleting rows from `users` would violate `ondelete="RESTRICT"` foreign keys and corrupt immutable `SecurityAuditLog` records (protected by PostgreSQL trigger `trg_security_audit_logs_immutable`). Soft-deletion with irreversible PII scrubbing keeps referential integrity completely intact.
- **Audit Trail**: Every account deletion writes an immutable `SecurityAuditLog` record (`action = "ACCOUNT_DELETED"`, `target_type = "USER"`, `admin_id = user_id`) capturing the metadata, client IP, and user agent.


