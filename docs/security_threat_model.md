# Boomerang Security Threat Model
**Phase 10.1 — Comprehensive Threat Modelling & Security Blueprint**

---

## 1. Executive Summary & Scope

Boomerang is a community-based physical asset reporting, discovery, matching, and recovery platform built on FastAPI, PostgreSQL with PostGIS, Apache Kafka (KRaft), MinIO/S3 object storage, and a cross-platform Flutter client (Android, iOS, Web).

### 1.1 In-Scope Product Capabilities
- Missing physical-item reports (`type=MISSING`)
- Found physical-item reports (`type=FOUND`)
- PostGIS-powered geographic and radius-based discovery
- Deterministic heuristic matching engine between Missing and Found items
- Two-party recovery requests and verification workflows
- Optional item owner rewards on Missing reports
- Transactional outbox pattern and Kafka asynchronous domain event bus
- Push (FCM / Web Push) and in-app notification infrastructure
- Flutter mobile and web client interfaces

### 1.2 Out-of-Scope Items (Strict Product Boundaries)
- **Missing-person and found-person functionality is NOT implemented and is strictly out of scope for Phase 10.** No person report types, workflows, or schemas are considered.
- Automated payment processing or escrow of rewards (rewards are purely informational and non-custodial).
- Mandatory identity verification / KYC systems.

---

## 2. System Assets & Data Classification

Assets within Boomerang are categorized under four sensitivity classifications:

| Asset Name | Sensitivity Level | Description | Impact of Compromise |
| :--- | :--- | :--- | :--- |
| **User Authentication Credentials** | `RESTRICTED` | Argon2id password hashes, refresh token SHA-256 hashes, JWT secret keys. | Account takeover, credential stuffing across accounts. |
| **User Contact Information** | `CONFIDENTIAL` | User real names, email addresses, notification preferences. | Phishing, identity correlation, privacy violations. |
| **Precise Incident Coordinates** | `CONFIDENTIAL` | High-precision GPS latitude/longitude where an item was lost or found. | Stalking, residential burglary targeting, route tracking. |
| **Recovery Verification Data** | `CONFIDENTIAL` | Challenge questions, private proof details, verification responses, recovery messages. | Fraudulent claim interception, item theft. |
| **Device Push Tokens** | `CONFIDENTIAL` | FCM registration tokens, Web Push endpoints, client device IDs. | Push notification spoofing, denial of service, push tracking. |
| **Uploaded Photographs & Assets** | `INTERNAL` | Images stored in MinIO/S3 buckets representing items. | Embedded EXIF GPS leakage, hosting of malicious/offensive content. |
| **Kafka Event Stream** | `INTERNAL` | Kafka topics carrying domain events, outbox table records. | Tampering with matching or notification pipelines, event interception. |
| **Public Item Metadata** | `PUBLIC` | Item title, category, generalized location, description, status, reward amount. | Search scraping, competitor indexing, spamming. |

---

## 3. Trust Boundaries & Data Flow Architecture

The Boomerang application operates across six explicit trust boundaries:

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│ TRUST BOUNDARY 1: Untrusted Internet (Public / Client Perimeter)            │
│  - Flutter Mobile (Android/iOS) & Flutter Web (Desktop Browser)             │
│  - External Crawlers, Scrapers, Malicious Clients                           │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │ HTTPS / WSS / REST
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ TRUST BOUNDARY 2: Application Boundary (FastAPI Runtime & Dependencies)      │
│  - Routers: /auth, /reports, /matches, /recovery-requests, /notifications   │
│  - Auth Middleware & Dependency Inversion (get_current_user)                │
│  - Outbox Transactional Event Emitter                                       │
└──────────────┬───────────────────────┼──────────────────────────────┬───────┘
               │ SQLAlchemy Async      │ S3 Async API                 │ aiokafka
               ▼                       ▼                              ▼
┌──────────────────────────┐ ┌────────────────────┐ ┌─────────────────────────┐
│ TRUST BOUNDARY 3:        │ │ TRUST BOUNDARY 4:  │ │ TRUST BOUNDARY 5:       │
│ Authoritative Relational │ │ Object Storage     │ │ Event Streaming         │
│ Database (PostgreSQL 16  │ │ (MinIO / AWS S3)   │ │ (Apache Kafka 3.8 KRaft)│
│ + PostGIS 3.4)           │ │ - S3 Bucket:       │ │ - Topic:                │
│ - users, user_sessions   │ │   boomerang-photos │ │   boomerang.domain.     │
│ - reports, report_images │ │ - Stored Keys:     │ │   events                │
│ - matches, recovery_reqs │ │   reports/{id}/    │ │ - Outbox Dispatcher     │
│ - notifications, devices │ │   {uuid}.ext       │ │ - Matching Worker       │
│ - outbox_events          │ └────────────────────┘ │ - Notification Consumer │
│ - consumer_events        │                        └────────────┬────────────┘
└──────────────────────────┘                                     │
                                                                 │ Push Dispatcher
                                                                 ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ TRUST BOUNDARY 6: External Third-Party Cloud Services                       │
│  - Google Firebase Cloud Messaging (FCM v1 HTTP API)                        │
│  - APNs (Apple Push Notification service via FCM)                           │
│  - Web Push Service Workers                                                 │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 4. Threat Actors & Attacker Profiles

1. **Anonymous Remote Scraper**: Exploits public endpoints (`GET /api/v1/reports`) to harvest catalog data, item locations, and photographs for competing services or criminal targeting.
2. **Credential Stuffer / Brute-Forcer**: Uses automated dictionary attacks against `/api/v1/auth/login` to hijack existing accounts.
3. **Malicious Authenticated User (Spammer/Sybil)**: Creates dozens of sockpuppet accounts to flood the system with fake reports, manipulate the matching worker, or bypass daily quotas.
4. **Opportunistic Item Fraudster (Extortionist)**: Targets reports with high cash rewards, files fraudulent recovery claims, guesses verification details, and demands ransom.
5. **Location Stalker**: Exploits high-precision PostGIS coordinates and iterative radius queries to pinpoint exact user residences or workplaces based on where items are lost or found.
6. **Malicious Content Uploader**: Exploits permissive file-upload endpoints to upload malware, scripts, or images with embedded location EXIF data.
7. **Privileged Insider / Compromised Database Operator**: Attempts to access or tamper with user sessions, verification responses, or audit logs directly.

---

## 5. Attack Surfaces

| Attack Surface | Entry Points | Primary Risks |
| :--- | :--- | :--- |
| **Authentication & Session** | `/api/v1/auth/register`<br>`/api/v1/auth/login`<br>`/api/v1/auth/refresh`<br>`/api/v1/auth/logout` | Credential stuffing, account takeover, refresh token hijacking, lack of access token revocation. |
| **Report Lifecycle & Quotas** | `POST /api/v1/reports`<br>`PATCH /api/v1/reports/{id}`<br>`GET /api/v1/reports/me` | Quota exhaustion, report flooding, unauthorized state transitions, reward tampering. |
| **Geospatial Discovery & PostGIS** | `GET /api/v1/reports`<br>`GeoSearchParams` (`latitude`, `longitude`, `radius_km`) | Precise coordinate exposure, spatial triangulation, geographic scraping, PostGIS denial of service. |
| **Matching Engine** | `GET /api/v1/reports/{id}/matches`<br>`GET /api/v1/matches/{id}` | BOLA/IDOR access, extraction of opposite report private coordinates, explainability data leakage. |
| **Recovery Claims** | `POST /api/v1/recovery-requests`<br>`PATCH /api/v1/recovery-requests/{id}` | Fraudulent recovery claims, verification answer guessing, unilateral completion hijacking. |
| **Media & File Storage** | `POST /api/v1/reports/{id}/images`<br>`DELETE /api/v1/reports/{id}/images/{id}` | MIME-type spoofing, unvalidated extensions, EXIF GPS coordinate leakage, storage exhaustion. |
| **Device & Notification Management** | `POST /api/v1/devices/register`<br>`DELETE /api/v1/devices/{device_id}`<br>`GET /api/v1/notifications` | Device registration flooding, token hijacking, push notification surveillance on shared devices. |
| **Kafka & Event Consumers** | Outbox table, Kafka topic `boomerang.domain.events`, Consumer workers | Plaintext broker communication, poison pill payloads, duplicate side effects, log credential leakage. |

---

## 6. Comprehensive STRIDE Threat Register

### 6.1 Spoofing (S)

#### [THR-AUTH-001] Credential Stuffing & Password Brute-Forcing
- **Affected Component**: `app/api/auth.py` (`POST /api/v1/auth/login`)
- **STRIDE Category**: Spoofing
- **Attacker Profile**: Remote unauthenticated attacker using automated botnets.
- **Attack Scenario**: Attacker executes high-speed password spraying or dictionary attacks against user email addresses.
- **Preconditions**: Attacker knows or guesses victim email addresses.
- **Potential Impact**: Complete account takeover, access to private reports, recovery messages, and user notifications.
- **Existing Controls**: Modern Argon2id hashing (`ph = PasswordHasher()`).
- **Control Gaps**: No rate limiting (neither IP-based nor email-based), no progressive delays, no CAPTCHA, no account lockout after repeated failures.
- **Recommended Mitigation**: Implement sliding-window IP and account rate limiting (5 attempts per 15 minutes), account lockout/cooling-off period, and security audit event logging.
- **Severity**: HIGH | **Likelihood**: HIGH | **Risk Priority**: **HIGH**
- **Proposed Phase**: Phase 10.2 / 10.3
- **Verification Method**: Automated burst test verifying 429 Too Many Requests response after threshold violations.

#### [THR-AUTH-002] Sybil Account Mass Registration
- **Affected Component**: `app/api/auth.py` (`POST /api/v1/auth/register`)
- **STRIDE Category**: Spoofing
- **Attacker Profile**: Automated script / spam operator.
- **Attack Scenario**: Attacker creates thousands of throwaway accounts to bypass per-user daily report quotas and distribute spam.
- **Preconditions**: Internet access to the registration endpoint.
- **Potential Impact**: Database bloat, spam reports overwhelming matching algorithms, bypass of user-level rate limits.
- **Existing Controls**: Email lowercase normalization, unique database constraint on `users.email`.
- **Control Gaps**: No registration rate limiting, no email verification, no proof-of-work or CAPTCHA challenge.
- **Recommended Mitigation**: Implement IP-based registration throttling (max 3 accounts/hour per IP), email domain validation, and disposable email blocklists.
- **Severity**: MEDIUM | **Likelihood**: HIGH | **Risk Priority**: **MEDIUM**
- **Proposed Phase**: Phase 10.2 / 10.3
- **Verification Method**: Script attempting 10 sequential registrations from a single IP asserting rate limiting on the 4th attempt.

#### [THR-AUTH-003] Stale Access Token Reuse Post-Logout
- **Affected Component**: `app/api/auth.py` (`POST /api/v1/auth/logout`), `app/api/deps.py` (`get_current_user`)
- **STRIDE Category**: Spoofing / Elevation of Privilege
- **Attacker Profile**: Network eavesdropper or user of shared/borrowed device.
- **Attack Scenario**: User logs out on a shared computer. The application revokes the refresh token in `user_sessions`, but the JWT access token remains valid in browser storage/cache until expiration (up to 15 minutes).
- **Preconditions**: Attacker gains access to client session storage or intercepted access token prior to natural expiration.
- **Potential Impact**: Unauthorized actions performed as victim for remaining token lifetime.
- **Existing Controls**: Refresh token is marked revoked (`session.revoked_at = datetime.now(UTC)`). Access token lifespan is bounded (15 minutes).
- **Control Gaps**: Access tokens are completely stateless; `get_current_user` does not check any token denylist or user session invalidation timestamp.
- **Recommended Mitigation**: Maintain a Redis-backed or in-memory access token denylist (or track `users.token_invalid_before` timestamp) checked during `get_current_user`.
- **Severity**: MEDIUM | **Likelihood**: MEDIUM | **Risk Priority**: **MEDIUM**
- **Proposed Phase**: Phase 10.2
- **Verification Method**: Attempt authenticated API request using access token immediately after calling `/logout`, asserting 401 Unauthorized.

---

### 6.2 Tampering (T)

#### [THR-REPORT-001] Quota Bypass & Database Flooding via Report Creation
- **Affected Component**: `app/api/reports.py` (`POST /api/v1/reports`), `app/services/report.py`
- **STRIDE Category**: Tampering / Denial of Service
- **Attacker Profile**: Malicious user, rogue script, automated scraper.
- **Attack Scenario**: Attacker loops `POST /api/v1/reports`, submitting thousands of synthetic missing and found item reports.
- **Preconditions**: Valid authenticated user account.
- **Potential Impact**: Flooding of PostgreSQL storage, CPU saturation of the PostGIS matching engine, overwhelming genuine users with bogus match alerts.
- **Existing Controls**: Title length checks (3–100 chars), valid enum checks.
- **Control Gaps**: **Zero daily creation limits or active report caps are enforced.** Users can create unlimited reports. Deletion/recreation is unmetered.
- **Recommended Mitigation**: Implement the Centralized Report Creation Quota Service:
  - Missing: Max 5 per user per calendar day (midnight Asia/Kolkata reset), max 10 simultaneously active.
  - Found: Tiered limits (5 New / 15 Established / 30 Trusted per day).
  - Atomic reservation in PostgreSQL transaction; no refund on cancellation/deletion.
- **Severity**: CRITICAL | **Likelihood**: HIGH | **Risk Priority**: **CRITICAL**
- **Proposed Phase**: Phase 10.3
- **Verification Method**: Concurrently submit 6 Missing reports for one user; assert the 6th returns 429 Quota Exceeded and does not write to the database.

#### [THR-UPLOAD-001] File Upload Type Spoofing & Malicious Payload Delivery
- **Affected Component**: `app/services/storage.py` (`upload_image_to_s3`), `app/api/reports.py`
- **STRIDE Category**: Tampering / Elevation of Privilege
- **Attacker Profile**: Malicious authenticated user.
- **Attack Scenario**: Attacker crafts an executable script (`.php`, `.html`, `.svg`, `.exe`) or polyglot file, names it `exploit.jpg`, and sets the client header `Content-Type: image/jpeg`.
- **Preconditions**: Authenticated user owning an active report.
- **Potential Impact**: Remote Code Execution (if served from an executable context), Stored Cross-Site Scripting (XSS via SVG), or malware distribution via platform CDN.
- **Existing Controls**: Header check: `file.content_type in ["image/jpeg", "image/png", "image/webp"]`; file size checked $\le 5\text{ MB}$.
- **Control Gaps**: Content-Type header is completely client-controlled. **Zero magic-byte / file-signature verification is performed.** Filename extension is unsanitized (`file.filename.split(".")[-1]`).
- **Recommended Mitigation**: Inspect file magic bytes (`python-magic` or direct header byte inspection: JPEG `FF D8 FF`, PNG `89 50 4E 47`, WebP `RIFF...WEBP`). Re-encode images using Pillow to strip malicious embedded payloads. Force extension based strictly on verified MIME type, not client filename.
- **Severity**: HIGH | **Likelihood**: HIGH | **Risk Priority**: **HIGH**
- **Proposed Phase**: Phase 10.4
- **Verification Method**: Upload a text file with `Content-Type: image/jpeg`; assert rejection with 422 Unprocessable Content.

#### [THR-RECOVERY-001] Unilateral Recovery Completion & Report Premature Resolution
- **Affected Component**: `app/services/recovery.py` (`update_recovery_request_status`, `confirm_recovery_handover`), `app/api/recovery.py`
- **STRIDE Category**: Tampering
- **Attacker Profile**: Dishonest requester or dishonest report creator.
- **Attack Scenario**: Once a recovery request is in `ACCEPTED` state, either party (`current_user.id in (requester_id, recipient_id)`) can unilaterally send `PATCH /api/v1/recovery-requests/{id}` with `status=COMPLETED`. This automatically transitions the underlying report to `RESOLVED`.
- **Preconditions**: Recovery request is in `ACCEPTED` status.
- **Potential Impact**: A dishonest finder can mark an item as recovered without actually handing it over, depriving the owner of community search visibility; or an owner can mark it resolved to evade verification.
- **Existing Controls**: Direct client `PATCH` with `status: COMPLETED` is forbidden and rejected with HTTP 422. Handover requires two-party mutual in-app confirmation under row-level database locks (`SELECT ... FOR UPDATE`).
- **Mitigation (Phase 10.5 — Option B)**: Two-Party Mutual In-App Confirmation:
  - Both participants must independently confirm physical handover via `POST /api/v1/recovery-requests/{id}/confirm-handover`.
  - The request remains in `ACCEPTED` state while awaiting the counterparty's confirmation.
  - When both `requester_confirmed_at` and `recipient_confirmed_at` are persisted under row locks, the request transitions to `COMPLETED` and the underlying report atomically transitions to `RESOLVED`, with transactional outbox events emitted.
- **Severity**: MEDIUM | **Likelihood**: LOW (Mitigated) | **Risk Priority**: **LOW**
- **Status**: **RESOLVED (Phase 10.5)**
- **Verification Method**: Concurrently submit confirmations; assert request transitions to COMPLETED only after both distinct participants independently confirm handover. Single-party confirmation leaves request in ACCEPTED. Client PATCH status=COMPLETED returns 422.

---

### 6.3 Repudiation (R)

#### [THR-AUDIT-001] Missing Administrative & Security Audit Trail
- **Affected Component**: Entire backend (`app/api/`)
- **STRIDE Category**: Repudiation
- **Attacker Profile**: Malicious user, abusive reporter, or rogue administrative operator.
- **Attack Scenario**: Attacker performs abusive actions (fraudulent recovery claims, rapid report deletion, status tampering), then deletes their account or denies having performed the action.
- **Preconditions**: Valid authenticated account.
- **Potential Impact**: Incapability to conduct forensic analysis, dispute resolution, or prove fraud in law-enforcement requests.
- **Existing Controls**: Transactional outbox emits domain events for report and recovery lifecycle changes.
- **Control Gaps**: Outbox is primarily an integration event bus, not an immutable tamper-evident security audit log. Failed login attempts, permission rejections (403), location search queries, and administrative actions are not logged to a durable audit table.
- **Recommended Mitigation**: Implement a dedicated `security_audit_logs` table recording timestamp, user_id, IP address, user_agent, action, resource_id, outcome, and metadata.
- **Severity**: MEDIUM | **Likelihood**: HIGH | **Risk Priority**: **MEDIUM**
- **Proposed Phase**: Phase 10.8
- **Verification Method**: Perform security-relevant actions (failed login, permission denial) and query audit log table to verify immutable log generation.

---

### 6.4 Information Disclosure (I)

#### [THR-LOCATION-001] Public Harvesting of Precise Incident GPS Coordinates
- **Affected Component**: `app/services/report.py` (`list_reports`, `get_report_by_id`), `app/api/reports.py`
- **STRIDE Category**: Information Disclosure
- **Attacker Profile**: Stalker, thief, automated harvester.
- **Attack Scenario**: Attacker calls `GET /api/v1/reports` or `GET /api/v1/reports/{id}` and directly reads exact 7-decimal-place GPS coordinates (`latitude`, `longitude`) returned in the JSON payload.
- **Preconditions**: None (public unauthenticated endpoint).
- **Potential Impact**: Pinpoints exact location where an expensive physical item was lost (e.g. victim's driveway, residential porch, office cubicle), enabling burglary or real-world harassment.
- **Existing Controls**: Dynamic coordinate coarsening (PostGIS `ST_SnapToGrid` to ~1.1 km centroid), discrete distance quantization (0.5 km multiples), search origin grid snapping, and bucketed sorting. `is_approximate_location` flag is explicitly serialized in API responses. Counterparties in recovery requests receive ZERO coordinates in recovery payloads and coarsened coordinates in direct report views.
- **Mitigation (Phase 10.1 & Phase 10.6)**:
  - Enforced strict Location Privacy Policy: public discovery endpoints return coarsened coordinates (`location_fuzzed`) snapped to ~1.1 km grid cells.
  - Raw coordinates are strictly accessible ONLY to the authentic report creator (`created_by_user_id == current_user.id`).
  - Strict Zero Counterparty Leakage: Counterparties in accepted recovery workflows never receive raw incident coordinates; `RecoveryRequestReportResponse` omits coordinates entirely, and direct report views evaluate viewer ownership dynamically.
- **Severity**: LOW (Mitigated) | **Likelihood**: LOW (Mitigated) | **Risk Priority**: **LOW**
- **Status**: **RESOLVED (Phase 10.1 & Phase 10.6)**
- **Verification Method**: Call `GET /api/v1/reports` as public/counterparty; assert returned coordinates are fuzzed (~1.1 km) and `is_approximate_location: true`. Call as creator; assert raw coordinates and `is_approximate_location: false`.

#### [THR-LOCATION-002] Coordinate Triangulation via Differential Radius Queries
- **Affected Component**: `app/api/reports.py` (`GET /api/v1/reports?latitude=...&longitude=...&radius_km=...`)
- **STRIDE Category**: Information Disclosure
- **Attacker Profile**: Technical attacker scripting automated queries.
- **Attack Scenario**: Attacker executes automated binary searches using microscopic increments of `latitude`, `longitude`, and `radius_km` with `ST_DWithin`. By observing when a report appears and disappears from query results, the attacker mathematically calculates the exact incident point down to the meter.
- **Preconditions**: Public access to radius search API.
- **Potential Impact**: Bypasses location coarsening and reveals exact home/work locations.
- **Existing Controls**: Discrete radius whitelist enforcement `[1.0, 2.0, 5.0, 10.0, 25.0, 50.0]`, max radius cap (50 km), search origin grid snapping to ~1.1 km, distance quantization to nearest 0.5 km, bucketed sorting, and distributed Redis rate limiting (10 req/min unauthenticated, 30 req/min authenticated).
- **Mitigation (Phase 10.1.2 & Phase 10.1.3)**:
  - Spatial anti-triangulation query hardening with input validation and discrete radius quantization.
  - Search origin snapping and bucketed distance ordering to eliminate micro-offset exploitation.
- **Severity**: LOW (Mitigated) | **Likelihood**: LOW (Mitigated) | **Risk Priority**: **LOW**
- **Status**: **RESOLVED (Phase 10.1.2 & Phase 10.1.3)**
- **Verification Method**: Execute automated differential radius probes; verify discrete radius rejection, distance quantization, origin snapping, and rate limiting.

#### [THR-LOCATION-003] Passive Background Tracking & Lack of Permission Transparency
- **Affected Component**: Flutter Client (`LocationRationaleSheet`, `MapScreen`, `CreateReportScreen`, `SettingsScreen`, `LocationService`, `Info.plist`)
- **STRIDE Category**: Information Disclosure
- **Attacker Profile**: Over-privileged app behavior, invasive device telemetry, or malicious device eavesdropper.
- **Attack Scenario**: Application requests persistent background location access or pops opaque system permission prompts without user explanation, harvesting continuous user movements or blocking users who decline location sharing.
- **Preconditions**: User installs and opens mobile application.
- **Potential Impact**: Unnecessary collection and leakage of real-time user trajectory and sensitive personal locations.
- **Existing Controls**: Zero background location tracking. Strict while-using-app location permission (`NSLocationWhenInUseUsageDescription`). Transparent pre-permission rationale sheet (`LocationRationaleSheet`) explaining necessity prior to OS system prompt. Graceful degradation on permission denial (`denied`, `deniedForever`, `serviceDisabled`) allowing full manual place search and interactive map pin placement.
- **Mitigation (Phase 10.6)**:
  - Implemented pre-permission education UI (`LocationRationaleSheet`) before calling OS location APIs.
  - Omitted all background location modes in iOS `Info.plist` and Android manifest.
  - Built comprehensive manual fallback flows across all location pickers and maps.
  - Added Location Privacy disclosures and controls to Settings screen.
- **Severity**: LOW (Mitigated) | **Likelihood**: LOW (Mitigated) | **Risk Priority**: **LOW**
- **Status**: **RESOLVED (Phase 10.6)**
- **Verification Method**: Flutter widget tests verifying pre-permission rationale display, rejection handling, manual fallback routing, and absence of background tracking keys in `Info.plist`.

#### [THR-UPLOAD-002] EXIF GPS Coordinate Leakage in Uploaded Photos
- **Affected Component**: `app/services/storage.py` (`upload_image_to_s3`)
- **STRIDE Category**: Information Disclosure
- **Attacker Profile**: Anyone viewing public report photographs.
- **Attack Scenario**: User takes a photo of their lost item at their private home using an iPhone or Android phone. The photo's EXIF metadata contains exact GPS coordinates. The user uploads it to Boomerang, and the backend stores the raw bytes in S3. A thief downloads the photo and extracts the EXIF tag `GPSLatitude`/`GPSLongitude`.
- **Preconditions**: User uploads a smartphone photo with location services enabled.
- **Potential Impact**: Complete exposure of user's residence, routine, or private address.
- **Existing Controls**: None. Files are uploaded directly to S3 as raw byte streams.
- **Control Gaps**: No EXIF stripping or image normalization pipeline.
- **Recommended Mitigation**: Process all uploaded images through an image sanitization pipeline (Pillow) to strip all EXIF, GPS, and device metadata before persisting to S3.
- **Severity**: HIGH | **Likelihood**: HIGH | **Risk Priority**: **HIGH**
- **Proposed Phase**: Phase 10.4
- **Verification Method**: Upload a JPEG containing EXIF GPS tags; download from S3 and assert EXIF tags are completely absent.

---

### 6.5 Denial of Service (D)

#### [THR-DOS-001] Device Registration Flooding & Push Fan-Out Amplification
- **Affected Component**: `app/api/devices.py` (`POST /api/v1/devices/register`), `app/services/push_dispatcher.py`
- **STRIDE Category**: Denial of Service
- **Attacker Profile**: Authenticated malicious user.
- **Attack Scenario**: Attacker scripts calls to `/api/v1/devices/register`, generating 50,000 unique `device_id` strings under a single user account. When any event triggers a notification for this user, `create_delivery_tasks` creates 50,000 delivery task records in `notification_deliveries`, clogging the push dispatcher queue and exhausting worker capacity.
- **Preconditions**: Valid authenticated account.
- **Potential Impact**: Starvation of the push dispatcher, delayed notification delivery for all platform users, database connection pool exhaustion.
- **Existing Controls**: Stale tokens on other accounts are deactivated.
- **Control Gaps**: No limit on the maximum number of active devices per user account.
- **Recommended Mitigation**: Enforce an active device limit of max 10 active devices per user. When an 11th device registers, automatically deactivate the least-recently active device.
- **Severity**: HIGH | **Likelihood**: MEDIUM | **Risk Priority**: **HIGH**
- **Proposed Phase**: Phase 10.3
- **Verification Method**: Register 12 distinct devices for one user; assert exactly 10 are active and the oldest 2 are marked inactive.

#### [THR-DOS-002] Decompression Bomb / Image Dimension Denial of Service
- **Affected Component**: `app/services/storage.py`
- **STRIDE Category**: Denial of Service
- **Attacker Profile**: Malicious user.
- **Attack Scenario**: Attacker submits a specially crafted "pixel bomb" image file (e.g., compressed to 500 KB, but unpacking to $50,000 \times 50,000$ uncompressed pixels in RAM).
- **Preconditions**: Authenticated user uploading an image.
- **Potential Impact**: Memory exhaustion (OOM kill) of FastAPI or worker containers when processing or rendering image thumbnails.
- **Existing Controls**: File size is limited to 5 MB.
- **Control Gaps**: No check on uncompressed pixel dimensions.
- **Recommended Mitigation**: Enforce strict dimension bounds on image inspection (e.g., max $4096 \times 4096$ pixels, max 25 megapixels) using safe header parsing before loading entire buffers into memory.
- **Severity**: MEDIUM | **Likelihood**: LOW | **Risk Priority**: **MEDIUM**
- **Proposed Phase**: Phase 10.4
- **Verification Method**: Upload a compressed pixel bomb file; assert rejection before full buffer decompression.

---

### 6.6 Elevation of Privilege (E) & Repudiation (R)

#### [THR-ADMIN-001] Complete Absence of Role-Based Access Control (RBAC) [RESOLVED - Milestone 1]
- **Affected Component**: Entire backend (`app/db/models.py`, `app/api/deps.py`, `app/api/admin.py`)
- **STRIDE Category**: Elevation of Privilege
- **Attacker Profile**: Malicious user, insider, or attacker seeking unauthorized platform control.
- **Attack Scenario**: If administrative features (e.g. content moderation, account banning, dispute resolution) are implemented ad-hoc without formal RBAC, regular users or compromised API keys can call moderation endpoints.
- **Preconditions**: Lack of formal administrative architecture.
- **Potential Impact**: Arbitrary report deletion, unauthorized access to private recovery messages, malicious account suspension.
- **Mitigation Implemented**:
  1. Defined minimal server-enforced role model (`UserRole.USER`, `UserRole.ADMIN`). Client-supplied roles rejected at registration and profile update.
  2. Implemented `require_admin` dependency enforcing strict HTTP 403 Forbidden on non-admin users.
  3. Implemented secure one-time operational provisioning CLI (`scripts/promote_admin.py --email <email>`) with zero hardcoded credentials.
  4. Implemented `require_active_user` dependency blocking suspended users from creating listings, complaints, or recovery actions.
  5. On user suspension (`SUSPEND_USER`), a mandatory future expiry timestamp (`suspended_until` or `suspension_days >= 1`) is required, and active sessions in `user_sessions` are revoked immediately (`revoked_at = func.now()`).
  6. Expired suspensions (`suspended_until <= now`) automatically clear on the fly without manual DB intervention across authenticated dependencies and login. Early unsuspension is supported via `UNSUSPEND_USER` with full audit logging.
- **Severity**: HIGH | **Likelihood**: LOW | **Risk Status**: **RESOLVED**
- **Verification Evidence**: `tests/test_admin_moderation.py::test_non_admin_cannot_access_moderation_queue`, `test_suspension_requires_valid_future_expiry`, `test_expired_suspension_automatically_unblocks_without_admin_intervention`, and `test_early_unsuspension_by_admin`.

#### [THR-AUDIT-001] Tampering with Administrative Activity & Missing Audit Trail [RESOLVED - Milestone 1]
- **Affected Component**: `app/db/models.py` (`SecurityAuditLog`), `app/services/moderation.py`, `app/api/admin.py`, PostgreSQL trigger `trg_security_audit_logs_immutable`
- **STRIDE Category**: Repudiation / Tampering
- **Attacker Profile**: Rogue administrator, compromised admin account, or insider.
- **Attack Scenario**: An admin takes punitive moderation actions (hiding competitor listings, suspending users) and deletes or modifies audit logs to conceal malicious activity.
- **Preconditions**: Unlogged administrative mutations or editable audit log records.
- **Potential Impact**: Untraceable administrative abuse, lack of legal compliance, unprovable disputes.
- **Mitigation Implemented**:
  1. Created dedicated append-only `security_audit_logs` table capturing `admin_id`, `action`, `target_type`, `target_id`, `case_id`, `reason`, `before_state`, `after_state`, `ip_address`, `user_agent`, `created_at`.
  2. Audit log creation is transactionally atomic with target mutations inside the same database transaction.
  3. Zero API endpoints exist to edit, overwrite, or delete audit logs.
  4. Database-Level Trigger Immutability: PostgreSQL trigger `trg_security_audit_logs_immutable` enforces `BEFORE UPDATE OR DELETE ... RAISE EXCEPTION`, preventing direct SQL manipulation or deletion.
  5. Sensitive credentials, passwords, and raw coordinates are strictly excluded from state snapshots.
  6. Audit log query endpoint `GET /api/v1/admin/moderation/audit-logs` restricted to verified admins.
- **Severity**: MEDIUM | **Likelihood**: LOW | **Risk Status**: **RESOLVED**
- **Verification Evidence**: `tests/test_admin_moderation.py::test_audit_log_persisted_and_queryable` and `test_audit_log_database_level_immutability`.

#### [THR-USER-001] Unauthorized Account Deletion & Destructive Takeover [RESOLVED - Milestone 2]
- **Affected Component**: `app/api/auth.py`, `app/services/account_lifecycle.py`, `app/schemas/auth.py`
- **STRIDE Category**: Elevation of Privilege / Denial of Service
- **Attacker Profile**: Attacker with stolen session token, CSRF attacker, or adversary attempting to destroy another user's account.
- **Attack Scenario**: An attacker leverages a stolen bearer token or CSRF vector to delete a victim's account, cancelling active reports and destroying listings.
- **Preconditions**: Account deletion endpoint lacking re-authentication and explicit confirmation.
- **Potential Impact**: Irreversible loss of legitimate accounts, unauthorized report cancellation, griefing.
- **Mitigation Implemented**:
  1. Mandatory password re-authentication (`verify_password`) required in deletion request payload.
  2. Mandatory explicit confirmation phrase validation (`confirmation` must strictly match `'DELETE'` or `'DELETE ACCOUNT'`).
  3. Authorization boundary verification: user may only delete own account; target ID mismatch returns 403 Forbidden.
  4. Row-level database lock (`SELECT ... FOR UPDATE`) prevents concurrent deletion race conditions.
- **Severity**: HIGH | **Likelihood**: LOW | **Risk Status**: **RESOLVED**
- **Verification Evidence**: `tests/test_account_deletion.py::test_account_deletion_unauthenticated`, `test_account_deletion_wrong_password`, and `test_account_deletion_invalid_confirmation`.

#### [THR-USER-002] Residual PII & Stale Session Reuse Following Deletion [RESOLVED - Milestone 2]
- **Affected Component**: `app/api/deps.py`, `app/api/auth.py`, `app/db/models.py`, `app/services/account_lifecycle.py`
- **STRIDE Category**: Information Disclosure / Elevation of Privilege
- **Attacker Profile**: Former account owner, data scraper, or bearer of leaked pre-deletion JWT tokens.
- **Attack Scenario**: After an account is deleted, pre-existing access tokens or refresh tokens continue to access private endpoints, or user's PII remains exposed in historical reports and database dumps.
- **Preconditions**: Soft deletion without session revocation or PII scrubbing.
- **Potential Impact**: Privacy violation under GDPR/CCPA, unauthorized API operations using lingering credentials, email reuse lockout.
- **Mitigation Implemented**:
  1. Immediate session revocation (`UPDATE user_sessions SET revoked_at = now()`) for all active sessions.
  2. Stale token rejection: `get_current_user`, `get_optional_current_user`, `require_active_user`, `/login`, and `/refresh` inspect `is_deleted` and reject requests with HTTP 401 Unauthorized.
  3. Irreversible PII scrubbing: `name` replaced with `"Deleted User"`, `email` replaced with unroutable unique dummy `deleted_{id.hex}@deleted.invalid`, releasing original email for clean re-registration.
  4. Password hash scrambled with random unusable string, permanently preventing future authentication with old credentials.
- **Severity**: HIGH | **Likelihood**: LOW | **Risk Status**: **RESOLVED**
- **Verification Evidence**: `tests/test_account_deletion.py::test_deleted_user_stale_tokens_rejected` and `test_original_email_released_for_reregistration`.

#### [THR-USER-003] Cascading Data Orphanage & S3 Storage Leakage Following Deletion [RESOLVED - Milestone 2]
- **Affected Component**: `app/services/account_lifecycle.py`, `app/services/outbox.py`, `app/services/notification_consumer.py`, `app/services/storage.py`
- **STRIDE Category**: Information Disclosure / Denial of Service
- **Attacker Profile**: Deleted user or downstream consumers.
- **Attack Scenario**: Active reports remain discoverable or active in matching after creator account deletion, or images remain orphaned in MinIO/S3, or asynchronous consumers recreate records for deleted accounts.
- **Preconditions**: Deletion omitting outbox event emission, peripheral cleanup, or consumer safeguards.
- **Potential Impact**: Ghost listings deceiving seekers, storage quota exhaustion, notifications delivered to scrubbed users.
- **Mitigation Implemented**:
  1. Active report cancellation (`ReportStatus.CANCELLED`) and hiding (`is_hidden = True`, `hidden_reason = "Creator account deleted"`).
  2. Active recovery claims involving the user cancelled or rejected.
  3. Atomic `user.deleted` transactional outbox event emitted carrying all image keys.
  4. Peripheral data purged: `UserDevice`, `NotificationPreference`, `Notification`, and `UserDailyQuota` records permanently removed.
  5. Downstream asynchronous handler `handle_user_deleted_cleanup` purges S3 images idempotently with retry backoff.
  6. Consumer safeguards: Notification consumers and matching engine check `user.is_deleted` and skip deleted accounts.
- **Severity**: MEDIUM | **Likelihood**: LOW | **Risk Status**: **RESOLVED**
- **Verification Evidence**: `tests/test_account_deletion.py::test_active_reports_cancelled_and_hidden`, `test_peripheral_data_purged_on_deletion`, `test_s3_cleanup_handler_idempotent`, and `test_create_notification_rejected_for_deleted_account`.

---

## 7. Risk Priority Assessment & Matrix

| Risk Level | Definition | Threats |
| :--- | :--- | :--- |
| **CRITICAL** | High likelihood & severe impact. Threatens user physical safety, privacy, or core platform integrity. | **THR-REPORT-001** (Quota bypass & mass report creation)<br>**THR-LOCATION-001** (Public exposure of exact GPS incident coordinates) |
| **HIGH** | High likelihood with significant operational/security impact, or high impact with moderate likelihood. | **THR-AUTH-001** (Credential stuffing / no login throttling)<br>**THR-UPLOAD-001** (MIME spoofing & executable upload)<br>**THR-UPLOAD-002** (EXIF GPS leakage in photos)<br>**THR-LOCATION-002** (Iterative radius triangulation)<br>**THR-DOS-001** (Device flooding & push queue exhaustion)<br>**THR-ADMIN-001** (Unstructured admin permissions) |
| **MEDIUM** | Moderate likelihood or impact. Abuse or data leakage restricted in scope. | **THR-AUTH-002** (Sybil account registration)<br>**THR-AUTH-003** (Stale access token reuse)<br>**THR-RECOVERY-001** (Unilateral recovery completion)<br>**THR-AUDIT-001** (Missing security audit logging)<br>**THR-DOS-002** (Image decompression bomb) |
| **LOW** | Minor or cosmetic impact. | Public metadata scraping, lock-screen notification preview truncation. |

---

## 8. Summary of Existing Controls vs Control Gaps

| Subsystem | Existing Verified Controls | Identified Control Gaps |
| :--- | :--- | :--- |
| **Authentication** | Argon2id hashing, dual-token architecture, refresh token SHA-256 storage, refresh rotation, session revocation on logout. | No login/register rate limits, access token cannot be revoked before expiry, no password complexity requirements. |
| **Reports** | Report owner authorization checks on edit/delete, status transition state machine enforcement, max 5 images/report. | **Zero daily creation quota or active report cap enforced**, no spam/duplicate detection. |
| **Location & PostGIS** | GiST spatial indexing, ST_DWithin distance queries. | **Precise raw GPS coordinates returned publicly**, radius parameter unbounded, no spatial fuzzing. |
| **Media / Storage** | Client Content-Type whitelist, 5 MB file size limit, UUID object key generation. | **No magic byte verification**, raw EXIF metadata retained in S3 photos, unsanitized client file extension. |
| **Recovery Requests** | BOLA/IDOR authorization checks, duplicate pending claim rejection, status transition enforcement. | Unilateral completion allowed by either party, verification challenge brute-forcing unthrottled. |
| **Matching Engine** | Strict report ownership required to view matches, explainability score transparency. | Exact opposite report coordinates exposed in match detail view. |
| **Push Notifications** | Device token isolation across accounts, FCM payloads audited for 0 coordinate/token leaks, 1500ms debouncing. | No device count cap per user account (allows fan-out DoS). |
| **Administration** | Server-enforced RBAC (UserRole.ADMIN/USER), `require_admin` dependency, `require_active_user`, session revocation on suspension, append-only `SecurityAuditLog`, promote CLI (`scripts/promote_admin.py`). | Complete; future multi-admin maker-checker review workflows (Phase 11). |
| **Privacy / Retention** | Notification preferences allow disabling push channels, authenticated account deletion with password re-authentication, irreversible PII anonymization, active report/claim cancellation, peripheral data purging, transactional outbox S3 image cleanup (`user.deleted`), and consumer safeguards. | None identified. |

