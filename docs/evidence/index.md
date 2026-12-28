# CloudVault report evidence

This index records observed results. The [requirements matrix](../requirements.md) links project requirements to the coursework rubric and report sections. Use synthetic fixtures and review screenshots for credentials, tokens and personal identifiers before adding them.

## Checkpoint 1 — Local service and browser client

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, FastAPI 0.169.1, Uvicorn 0.58.0, Chromium 147.0.7727.15
- **Scope:** Local testing on `127.0.0.1:8000`. The screenshots show the browser client and API documentation.

| Evidence | Observation | Report section |
|---|---|---|
| [Use-case diagram](../diagrams/use-cases.png) and [source](../diagrams/use-cases.puml) | The diagram covers the intended system. The visitor’s service status check is implemented. | 3.1.1 |
| [Architecture decisions](../architecture.md) | The proposed AWS design and comparison criteria provide a basis for later provider research and cost measurements. | 2.4–2.5 |
| [Desktop client](local/service-status.png) | Chromium requested `GET /health` and received HTTP 200 with `{"status":"ok"}`. The client displayed **API online** and **HTTP 200** at 1280 × 800. | 3.1.3–3.1.4 |
| [Mobile viewport](local/service-status-mobile.png) | The same browser displayed the result at 390 × 844 without horizontal scrolling. | 3.1.3–3.1.4 |
| [Local Swagger UI](local/api-docs.png) | The browser loaded the OpenAPI schema and rendered the `GET /health` operation. | 3.1.1–3.1.4 |

### Verification results

| Check | Result |
|---|---|
| Fresh Python 3.12 environment | Installed `requirements.lock` with `pip install --require-hashes`. The dependency check reported no broken requirements. |
| `python -m pytest -q -W error` | 3 passed. The tests cover the health response, browser page and assets, and the local OpenAPI contract. |
| `python -m ruff check app tests` and `python -m ruff format --check app tests` | Both passed. |
| Browser retry | A simulated HTTP 503 displayed **API unavailable**. Selecting **Check again** restored the live HTTP 200 result. |
| Production profile tested locally | `/` and `/health` returned 200. `/docs` and `/openapi.json` returned 404. The documentation link was absent. |
| Git exclusions | `git check-ignore` confirmed that sample paths for local environment files, credentials, key files, databases, raw screenshots and the virtual environment were ignored. |

The first browser run exposed a Swagger UI error when the external JavaScript bundle failed to load. Serving the assets locally resolved the error. The browser retest confirmed the rendered operation and reported no page errors. The initial test client also raised a deprecation warning. Using HTTPX’s ASGI transport allowed the suite to pass with warnings treated as errors.

## Checkpoint 2 — Persistent ownership and migrations

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, SQLAlchemy 2.0.59, Alembic 1.20.1 and file-backed SQLite
- **Report sections:** 3.1.1 for the data model, 3.1.2 for ownership and migration design, 3.1.4 for local tests

The [entity relationship diagram](../diagrams/vault-schema.png) shows the three owner relationships. The [migration output](local/schema-migration.txt) records the CLI checks and separate Python processes used to write and read synthetic records.

| Check | Observed result |
|---|---|
| Empty database and upgrade | A new file started with zero tables. Alembic reached `0001 (head)` and reported no new upgrade operations. |
| Persistence | A second process read one user, session, credential and document. All owner references matched. Credential bytes and the initial document state survived reopening. |
| Rollback and reapplication | Downgrading the disposable database to base left only Alembic’s version table. Reapplying the revision restored the schema. |
| Constraints | SQLite rejected duplicate account emails, duplicate session digests, unknown owners in all three child tables and an invalid document state. |
| Regression checks | `python -m pytest -q -W error` passed all 11 tests. Ruff lint and formatting checks passed. Pip reported no broken requirements. |

The first manual check encountered an Alembic version table left by migration generation. A fresh, uniquely named file provided the empty starting state for the recorded run. The fixtures use synthetic binary values to test persistence. Encryption and authentication are scheduled for later checkpoints.

## Checkpoint 3 — Authenticated encryption and key handling

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14 and cryptography 49.0.0
- **Report sections:** 3.1.2 for the algorithm and key decision, 3.1.4 for local tests

The [sequence diagram](../diagrams/encryption.png) shows the planned service calls to the implemented cipher. The [redacted SQLite row](local/encrypted-record.txt) lists storage types, byte counts and envelope versions only. The [key management guide](../key-management.md) records the backup and recovery decision.

| Check | Observed result |
|---|---|
| Round trips | Empty bytes, UTF-8 text and binary data decrypted exactly. Separate credential fields survived reopening SQLite. |
| Fresh nonces | Repeating encryption with the same key, input and context produced distinct nonces and ciphertexts. |
| Authentication | Wrong keys, changed version, nonce, ciphertext or tag, truncated inputs and mismatched owners, record IDs or fields were rejected. |
| Startup | Uvicorn exited with status 1 in production with the path unset. The error reported that `CLOUDVAULT_KEY_PATH` was required. Local startup loaded a configured disposable key and cleared application state on shutdown. |
| Recovery | Replacing a disposable key prevented decryption. Loading its separate recovery copy restored the original fixture. |
| Regression | [Test output](local/encryption-tests.txt) records 41 passing tests with warnings treated as errors. Ruff lint, formatting and dependency checks passed. |

The Windows sandbox denied hard-link creation. The hard-link, ownership and POSIX permission checks used simulated file metadata. Verify the actual Linux service account and filesystem permissions during deployment. No real credentials or cloud resources were used.

## Checkpoint 4 — Account registration and sessions

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, argon2-cffi 25.1.0, Uvicorn and a disposable SQLite database migrated to revision `0001`
- **Report sections:** 3.1.1 for account operations, 3.1.2 for hash verification and session rotation, 3.1.4 for local results

The [authentication diagram](../diagrams/authentication.png) shows the request sequence. The [sanitised HTTP trace](local/auth-http.txt) records actual loopback requests through Uvicorn. The trace excludes credentials, hashes and cookie values.

| Check | Observed result |
|---|---|
| Registration | New and duplicate requests returned 202. One account remained. The original password still verified after an attempted duplicate with a different password. |
| Hash verification | Stored hashes identified Argon2id. Two accounts with identical passwords had different hashes, and both verified successfully. |
| Login | Unknown email and wrong password returned the same 401 response with no session cookie. Valid login returned only an ID and email. |
| Session lifecycle | The stored digest matched the SHA-256 digest of the cookie. A second login invalidated the first cookie. Logout returned 204, removed the session and rejected a replay with 401. |
| Isolation and expiry | Two clients resolved separate accounts. Logging out one left the other active. Expired sessions returned 401. |
| Regression | `python -m pytest -q -W error` passed all 53 tests. Ruff lint and formatting passed. The dependency check reported no broken requirements. |

The HTTPS cookie behaviour was checked with an in-process HTTPS request. The loopback demonstration used HTTP. TLS deployment, idle expiry, CSRF protection and login throttling remain future work.

## Checkpoint 5 — Session and request protection

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, Chromium and local Uvicorn with disposable SQLite data
- **Report sections:** 3.1.2 for security decisions and 3.1.4 for local tests

The [redacted security trace](local/session-security.txt) records actual Chromium requests and cookie attributes. The production response settings were tested separately with an in-process HTTPS request. This verifies response headers independently of the later TLS deployment.

| Negative test | Observed result |
|---|---|
| Missing, invalid or another browser’s CSRF token | 403. A pre-login token also failed after login. The refreshed token allowed logout. |
| Foreign origin, wrong scheme or port, missing origin and referrer, malformed referrer or cross-site request | 403. A same-origin referrer worked when the origin header was absent. |
| 15 minutes idle or eight hours since login | 401 at both boundaries. Activity within the idle window preserved the session without extending the absolute deadline. |
| Five failed logins from one address | Five 401 responses followed by 429. The simulated clock showed `Retry-After` decreasing from 60 to 1 second. Login succeeded when the window elapsed. A separate client address retained access. |
| Fictional sentinel password in malformed and failed login requests | The sentinel was absent from the response bodies and captured application logs. |
| Production response policy | The session cookie carried Secure, HttpOnly and SameSite=Strict. HSTS, no-store and the other security headers were present. |

The first boundary test exposed different clock sources for session creation and expiry. Initialising all timestamps from the same login time corrected the failure. The full suite passed **73 tests** with warnings treated as errors. Ruff lint, formatting and dependency checks passed. The local status page and Swagger UI also loaded in Chromium.

## Checkpoint 6 — Encrypted personal credentials

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, Uvicorn, a temporary key file and disposable SQLite data
- **Report sections:** 3.1.1 for the API, 3.1.2 for encryption and owner filtering, 3.1.4 for local tests

The [API examples](../api.md) show the request and response formats. The [redacted two-account trace](local/credential-access.txt) records the OpenAPI fields, loopback HTTP results and the SQLite inspection without showing the secret values.

| Check | Observed result |
|---|---|
| Creation and retrieval | Both accounts received 201 on creation and 200 for listing and detail. Each list contained exactly one personal record. No response included a password field. |
| Ownership | Cross-account requests returned 404 in both directions. A missing UUID returned the same error. A client-supplied owner ID was rejected. |
| Storage | Both records had separate binary metadata and password fields. None of the ten fictional credential values occurred in the SQLite file as plaintext. The test suite independently verified the two envelopes and exact password whitespace. |
| Request protection | Anonymous requests returned 401. Invalid CSRF tokens and untrusted origins returned 403. Invalid fields and page bounds returned 422. Missing encryption configuration returned 503 without inserting data. |
| Corruption | An unreadable password field did not affect metadata reads. Corrupt metadata returned a generic 500 with no partial records. |
| Regression | `python -m pytest -q -W error --tb=short` passed all 90 tests, including 17 new credential cases. Ruff lint, formatting and dependency checks passed. |

The initial credential tests exposed a teardown conflict between the fixture and the application lifespan. The fixture now supplies a disposable cipher and leaves cleanup to the lifespan. The rerun completed without teardown errors.

## Checkpoint 7 — Protected reveal, partial updates and deletion

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, Uvicorn, temporary key and disposable SQLite database
- **Report sections:** 3.1.1 for the API contract, 3.1.2 for the reveal sequence and 3.1.4 for local results

The [reveal sequence](../diagrams/encryption.png) shows the owner lookup and authentication branches. The [redacted HTTP trace](local/credential-lifecycle.txt) records the before-and-after checks with two accounts.

| Operation | Owner result | Foreign account result |
|---|---|---|
| Create | 201 with metadata | The service derives the owner from the session. A supplied owner ID returns 422. |
| List and detail | 200 with personal metadata | The list excludes other accounts. A foreign detail request returns 404. |
| Reveal | 200 with the exact saved password | 404 without plaintext |
| Partial update | 200 with the updated metadata | 404. The original record and password remained intact. |
| Delete | 204 with an empty body. Further reads returned 404. | 404. The owner's record remained available. |

The tests compared both encrypted fields before and after edits. A metadata-only edit retained the password envelope, and a password-only edit retained the metadata envelope. A mixed update cleared optional fields. Empty or invalid updates preserved the original record.

Altered authentication tags and swapped password envelopes produced a generic 500 with no plaintext. Missing sessions returned 401. Invalid CSRF tokens and foreign origins returned 403. Sensitive responses carried `Cache-Control: no-store`. Account B retained its record after account A deleted its own.

The full suite passed **105 tests**, including 15 new lifecycle cases. The 32 credential tests passed separately. Ruff lint, formatting and dependency checks passed.

## Checkpoint 8 — Search, categories and password tools

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, Uvicorn, zxcvbn 4.5.0 and disposable SQLite data
- **Report sections:** 3.1.1 for the endpoints, 3.1.2 for the search and generation algorithms, 3.1.4 for verification

The [redacted HTTP trace](local/search-password-tools.txt) records the two-account search results, generator checks and strength scores. The [API guide](../api.md) documents the limits and input formats.

| Check | Observed result |
|---|---|
| Combined filters and isolation | Each account found its own record by case-insensitive title and category. Searches for the other account's title and for password-only text returned no results. Each category list contained only the owner's category. |
| Search behaviour | Unicode case folding, category deduplication, empty results and pagination after filtering passed. Corrupt foreign metadata did not affect the owner's search. A reduced test limit verified 409 without partial results. |
| Generator properties | All 15 non-empty character-group combinations passed at lengths 8, 20 and 72. All 45 checks verified length, allowed characters and representation of every enabled group. |
| Strength analysis | The common word and repeated-character fixtures scored 0. The fictional passphrase scored 4. The response contained only the score and label. |
| Private inputs | Generated and submitted passwords were absent from captured logs. Strength input stayed in the POST body. Neither tool created a vault record. |
| Regression | The 53 credential and password-tool tests passed separately. The full suite passed **126 tests** with warnings treated as errors. Ruff lint, formatting and dependency checks passed. |

The first HTTP verification used a substring comparison that matched the word password in the endpoint name. Checking for an empty URL query and verifying the exact response fields resolved the false positive. The automated tests also checked a distinct fictional sentinel against the complete request URL and captured logs.

## Checkpoint 9 — Encrypted document uploads

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, Uvicorn, Pillow 13.0.0, pypdf 7.4.2, python-multipart 0.0.37 and disposable SQLite data
- **Report sections:** 3.1.1 for the document API, 3.1.2 for validation and storage, 3.1.4 for testing

The [redacted upload trace](local/document-upload.txt) records the live loopback requests and local object lengths. The test process decrypted the stored objects to compare the bytes. The download API is a later checkpoint.

| Check | Observed result |
|---|---|
| Valid fixtures | JPEG, PNG and PDF returned 201. Separate tests accepted both JPEG extensions. |
| File and request size | A PDF padded with trailing whitespace to exactly 5,242,880 bytes returned 201. One extra byte returned 413. A streamed request without a content length also returned 413 when the multipart bound was exceeded. |
| Malformed input | Empty files, unsupported formats, invalid names, mismatched types, truncated images, malformed PDFs, excessive pages and oversized image dimensions returned 422. Invalid uploads left no record. |
| Local encryption | Each object used a UUID name and contained 29 bytes of envelope overhead. Decryption reproduced the original bytes. Metadata and content had distinct nonces. The memory-only test detected no multipart rollover to disk. |
| Ownership and failure handling | Each account listed two personal documents only. An interrupted write removed the partial file, returned 503 and left a hidden pending row. Damaged metadata returned a generic 500. |
| Regression | All 33 document tests passed. The complete suite passed **159 tests** with warnings treated as errors. Ruff lint, formatting and dependency checks passed. |

## Checkpoint 10 — Document download, deletion and recovery

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, loopback Uvicorn, temporary key and disposable SQLite and object storage
- **Report sections:** 3.1.1 for API behaviour, 3.1.2 for the [document sequence](../diagrams/documents.png), 3.1.4 for local testing and 3.3 for the [recovery procedure](../management.md)

The [redacted HTTP and recovery trace](local/document-recovery.txt) records actual downloads and command-line results. The test process compared bytes directly and independently compared SHA-256 digests.

| Fixture | Original bytes | Download bytes | Integrity |
|---|---:|---:|---|
| PNG | 157 | 157 | Exact match |
| JPEG | 677 | 677 | Exact match |
| PDF | 431 | 431 | Exact match |

| Check | Observed result |
|---|---|
| Access | Foreign download and deletion returned 404. The owner could still download the original bytes. A separate test confirmed foreign requests never reached storage. |
| Response headers | Downloads used attachment disposition, the expected media type and no-store. A Unicode filename survived encoding. |
| Damage | Modified tags, truncated and extended envelopes returned 500 without an attachment. A missing object returned 503. |
| Upload retry | Simulated object-write and database-publication failures returned 503 with a hidden pending row. Retrying with the same key produced one ready record and one object. Changed bytes with the same key returned 409. |
| Deletion retry | Storage failure and database failure after object removal both left a hidden pending deletion. Retrying removed the matching row and object. A later download returned 404. |
| Offline recovery | The dry run preserved three pending rows and two objects. Applying recovery published the verified upload, cleared the missing upload and completed deletion. A second apply found zero pending operations. A separate test kept damaged data pending and reported a nonzero exit status. |
| Regression | The complete suite passed **173 tests**, including 47 document cases. Ruff lint, formatting and dependency checks passed. |

## Checkpoint 11 — Private S3 adapter and scoped IAM

- **Date:** 28 December 2026
- **Environment:** Windows, Python 3.12.14, boto3 and Botocore 1.45.8, disposable SQLite data and fictional SDK credentials
- **Report sections:** 3.1.2 for the [data flow](../diagrams/s3-flow.png), 3.1.4 for the [SDK tests](local/s3-stub-tests.txt) and 3.2 for the [permission matrix and bucket checklist](../s3.md)

| Check | Observed result |
|---|---|
| Storage contract | Both adapters passed exclusive creation, bounded reads, decryption and repeatable deletion. Stubber checked the configured bucket, opaque prefix, binary media type, SSE-S3 and conditional write parameters. |
| Document API | The captured upload body decrypted to the original fixture. The owner downloaded it byte-for-byte. Foreign download and deletion returned 404 without SDK calls. |
| Denials and retries | Stubbed access denials produced generic storage failures. Upload and deletion retries completed without duplication. A 412 retry rejected damaged ciphertext before accepting a verified object. |
| Recovery | An ambiguous 403 left the pending row intact. A missing bucket remained an error. An explicit missing key was distinguished from both cases. |
| Configuration | The production storage path selected S3 with HTTPS and no explicit credentials. Missing or malformed settings blocked startup. The Windows test substituted a disposable cipher to isolate storage selection. |
| Policy checks | Local tests checked the exact role actions, resource scope and TLS conditions. The bucket policy contained only a deny statement for insecure transport. |
| Regression | All 16 storage tests passed. The full suite passed **189 tests** with warnings treated as errors. Ruff lint, formatting and dependency checks passed. |

The first test fixture treated the boto3 client as a context manager. Using explicit client closure resolved the setup error. All AWS calls were stubbed. The tests establish request behaviour and policy structure. Live enforcement and the bucket configuration remain to be demonstrated.

## Checkpoint 12 — Browser account access and vault navigation

On 28 December 2026, Playwright drove Chromium 147.0.7727.15 against local Uvicorn on Windows. The test used a disposable migrated SQLite database, a temporary vault key and synthetic records. The [requirements matrix](../requirements.md) maps this work to F02 and F08. Use the screens for report section 3.1.3 and the network trace and test outcomes for 3.1.4.

| Evidence | Observation |
|---|---|
| [Desktop sign-in](local/login-desktop.png) and [mobile registration](local/register-mobile.png) | The blank forms show labelled fields, account navigation and the registration password requirements. |
| [Desktop credentials](local/vault-desktop.png) and [mobile documents](local/vault-mobile.png) | The selected section, fictional account and sign-out control are visible. The lists show a sample title and filename. |
| [Sanitised network trace](local/account-network.txt) | Each account POST followed a fresh CSRF request and carried the header. The trace records methods, paths, status codes and header presence only. |

### Browser tests

- A short registration password failed browser validation. Valid registration returned 202. A wrong password returned 401, displayed a generic error and cleared the field. Successful login returned 200. The sixth failed attempt within the test window displayed the rate-limit message.
- The test seeded a credential and PNG through the API. Reloading and switching sections showed the correct records. A second account saw empty lists in both sections.
- Setting the disposable session expiry to zero caused the next account check to return 401. The client prompted for sign-in and restored access after login. Logout returned 204. Browser Back and direct vault access both required a fresh login.
- Simulated 503 responses for logout and document listing showed safe messages without the injected server details. Retrying logout succeeded.
- Local and session storage stayed empty at the checkpoints inspected. The session cookie was HttpOnly and SameSite Strict. JavaScript could read no cookies. Chromium reported no page errors.

### Accessibility checklist

- [x] Email and password fields were reachable by their accessible labels. The registration hint is linked to the password field.
- [x] Tab moved through the form and vault links with a visible focus outline. Enter submitted registration and opened Documents.
- [x] The active navigation link uses `aria-current`. The templates provide status and alert regions for feedback.
- [x] Layout checks passed at 1280 × 800, 390 × 844 and 320 × 640 without horizontal overflow.

The first screenshots showed a stray indicator inherited from the service-status page. Renaming the vault notice removed it. The screenshots above are from the retest. The full suite passed **194 tests** with warnings treated as errors, including five new checks for page routes, local assets, security headers and section validation.

## Checkpoint 13 — Credential management

On 28 December 2026, Playwright drove Chromium 147.0.7727.15 against local Uvicorn with a disposable SQLite database and key. The [requirements matrix](../requirements.md) links these checks to F03–F06 and F08. The screenshots support report section 3.1.3 and the interaction examples and test results support section 3.1.4.

1. [Desktop editor](local/credential-generator-desktop.png) shows a masked 24-character generated password and strength estimate.
2. [Desktop results](local/credential-list-desktop.png) show the saved credential with its password masked.
3. [Mobile search](local/credential-search-mobile.png) combines a case-insensitive query with a category filter.
4. [Mobile deletion](local/credential-delete-mobile.png) identifies the record and offers cancellation before the irreversible action.

### Selected client and API interactions

The [list client](../../app/static/credentials.js) and [editor](../../app/static/credential-dialogs.js) use the shared API client. The examples below omit passwords, identifiers, cookies and token values. Every write carried a CSRF header.

| Action | Request | Observed response |
|---|---|---|
| Generate | `POST /api/v1/passwords/generate` with length 24 and symbols disabled | 200 with a password matching the selected groups |
| Estimate strength | `POST /api/v1/passwords/strength` | 200 with a score and label |
| Save | `POST /api/v1/credentials` | 201 with metadata |
| Search | `POST /api/v1/credentials/search` with `{"query":"EXAMPLE.COM","category":"Work","limit":51,"offset":0}` | 200 with the matching record |
| Reveal | `POST /api/v1/credentials/{id}/reveal` | 200 on demand, then 401 in the expired-session test |
| Edit | `PATCH /api/v1/credentials/{id}` with `{"title":"Example Mail updated","url":null}` | 200 with the updated metadata |
| Confirm deletion | `DELETE /api/v1/credentials/{id}` | 204 and an empty list after refresh |

### Browser results

- The complete create, search, reveal, copy, edit and delete sequence passed at 1280 × 800 and 390 × 844. The edit preserved the original password. Cancelling deletion retained the record and the confirmation initially focused Cancel.
- A denied clipboard write displayed a failure message. With permission granted, the test compared the copied value to the generated password and cleared the test clipboard.
- Hide and navigation to Documents followed by Back restored masking. Advancing the browser clock by 30 seconds and simulating a hidden tab each cleared the displayed value. An expired session redirected to sign-in.
- A 51-record fixture produced two pages. A combined query and category returned one matching record. A missing term returned an empty state.
- At 320 × 640, HTML-like titles, usernames and categories appeared as literal text. The test found no injected elements or horizontal overflow. Escape cleared the editor password. Browser storage stayed empty and the final run reported no JavaScript errors.

The first sign-out check exposed a Clear button ID that shadowed the form reset method. Renaming it restored sign-out. The retest also confirmed that single-page results hide pagination and that Documents loads independently of the editor. The checkpoint 12 browser flow passed again. The full suite passed **195 tests** with warnings treated as errors, including a new check for credential controls and assets.

## Checkpoint 14 — Document management

On 28 December 2026, Playwright drove Chromium 147.0.7727.15 against local Uvicorn with a disposable SQLite database, key and document directory. The [requirements matrix](../requirements.md) links these checks to F07, F08 and S03. Use the screenshots for report section 3.1.3 and the [sanitised network trace](local/document-network.txt) and test results for section 3.1.4.

| Evidence | Observation |
|---|---|
| [Desktop validation](local/document-validation-desktop.png) | A seven-byte file named as a PNG returned 422. The browser displayed a correction message and disabled Upload until a new file was selected. |
| [Desktop list](local/documents-desktop.png) | Reloading showed three saved documents with their filenames, types, sizes and actions. |
| [Mobile list](local/documents-mobile.png) and [file selection](local/document-selection-mobile.png) | The controls fit the narrow viewport. Selecting a JPEG displayed its type and size and enabled Upload. |
| [Mobile confirmation](local/document-delete-mobile.png) | The dialog identified the selected filename and initially focused Cancel. |

### Local browser results

The desktop and mobile tests generated two images and a one-page PDF. For each file the test compared the actual saved browser download with the original buffer and checked the suggested filename.

| Format | Source bytes | Desktop and mobile result |
|---|---:|---|
| JPEG | 653 | Identical bytes and filename |
| PNG | 123 | Identical bytes and filename |
| PDF | 431 | Identical bytes and filename |

- The browser rejected an empty file, a 5,242,881-byte file and a mismatched extension and type. After the server rejected the malformed PNG, selecting a valid file allowed upload.
- During upload the form displayed Uploading and disabled both controls. Playwright withheld a successful 201 response. Retrying used the same key and produced one list entry. A new selection used a new key.
- A second account saw an empty list and a cleared file input. A direct request for the first account's download returned 404. Signing back in restored the owner's list.
- A simulated 503 displayed a safe error and the next download succeeded. Expiring the session before download returned 401 and redirected to sign-in.
- Cancelling deletion preserved the file. Confirming returned 204. After removing all three files, the local object directory was empty and the list stayed empty after reload.
- The workflows passed at 1280 × 800 and 390 × 844. A 120-character filename fit at 320 × 640 without horizontal overflow. Browser storage remained empty and Chromium reported no page errors.

The account and credential browser checks passed again with the shared pagination and confirmation controls. The full suite passed **196 tests** with warnings treated as errors, including a new check for document controls and local assets.

## Checkpoint 15 — Local end-to-end verification

On 28 December 2026, a fresh local clone of `f339e6f` received the staged checkpoint 15 files through `git checkout-index`. The test used a new Python 3.12.14 environment on Windows, the hashed Python lockfile and a clean npm install from the browser lockfile. AWS metadata lookup was disabled and the test used empty AWS configuration and credentials paths. The temporary clone was removed after verification.

| Check | Result | Requirements |
|---|---|---|
| Python regression suite | **200 passed** in 39.37 seconds with warnings treated as errors. Four new tests cover ownership, session separation and schema disclosure. | S01–S04, O02 |
| Code and dependency checks | Ruff lint passed, all 44 Python files passed formatting and pip found no broken requirements. Git excluded the sample key, database, environment, AWS credentials, browser dependencies and raw log paths. | S04, O02 |
| [Chromium workflow](../../tests/browser/workflow.cjs) | Playwright 1.62.1 and Chromium 151.0.7922.34 completed both 1280 × 844 and 390 × 844 journeys. | F01–F08 |
| [Two-account API regression](../../tests/test_workflows.py) | Each user saw only their records in lists, categories and search. All six foreign record operations returned 404 in both directions. The owner retained access to the original credential and document. A foreign CSRF token returned 403. Logout revoked only the selected session. | F03–F05, F07, S02 |
| [Browser runner](../../tests/browser/run.py) | The runner verified that access logs omitted the synthetic password, search text and filename markers. The object directory was empty after deletion. The runner removed its temporary key, database and fixtures. | S04, O02 |

The browser opened the health page and local API documentation, registered and signed in, generated and edited a credential, searched and revealed it, then checked masking after navigation. A malformed PNG was rejected. JPEG, PNG and PDF downloads matched the source files byte for byte. A second user saw empty lists. The owner returned, cancelled and then confirmed deletion, signed out and was redirected on a protected request.

The full suite also exercised [session expiry and CSRF](../../tests/test_session_security.py), [ciphertext tampering](../../tests/test_encryption.py), [upload limits and recovery](../../tests/test_documents.py) and [stubbed storage failures](../../tests/test_storage.py). These results support report sections 3.1.1–3.1.4. Live AWS checks for S05 and O01 remain scheduled.

### Disclosure review and fixes

The first targeted run passed two tests and failed two. The optional update password's `writeOnly` marker was inside the string branch of `anyOf`. The test now checks that branch. The production application disabled OpenAPI but retained the default documentation URL setting. The configuration now explicitly disables all three URLs. Direct requests for the schema, Swagger UI, its OAuth redirect and ReDoc returned 404 in the production profile. The homepage omitted the documentation link. The local schema exposed the intended API models and omitted stored hashes, token digests, ciphertext fields and key configuration.

### Dependency review

The initial Python audit reported two distinct advisories. Updating `cryptography` from 49.0.0 to 50.0.2 cleared PYSEC-2026-3552. CloudVault uses AES-GCM rather than the affected PKCS#7 decryption functions. [Python Packaging Advisory Database](https://github.com/pypa/advisory-database/blob/main/vulns/cryptography/PYSEC-2026-3552.yaml)

The second lockfile audit reported **one remaining finding** for Pillow 13.0.0, CVE-2026-137940. The maintainer lists 13.1.0 as patched. The Python 3.12 package index offered 13.0.0 as its latest release during this check. The [upload validator](../../app/services/file_validation.py) restricts image decoding to JPEG and PNG and does not call the affected ImageMath operators. This limits exposure in the current application. Recheck availability and rerun the suite before deployment. [Pillow advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)

`npm audit` reported zero vulnerabilities for the browser test packages. The [GitHub Actions workflow](../../.github/workflows/verify.yml) is ready for the approved push. Hosted CI results are pending.
