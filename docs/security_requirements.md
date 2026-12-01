# Boomerang Testable Security Requirements Specification
**Phase 10.1 — Canonical Security Requirements & Automated Verification Criteria**

---

## 1. Authentication & Session Security (SEC-AUTH)

### [SEC-AUTH-001] Credential Stuffing & Login Brute-Force Rate Limiting
- **Description**: The system must throttle failed authentication attempts to `/api/v1/auth/login`.
- **Behavioral Specification**:
  - Maximum 5 attempts per email address within a rolling 60-second window.
  - Maximum 10 requests per client IP address within a rolling 60-second window.
  - Subsequent requests exceeding this threshold must return HTTP `429 Too Many Requests` with a `Retry-After` header indicating remaining wait time in seconds.
  - Fail-closed policy: Returns HTTP 503 if rate limiting storage (Redis) is unreachable.
- **Threat Addressed**: `THR-AUTH-001`
- **Verification Method**: Submit 6 sequential invalid password attempts for a test account. Assert the first 5 return 401 Unauthorized, and the 6th returns 429 Too Many Requests with valid `Retry-After`.

### [SEC-AUTH-002] Sybil Mass-Registration Rate Limiting
- **Description**: The system must throttle account registration at `/api/v1/auth/register`.
- **Behavioral Specification**:
  - Maximum 5 registrations per IP address per rolling 60-second window.
  - Trusted proxy traversal validates peer connection against `settings.TRUSTED_PROXIES`.
  - Fail-closed policy: Returns HTTP 503 if rate limiting storage (Redis) is unreachable.
- **Threat Addressed**: `THR-AUTH-002`
- **Verification Method**: Submit 6 sequential registration requests from the same IP. Assert the 6th request returns 429 Too Many Requests with valid `Retry-After`.

### [SEC-RATE-001] Distributed Sliding-Window Discovery Rate Limiting
- **Description**: The system must prevent automated geographic triangulation and API scraping via distributed Redis sliding windows.
- **Behavioral Specification**:
  - Anonymous callers to `GET /api/v1/reports`: Maximum 10 requests per minute per IP.
  - Authenticated callers to `GET /api/v1/reports`: Maximum 30 requests per minute per user ID (with secondary IP ceiling).
  - RFC 6585 compliance: Response headers include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset`.
  - Fail-open policy: If Redis is unavailable, requests are allowed (degraded) with a warning log, while PostGIS spatial coarsening remains strictly active.
- **Threat Addressed**: `THR-LOCATION-001`, `THR-RESOURCE-001`
- **Verification Method**: Run 11 anonymous requests against `/api/v1/reports`; assert the 11th returns 429.

### [SEC-PROXY-001] Trusted Reverse Proxy & Forwarded Header Verification
- **Description**: The system must prevent IP-spoofing attacks that attempt to bypass IP-based rate limiting or fraud controls.
- **Behavioral Specification**:
  - Direct connection peer IP (`request.client.host`) is strictly authoritative if peer is not in `settings.TRUSTED_PROXIES`. Incoming `X-Forwarded-For` headers from untrusted peers are ignored.
  - When peer is a trusted proxy, `X-Forwarded-For` is parsed via right-to-left traversal, selecting the rightmost untrusted IP address.
  - Production deployments behind reverse proxies (Nginx, ALB, Cloudflare) must explicitly configure trusted proxy IP/CIDR ranges.
  - Wildcard ranges (`0.0.0.0/0`, `::/0`) are forbidden.
  - Default configuration is strictly restricted to loopback (`["127.0.0.1", "::1"]`).
- **Threat Addressed**: `THR-AUTH-002`, `THR-RESOURCE-001`
- **Verification Method**: Send direct request with spoofed `X-Forwarded-For: 1.1.1.1` from untrusted IP; assert rate-limiting key is bound to peer IP, not spoofed header.

### [SEC-QUOTA-001] Authoritative PostgreSQL Report Quotas & Active Caps
- **Description**: Authoritative business quotas must prevent spam item generation and resource exhaustion.
- **Behavioral Specification**:
  - Missing reports: Maximum 5 reports created per day; maximum 10 simultaneously active reports.
  - Found reports: Tiered daily limit based on `UserTrustTier` (`NEW`: 5, `ESTABLISHED`: 15, `TRUSTED`: 30).
  - Daily reset: Midnight Indian Standard Time (`Asia/Kolkata`, UTC+05:30).
  - Atomicity & Durability: Checked and incremented with row locking (`SELECT ... FOR UPDATE`) in `user_daily_quotas`.
  - Non-refundable: Deleting or resolving reports does not restore daily consumed quota.
  - Status endpoint: `GET /api/v1/reports/quota-status` returns remaining allowances.
- **Threat Addressed**: `THR-SPAM-001`, `THR-RESOURCE-002`
- **Verification Method**: Create 6 missing reports in a day; assert 6th returns 429. Seed 10 active missing reports; assert next creation returns 429.

### [SEC-AUTH-003] Immediate Access Token Invalidation on Logout & Credential Change
- **Description**: The system must revoke access tokens upon user logout, password change, or account suspension.
- **Behavioral Specification**:
  - Updating `User.tokens_invalid_before` must reject any access token with `iat <= tokens_invalid_before` with HTTP `401 Unauthorized`.
  - Calling `POST /api/v1/auth/logout` revokes the refresh session and invalidates current access tokens.
- **Threat Addressed**: `THR-AUTH-003`
- **Verification Method**: Obtain access token, call `/logout`, then immediately call `/api/v1/users/me` with the previous access token; assert HTTP 401 Unauthorized.

### [SEC-AUTH-004] Password Complexity & Length Bounding
- **Description**: User passwords must meet minimum entropy criteria and enforce upper length limits.
- **Behavioral Specification**:
  - Minimum length: 10 characters.
  - Maximum length: 128 characters.
  - Reject common passwords from a top-10,000 dictionary.
- **Threat Addressed**: `THR-AUTH-001`
- **Verification Method**: Submit registration with 9-character password (assert 422), "password1234" (assert 422), and 129-character password (assert 422).

---

## 2. API Authorization & IDOR/BOLA Protection (SEC-API)

### [SEC-API-001] Strict Object Ownership Verification on Report Modifications
- **Description**: Only the original creator of a report may edit its contents, upload images, delete images, or transition its status.
- **Behavioral Specification**:
  - Any request to `PATCH /api/v1/reports/{id}`, `POST /api/v1/reports/{id}/images`, or `DELETE /api/v1/reports/{id}/images/{img_id}` where `report.created_by_user_id != current_user.id` must be rejected with HTTP `403 Forbidden`.
  - Non-existent reports must return HTTP `404 Not Found` without disclosing existence.
- **Threat Addressed**: `THR-API-001`
- **Verification Method**: Authenticate as User B and attempt to PATCH a report created by User A. Assert HTTP 403 Forbidden.

### [SEC-API-002] Immutable Terminal State Transitions
- **Description**: Reports in terminal states cannot be transitioned back to active.
- **Behavioral Specification**:
  - A report with `status in {RESOLVED, CANCELLED, EXPIRED}` cannot be updated to `ACTIVE` or any other status. Attempted transitions must return HTTP `422 Unprocessable Content`.
- **Threat Addressed**: `THR-API-001`
- **Verification Method**: Create report, transition to `RESOLVED`, attempt to transition back to `ACTIVE`; assert HTTP 422.

---

## 3. Report Creation Quotas & Abuse Prevention (SEC-QUOTA)

### [SEC-QUOTA-001] Daily Missing Report Creation Quota
- **Description**: A user is limited to creating at most 5 Missing reports per calendar day.
- **Behavioral Specification**:
  - Quota tracks calendar days in the `Asia/Kolkata` timezone (`UTC+05:30`), resetting at 00:00:00 Asia/Kolkata.
  - The 6th creation attempt within the same calendar day must be rejected with HTTP `429 Too Many Requests` with a detail message indicating daily quota exceeded.
  - Editing, resolving, cancelling, or deleting reports does **not** refund the consumed daily creation slot.
- **Threat Addressed**: `THR-REPORT-001`
- **Verification Method**: In a test session, create 5 Missing reports successfully. Attempt to create a 6th Missing report; assert HTTP 429 Too Many Requests. Cancel 1 report and attempt creation again; assert still rejected with 429.

### [SEC-QUOTA-002] Active Missing Report Cap
- **Description**: A user cannot maintain more than 10 simultaneously active Missing reports.
- **Behavioral Specification**:
  - Before inserting an active Missing report, the backend counts existing reports where `created_by_user_id == current_user.id` and `type == MISSING` and `status == ACTIVE`.
  - If count $\ge 10$, the request must be rejected with HTTP `422 Unprocessable Content`.
- **Threat Addressed**: `THR-REPORT-001`
- **Verification Method**: Seed 10 active Missing reports for a user across previous days. Attempt to create an 11th; assert HTTP 422 Unprocessable Content. Transition 1 to RESOLVED, then create; assert success.

### [SEC-QUOTA-003] Found Report Progressive Daily Tiers
- **Description**: Found reports are subject to progressive daily limits based on account trust tier.
- **Behavioral Specification**:
  - New Account: Max 5 Found reports / day.
  - Established Account: Max 15 Found reports / day.
  - Trusted Account: Max 30 Found reports / day.
  - Quotas reset at midnight Asia/Kolkata.
  - Each distinct physical item found must be reported individually (no batching).
- **Threat Addressed**: `THR-REPORT-001`
- **Verification Method**: Create 6 Found reports on a New Account; assert the 6th returns HTTP 429 Too Many Requests.

### [SEC-QUOTA-004] Transactional Quota Consistency & Concurrency Protection
- **Description**: Quota reservation and report creation must commit atomically without race condition bypass.
- **Behavioral Specification**:
  - Quota checks and consumption must occur within the same PostgreSQL transaction as the report insertion (`SELECT ... FOR UPDATE` or advisory lock on `user_id`).
  - If the report transaction rolls back, no quota slot is consumed.
- **Threat Addressed**: `THR-REPORT-001`
- **Verification Method**: Fire 10 concurrent report creation requests simultaneously using `asyncio.gather` on an account with 2 remaining quota slots. Assert exactly 2 succeed and 8 fail with 429.

---

## 4. Location Privacy & Spatial Security (SEC-LOCATION)

### [SEC-LOCATION-001] Public Coordinate Obfuscation & Counterparty Shield
- **Description**: Public discovery and counterparty views must never return high-precision raw GPS incident coordinates.
- **Behavioral Specification**:
  - `GET /api/v1/reports` and public `GET /api/v1/reports/{id}` must return coarsened coordinates (`location_fuzzed`) rounded to a ~1.1 km grid (`ST_SnapToGrid`).
  - Raw 7-decimal-place incident coordinates must strictly be serialized ONLY for the authentic report creator (`report.created_by_user_id == current_user.id`).
  - Recovery counterparties (requester or finder) receive ZERO coordinates in recovery payloads, and coarsened coordinates in direct report views.
- **Threat Addressed**: `THR-LOCATION-001`
- **Verification Method**: Call `GET /api/v1/reports` as an unauthenticated or third-party user; assert returned coordinates are fuzzed. Authenticate as recovery counterparty; assert recovery response contains zero coordinates and report details returns fuzzed coordinates.

### [SEC-LOCATION-002] Spatial Anti-Triangulation & Radius Quantization
- **Description**: Spatial search parameters must prevent coordinate triangulation via microscopic differential radius probes.
- **Behavioral Specification**:
  - `radius_km` parameter must reject non-whitelisted values. Allowed values: `[1.0, 2.0, 5.0, 10.0, 25.0, 50.0]`.
  - Maximum search radius is capped at 50.0 km.
  - Search origin coordinates are snapped to a ~1.1 km grid before executing PostGIS spatial queries.
  - Distance values (`distance_km`) in public search responses must be quantized to 0.5 km multiples.
  - Spatial results must be sorted using bucketed distance bands to prevent order-based micro-triangulation.
- **Threat Addressed**: `THR-LOCATION-002`
- **Verification Method**: Call `GET /api/v1/reports?latitude=37.77&longitude=-122.41&radius_km=1.2345`; assert HTTP 422 Unprocessable Content. Probe adjacent coordinates; assert quantized distances and snapped origin behavior.

### [SEC-LOCATION-003] Explicit Coordinate Obfuscation Indicator (is_approximate_location)
- **Description**: API responses returning geospatial coordinates must inform clients whether coordinates are exact or approximate.
- **Behavioral Specification**:
  - `ReportResponse` and `MatchReportSummary` must serialize `is_approximate_location: bool`.
  - Value must evaluate to `False` strictly when viewer is authenticated report author.
  - Value must evaluate to `True` for all public or non-owner callers.
- **Threat Addressed**: `THR-LOCATION-001`, `THR-LOCATION-003`
- **Verification Method**: Fetch report as creator and assert `is_approximate_location == false`; fetch as public user and assert `is_approximate_location == true`.

### [SEC-LOCATION-004] Flutter While-Using-App Only & Zero Background Tracking
- **Description**: The mobile application must never track or monitor user location in the background.
- **Behavioral Specification**:
  - Request only while-using-app location permissions.
  - Background location permissions (`ACCESS_BACKGROUND_LOCATION`, `NSLocationAlwaysAndWhenInUseUsageDescription`) are strictly forbidden.
  - iOS `Info.plist` must specify `NSLocationWhenInUseUsageDescription`.
- **Threat Addressed**: `THR-LOCATION-003`
- **Verification Method**: Inspect iOS `Info.plist` and Android manifest; verify absence of background location permissions and presence of when-in-use description.

### [SEC-LOCATION-005] Flutter Pre-Permission Rationale & Manual Fallback
- **Description**: The mobile application must present clear context before prompting for location access and provide complete manual fallbacks when access is denied.
- **Behavioral Specification**:
  - Display `LocationRationaleSheet` before triggering the OS location permission dialog from an unknown state.
  - Handle `denied`, `deniedForever`, and `serviceDisabled` gracefully without blocking application navigation.
  - Provide interactive manual map search and pin-drop functionality across all report creation and exploration flows.
  - Provide dedicated Location Privacy disclosures in `SettingsScreen`.
- **Threat Addressed**: `THR-LOCATION-003`
- **Verification Method**: Execute Flutter widget tests verifying rationale modal display, denial handling, and seamless manual fallback navigation.

---

## 5. Recovery Requests & Handshake Security (SEC-RECOVERY)

### [SEC-RECOVERY-001] Two-Party Mutual In-App Confirmation for Recovery Completion (Option B)
- **Description**: Recovery requests cannot be unilaterally completed by one party.
- **Behavioral Specification**:
  - When a recovery request is in `ACCEPTED` status, transition to `COMPLETED` requires independent in-app physical handover confirmation by both the requester and the recipient.
  - Submitting `PATCH /api/v1/recovery-requests/{id}` with `status=COMPLETED` is forbidden and rejected with HTTP 422.
  - Each participant independently calls `POST /api/v1/recovery-requests/{id}/confirm-handover`.
  - The request remains in `ACCEPTED` status until both participants have recorded their confirmation timestamp under row-level database locks (`SELECT ... FOR UPDATE`).
  - Upon recording the second confirmation, the request atomically transitions to `COMPLETED` and the associated report transitions to `RESOLVED`, emitting outbox domain events.
- **Threat Addressed**: `THR-RECOVERY-001`
- **Verification Method**: Finder attempts to mark recovery request COMPLETED via direct PATCH; assert HTTP 422. First participant calls confirm-handover; assert status remains ACCEPTED. Second participant calls confirm-handover; assert status becomes COMPLETED and report becomes RESOLVED.

### [SEC-RECOVERY-002] Recovery Verification Guessing Rate Limit
- **Description**: Answering recovery verification questions is bounded against brute-force guessing.
- **Behavioral Specification**:
  - Maximum 3 incorrect verification attempts allowed per recovery request.
  - On the 4th failure, the recovery request is automatically transitioned to `REJECTED`, and the requester is placed in a 24-hour cooldown for that report.
- **Threat Addressed**: `THR-RECOVERY-002`
- **Verification Method**: Submit 4 sequential incorrect verification responses; assert request transitions to REJECTED and subsequent attempts return HTTP 422.

---

## 6. File Upload & Storage Security (SEC-UPLOAD)

### [SEC-UPLOAD-001] File Magic-Byte Signature Verification
- **Description**: Uploaded files must match magic byte signatures, regardless of client `Content-Type` header.
- **Behavioral Specification**:
  - Read first 32 bytes of uploaded file. Validate:
    - JPEG: `FF D8 FF`
    - PNG: `89 50 4E 47 0D 0A 1A 0A`
    - WebP: `52 49 46 46` ... `57 45 42 50`
  - Any mismatch must return HTTP `422 Unprocessable Content`.
- **Threat Addressed**: `THR-UPLOAD-001`
- **Verification Method**: Create a text file containing `<?php echo 'exploit'; ?>`, name it `photo.jpg` with `Content-Type: image/jpeg`. Upload to `POST /reports/{id}/images`; assert HTTP 422.

### [SEC-UPLOAD-002] EXIF Metadata & GPS Coordinate Stripping
- **Description**: Uploaded images must be stripped of all EXIF, GPS, device, and private metadata before storage.
- **Behavioral Specification**:
  - Image bytes must be decoded and re-encoded via an image sanitization pipeline.
  - S3 stored files must have zero EXIF or GPS tags.
- **Threat Addressed**: `THR-UPLOAD-002`
- **Verification Method**: Upload a JPEG containing GPS tags (`GPSLatitude`, `GPSLongitude`). Download the stored object from MinIO/S3 and inspect with `exifread`/Pillow; assert zero GPS tags exist.

### [SEC-UPLOAD-003] Image Dimension Bounding
- **Description**: Image dimensions must be bounded to prevent decompression bombs.
- **Behavioral Specification**:
  - Maximum image width: 4096 pixels.
  - Maximum image height: 4096 pixels.
  - Maximum total pixels: 25,000,000 pixels.
- **Threat Addressed**: `THR-DOS-002`
- **Verification Method**: Upload an image with dimensions $5000 \times 5000$; assert HTTP 422 Unprocessable Content.

---

## 7. Device & Push Notification Security (SEC-NOTIFICATION)

### [SEC-NOTIFICATION-001] Active Device Cap per User
- **Description**: Limit the maximum number of active devices per user account to prevent push fanout denial of service.
- **Behavioral Specification**:
  - Maximum 10 simultaneously active user devices per account.
  - Registering an 11th device automatically marks the least-recently active device `is_active = False`.
- **Threat Addressed**: `THR-DOS-001`
- **Verification Method**: Register 12 distinct devices sequentially on a user account; query database and assert exactly 10 have `is_active == True`.

### [SEC-NOTIFICATION-002] Payload Privacy Invariant
- **Description**: Notification payloads must never contain sensitive identifiers or exact coordinates.
- **Behavioral Specification**:
  - FCM data payloads and in-app notification data must exclude: passwords, credential hashes, raw tokens (`fcm_token`, `verification_token`), and raw GPS coordinates (`latitude`, `longitude`, `lat`, `lon`).
- **Threat Addressed**: `THR-NOTIF-002`
- **Verification Method**: Trigger notifications across all 9 notification types; assert payload validation scanner finds zero forbidden keys.

---

## 8. Asynchronous Processing & Kafka Security (SEC-KAFKA)

### [SEC-KAFKA-001] Asynchronous Offset-Commit Boundary Invariant
- **Description**: Handler database mutations and Kafka offset commits must follow strict idempotent boundaries.
- **Behavioral Specification**:
  - DB mutations and idempotency records (`ConsumerEvent`) must commit in the same transaction.
  - A failure to commit Kafka offset after successful DB commit must never re-execute handler side effects during retry.
- **Threat Addressed**: `THR-KAFKA-002`
- **Verification Method**: Simulate offset commit failure; retry consumer record and assert duplicate is safely skipped.

---

## 9. Administrative Governance & Moderation (SEC-ADMIN)

### [SEC-ADMIN-001] Role-Based Access Control on Administrative Operations
- **Description**: Administrative endpoints must require explicit elevated role assignment.
- **Behavioral Specification**:
  - Endpoints under `/api/v1/admin/*` must verify `current_user.role in {MODERATOR, SUPERADMIN}`.
  - Regular user accounts must receive HTTP `403 Forbidden`.
- **Threat Addressed**: `THR-ADMIN-001`
- **Verification Method**: Call an administrative route with a standard user token; assert HTTP 403 Forbidden.

### [SEC-ADMIN-002] Immutable Security Audit Logging
- **Description**: All administrative actions, role assignments, and security-relevant events must generate immutable audit records.
- **Behavioral Specification**:
  - Records in `security_audit_logs` cannot be updated or deleted through application APIs.
- **Threat Addressed**: `THR-AUDIT-001`
- **Verification Method**: Perform a moderation action; assert an audit log row is created with matching operator ID, timestamp, and action description.

---

## 10. Privacy & Data Lifecycle (SEC-PRIVACY)

### [SEC-PRIVACY-001] Transactional User Account Deletion & Anonymization
- **Description**: Support secure account deletion complying with right-to-be-forgotten privacy standards.
- **Behavioral Specification**:
  - Anonymize user personal data (email, name, password hash).
  - Deactivate all user devices and revoke all user sessions.
  - Safely handle cascade deletion across reports, S3 photos, recovery requests, and notifications without leaving orphan assets.
- **Threat Addressed**: `THR-PRIVACY-001`
- **Verification Method**: Create user with reports, images, and devices. Execute account deletion; assert user profile is scrubbed and S3 images are removed.

---

## 11. Image Upload & File Storage Security (SEC-IMG)

### [SEC-IMG-001] File Signature Detection & Strict Format Validation
- **Description**: Report image uploads must be validated using true magic-byte file signatures rather than untrusted client MIME headers or extensions.
- **Behavioral Specification**:
  - Allowed formats are strictly limited to JPEG (`\xFF\xD8\xFF`), PNG (`\x89PNG\r\n\x1a\n`), and WebP (`RIFF...WEBP`).
  - Mismatched or non-image payloads (e.g. SVG, shell scripts, HTML, executables) must be rejected with HTTP `422 Unprocessable Content`.
  - File extensions in server-generated storage keys must reflect verified image signatures rather than client-supplied filenames.
- **Threat Addressed**: `THR-FILE-001`, `THR-API-001`
- **Verification Method**: Submit non-image payload with `image/jpeg` header; assert HTTP 422. Submit valid JPEG named `.png`; assert server normalizes key to `.jpg`.

### [SEC-IMG-002] Resource Exhaustion & Decompression Bomb Protection
- **Description**: The system must enforce bounded memory allocation during upload streaming and image parsing.
- **Behavioral Specification**:
  - Maximum upload file size is strictly capped at 5 MB (`settings.IMAGE_MAX_FILE_SIZE_BYTES`); files exceeding this limit must be rejected with HTTP `413 Content Too Large` before full memory buffering.
  - Image dimensions must not exceed 4096 x 4096 pixels; pixel count must not exceed 25,000,000 pixels (`settings.IMAGE_MAX_TOTAL_PIXELS`).
- **Threat Addressed**: `THR-RESOURCE-001`
- **Verification Method**: Upload 5.1 MB file (assert 413). Upload 4097x50 px image (assert 422). Upload decompression bomb (assert 422).

### [SEC-IMG-003] Location Privacy & Complete EXIF/GPS Metadata Stripping
- **Description**: Uploaded photographs must not expose physical incident coordinates or camera hardware identifiers through metadata.
- **Behavioral Specification**:
  - All incoming images must be decoded and re-encoded into a clean pixel canvas before storage.
  - All EXIF tags, GPSInfo coordinates (tag `0x8825`), camera make/model, and software timestamps must be 100% stripped.
  - Orientation must be normalized via `ImageOps.exif_transpose` prior to metadata removal.
- **Threat Addressed**: `THR-LOCATION-001`, `THR-PRIVACY-001`
- **Verification Method**: Upload JPEG with embedded GPS tags. Fetch image from `GET /api/v1/reports/{report_id}/images/{image_id}`; assert 0x8825 and all EXIF tags are absent.

### [SEC-IMG-004] Image Authorization & Hardened Security Headers
- **Description**: Report images must be protected by strict ownership checks and security headers.
- **Behavioral Specification**:
  - Only the report creator may upload or delete images (HTTP 403 for other users).
  - Active reports permit public image viewing; non-active reports (CANCELLED, RESOLVED, EXPIRED) restrict retrieval to the report creator.
  - Responses from the image retrieval endpoint must include `Content-Security-Policy: default-src 'none'; sandbox`, `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store` to prevent public or intermediary cache persistence across report status transitions.
- **Threat Addressed**: `THR-API-001`, `THR-FILE-002`
- **Verification Method**: Attempt cross-user upload (assert 403). Transition report to RESOLVED and attempt unauthorized viewing (assert 403). Inspect response headers on successful view (assert CSP, nosniff, and Cache-Control: no-store).

### [SEC-IMG-005] Storage Resilience, Compensating Cleanup & Upload Rate Limiting
- **Description**: Prevent orphaned object accumulation and upload flooding.
- **Behavioral Specification**:
  - Compensating rollback: If database transaction fails after S3 upload, the uploaded object is immediately deleted from S3.
  - Each report is limited to at most 5 images (`settings.IMAGE_MAX_PER_REPORT`), enforced under parent report row-locking.
  - Image uploads are throttled to 10 requests per minute per user ID.
- **Threat Addressed**: `THR-RESOURCE-002`, `THR-STORAGE-001`
- **Verification Method**: Simulate database failure on upload (assert S3 object deleted). Upload 6 images to 1 report (assert 6th returns 422). Exceed 10 uploads/min (assert 429).

---

## 12. Administrative Governance & Audit Trail (SEC-ADMIN)

### [SEC-ADMIN-001] Role-Based Administrative Access Control & Provisioning
- **Description**: Elevated administrative operations must be strictly restricted to server-verified administrator accounts.
- **Behavioral Specification**:
  - Minimal role model: `UserRole.USER` and `UserRole.ADMIN`.
  - Ordinary users cannot promote themselves; registration and profile update APIs ignore or reject client-supplied `role` attributes.
  - Admin endpoints (`/api/v1/admin/moderation/*`) strictly enforce the `require_admin` dependency. Unauthorized or regular users receive HTTP `403 Forbidden` ("Administrator privileges required").
  - Provisioning of initial admin accounts is performed via secure server-side CLI (`scripts/promote_admin.py --email <email>`) without hardcoded credentials.
- **Threat Addressed**: `THR-ADMIN-001`
- **Verification Method**: Query `/api/v1/admin/moderation/cases` with regular user token (assert HTTP 403). Promote user via database/CLI and re-query (assert HTTP 200). Register account with `"role": "ADMIN"` (assert user role in DB remains `USER`).

### [SEC-ADMIN-002] User Moderation Complaints & Case Aggregation
- **Description**: Authenticated users can submit complaints regarding listings, users, or recovery requests without exposing reporter identity or flooding the queue.
- **Behavioral Specification**:
  - Endpoint: `POST /api/v1/moderation/report`.
  - Categories: `SPAM`, `FRAUD`, `DUPLICATE`, `HARASSMENT`, `POLICY_VIOLATION`.
  - Self-reporting is prevented: Attempting to report one's own report or account returns HTTP `422 Unprocessable Content`.
  - Duplicate complaint spam is prevented: Enforced via PostgreSQL composite unique constraint `(reporter_user_id, subject_type, subject_id)`. Subsequent submission returns HTTP `409 Conflict`.
  - Rate limiting: Distributed Redis sliding-window limiter throttles complaint submissions at 10 requests/minute per user ID.
  - Case Grouping: Multiple complaints for the same subject aggregate into a single active `ModerationCase`, incrementing `reporter_count` and adjusting priority.
- **Threat Addressed**: `THR-SPAM-001`, `THR-PRIVACY-001`
- **Verification Method**: Submit complaint on another user's item (assert 201). Re-submit identical complaint (assert 409). Submit complaint on own item (assert 422). Submit 2 complaints from 2 distinct users for same item (assert both attach to same `case_id` with `reporter_count == 2`).

### [SEC-ADMIN-003] Listing Visibility Controls & Account Suspension Invariants
- **Description**: Moderation enforcement actions must protect public catalog safety while preserving author visibility, mandatory suspension expiry, and immediate session termination on suspension.
- **Behavioral Specification**:
  - HIDE_REPORT: Sets `Report.is_hidden = True`. Hidden reports are excluded from public discovery queries (`GET /api/v1/reports`). Direct fetch (`GET /api/v1/reports/{id}`) returns HTTP `404 Not Found` to public/unauthorized callers, while remaining accessible with `is_hidden=True` to the report creator and administrators.
  - RESTORE_REPORT: Sets `Report.is_hidden = False`, returning listing to public visibility.
  - SUSPEND_USER: Sets `User.is_suspended = True` and strictly requires a future expiry timestamp (`suspended_until` or `suspension_days >= 1`). Atomically revokes all active sessions in `user_sessions` (`revoked_at = func.now()`). Existing tokens are immediately rejected with HTTP `401 Unauthorized`. Active suspensions fail `require_active_user` with HTTP `403 Forbidden` on report creation and complaint endpoints.
  - Automatic Expiry Clearance: Expired suspensions (`suspended_until <= now`) automatically clear on the fly without manual DB intervention across authenticated dependencies and login.
  - Early Unsuspension: Admins can unsuspend accounts early using `UNSUSPEND_USER`, which clears `is_suspended` and `suspended_until` while recording both the pre-existing and cleared states in `SecurityAuditLog`.
  - Row Locking: Target entities and moderation cases are locked with `SELECT ... FOR UPDATE` during action execution.
- **Threat Addressed**: `THR-ADMIN-001`, `THR-AUTH-003`
- **Verification Method**: Execute HIDE_REPORT (assert hidden from public list and direct GET returns 404 to public, 200 to author). Execute SUSPEND_USER without expiry (assert 422). Execute SUSPEND_USER with valid expiry (assert existing session token returns 401; fresh login token returns 403 on POST /reports). Verify expired suspension automatically unblocks on login and report creation without admin intervention. Execute early UNSUSPEND_USER (assert creation succeeds with 201).

### [SEC-AUDIT-001] Append-Only Security Audit Logging & Privacy Invariants
- **Description**: Every administrative action must produce an immutable audit log entry transactionally consistent with the database mutation, backed by database-level triggers.
- **Behavioral Specification**:
  - Table: `security_audit_logs`.
  - Columns: `id`, `admin_id`, `action`, `target_type`, `target_id`, `case_id`, `reason`, `before_state`, `after_state`, `ip_address`, `user_agent`, `created_at`.
  - Transactional Atomicity: Created and committed within the same database transaction as the moderation mutation.
  - Immutability: Zero API endpoints exist to update, edit, or delete audit log entries.
  - Database-Level Trigger Protection: PostgreSQL trigger `trg_security_audit_logs_immutable` enforces `BEFORE UPDATE OR DELETE ... RAISE EXCEPTION` at the database level, rejecting direct SQL update and delete commands.
  - Redaction: Passwords, authentication secrets, tokens, and raw geographic coordinates are excluded from `before_state` and `after_state` snapshots.
  - Query API: `GET /api/v1/admin/moderation/audit-logs` is restricted to verified administrators (HTTP 403 for non-admins).
- **Threat Addressed**: `THR-AUDIT-001`
- **Verification Method**: Execute moderation action; query `/api/v1/admin/moderation/audit-logs` (assert log exists with matching admin_id, action, target_id, and after_state). Query audit logs with non-admin token (assert 403). Attempt direct SQL UPDATE or DELETE on `security_audit_logs` (assert exception raised by PostgreSQL trigger).

### [SEC-USER-001] Account Deletion & Authentication Invariants (Milestone 2)
- **Description**: Users must be able to delete their own account through a strictly authenticated workflow requiring password re-authentication and explicit confirmation, with immediate session invalidation.
- **Behavioral Specification**:
  - Endpoints: `DELETE /api/v1/users/me` and alias `POST /api/v1/users/me/delete`.
  - Authentication: Requires valid Bearer JWT. Unauthenticated requests are rejected with HTTP 401 Unauthorized.
  - Re-Authentication: Requires user's current password (`password`) in the request body verified via `verify_password()`. Incorrect password returns HTTP 401 Unauthorized.
  - Explicit Confirmation: Requires `confirmation` field exactly matching `'DELETE'` or `'DELETE ACCOUNT'`. Invalid or missing confirmation returns HTTP 422 Unprocessable Content.
  - Actor Authorization: Users may only delete their own account. Attempting to delete another user's ID returns HTTP 403 Forbidden.
  - Row Locking: Deletion acquires a row-level database lock (`SELECT ... FOR UPDATE`) on the `User` record.
  - Idempotency: Repeated deletion requests on an already deleted account safely return HTTP 200 without side effects.
  - Token Revocation: Active sessions are revoked in PostgreSQL (`UPDATE user_sessions SET revoked_at = now() WHERE user_id = :id AND revoked_at IS NULL`).
  - Stale Token Rejection: `get_current_user`, `get_optional_current_user`, and `require_active_user` reject deleted accounts (`is_deleted=True`) with HTTP 401 Unauthorized.
  - Login & Refresh Rejection: Calling `/api/v1/auth/login` or `/api/v1/auth/refresh` for a deleted account returns HTTP 401 Unauthorized.
- **Threat Addressed**: `THR-USER-001`, `THR-USER-002`, `THR-AUTH-003`
- **Verification Method**: Unauthenticated call (assert 401). Incorrect password (assert 401). Invalid confirmation phrase (assert 422). Successful deletion (assert 200). Stale access token reuse (assert 401). Refresh token reuse (assert 401). Login attempt (assert 401).

### [SEC-USER-002] PII Anonymization, Cascading Data Purge & Outbox Invariants (Milestone 2)
- **Description**: Account deletion must irreversibly scrub PII, cancel active reports and claims, purge peripheral records, emit a transactional outbox event for S3 object cleanup, and preserve referential integrity and audit trails.
- **Behavioral Specification**:
  - PII Scrubbing:
    - `name` is replaced with `"Deleted User"`.
    - `email` is replaced with `deleted_{user.id.hex}@deleted.invalid`, releasing original email address for clean future re-registration.
    - `password_hash` is scrambled with a random unusable hash.
    - `is_deleted` set to `True`, `deleted_at` set to current UTC timestamp.
  - Cascading Report Lifecycle:
    - User's `ACTIVE` reports transition to `ReportStatus.CANCELLED`, `is_hidden = True`, and `hidden_reason = "Creator account deleted"`.
  - Cascading Recovery Claims:
    - Active claims where deleted user is requester transition to `CANCELLED`.
    - Active claims where deleted user is report creator transition to `REJECTED`.
  - Peripheral Data Purge:
    - All records in `UserDevice` (push tokens), `NotificationPreference`, `Notification`, and `UserDailyQuota` associated with the user ID are permanently deleted.
  - Transactional Outbox & Object Storage Cleanup:
    - Transactionally commits a `user.deleted` OutboxEvent (`AggregateType.USER`) containing `user_id`, `deleted_at`, and all image object keys from the user's cancelled reports.
    - Outbox cleanup handler `handle_user_deleted_cleanup` deletes S3 image objects via `delete_image_from_s3()`. The handler is idempotent and retries on transient storage errors.
  - Consumer Safeguards:
    - Asynchronous notification consumers and event handlers inspect `user.is_deleted` and abort, preventing data recreation or notification dispatch for deleted accounts.
  - Referential Integrity & Audit Immutability:
    - Foreign keys with `ondelete="RESTRICT"` (`Report`, `RecoveryRequest`, `SecurityAuditLog`) remain fully valid; historical evidence is preserved without violating foreign key constraints.
    - Commits an immutable `SecurityAuditLog` record (`action = "ACCOUNT_DELETED"`, `target_type = "USER"`, `admin_id = user_id`) protected by trigger `trg_security_audit_logs_immutable`.
- **Threat Addressed**: `THR-USER-002`, `THR-USER-003`, `THR-AUDIT-001`
- **Verification Method**: Verify user fields in DB (`name == "Deleted User"`, unique dummy email, scrambled password hash). Verify active reports cancelled and hidden with image keys in outbox event. Verify active recovery claims cancelled/rejected. Verify devices, preferences, notifications, and quotas deleted from DB. Verify S3 cleanup handler idempotency and retryability. Verify audit log created and protected against SQL UPDATE/DELETE. Verify `create_notification` rejects deleted account with ValueError.


