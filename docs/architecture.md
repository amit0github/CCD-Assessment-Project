# CloudVault architecture decisions

## Current local service

The browser loads a Jinja2 page from FastAPI and requests `GET /health` using a same-origin JavaScript fetch. Uvicorn listens on loopback during development. The page checks the HTTP status and JSON body, reports a failure after five seconds or an invalid response, and allows a retry. The status endpoint exposes no host details, credentials or configuration.

The local documentation uses FastAPI’s generated OpenAPI schema and locally served Swagger UI assets through [fastapi-offline](https://pypi.org/project/fastapi-offline/). This keeps the documentation usable when external CDNs are unavailable. The production profile hides the schema and interactive documentation.

## Local database and ownership

The [entity relationship diagram](diagrams/vault-schema.png) and [editable source](diagrams/vault-schema.puml) describe revision `0001`. Each user can own multiple sessions, credentials and documents. Every child record has exactly one owner. The connection factory enables SQLite foreign keys on every connection, sets a five-second busy timeout and explicitly starts transactions so migration changes can roll back together.

Records use random UUIDs. Account emails are unique under SQLite’s ASCII case-insensitive comparison. Session token digests are unique. Timestamps use UTC Unix seconds. Deleting a user with dependent records is restricted to avoid silently losing the information needed to clean up stored documents.

Credential metadata and passwords have separate binary columns. Documents have binary metadata and a state of `pending_upload`, `ready` or `pending_delete`. The document UUID can identify the future S3 object without exposing the original filename.

## Authenticated encryption

The [encryption sequence](diagrams/encryption.png) and [editable source](diagrams/encryption.puml) show how the credential service encrypts data and handles protected reveal. The service allocates the record UUID before encryption. It obtains the owner UUID from the authenticated session and uses the expected field type from the service operation.

Version 1 stores a one-byte version, a fresh 12-byte random nonce, ciphertext and a 16-byte authentication tag. The [AES-GCM implementation](https://cryptography.io/en/latest/hazmat/primitives/aead/) authenticates the version, both fixed-width UUIDs and the field type as additional data. The service must supply that context independently when decrypting. This prevents a stored password from being moved to another owner, record or field and still decrypting successfully. The cipher only returns plaintext after authentication succeeds.

The four field types cover credential metadata, credential passwords, document metadata and document content. Each encryption adds 29 bytes. The version identifies the format. The [key management guide](key-management.md) describes the separate recovery process.

## Personal credential access

The [credential API](api.md) validates metadata separately from the password. It serialises the title, username, URL and category as JSON, encrypts that payload and the password with separate nonces, and commits both envelopes together. A missing key blocks the operation before storage.

List and detail queries constrain the owner in SQL before decryption. The detail query also matches the record UUID. A foreign UUID and an absent UUID produce the same 404. SQLAlchemy defers the password column and blocks accidental lazy loading. The response schema contains only metadata, the record ID and the creation time. A corrupt metadata envelope fails the whole request without returning a partial list.

Reveal requires an explicit POST with a valid session, origin and CSRF token. The service selects the encrypted password only when both owner and record IDs match. A failed authentication tag returns a generic error without plaintext. The response uses `Cache-Control: no-store`.

Partial updates merge only supplied fields and re-encrypt the affected envelope with a fresh nonce. Changing metadata preserves the encrypted password. Changing only the password preserves the encrypted metadata. The update and deletion statements both match the owner and record IDs. Deletion requires no decryption and can remove a corrupted record.

## Private search and password tools

Search and category discovery reuse the owner-filtered query and defer the password column. The service retrieves at most 1,001 records to detect whether the vault exceeds the 1,000-record search limit. It decrypts eligible metadata in memory, applies Unicode case folding, filters, then paginates. This avoids storing a plaintext search index. The cost grows with the owner's vault size, so a larger vault requires a different search design.

The generator uses [Python secrets](https://docs.python.org/3/library/secrets.html) to sample from the enabled character groups. It discards candidates that omit a required group. This gives each valid string of a given length the same probability. A minimum of eight characters accommodates all four groups. The default length is 20.

The local [zxcvbn estimator](https://pypi.org/project/zxcvbn/) identifies common words, sequences and repetitions to estimate guessability. It returns more detail internally, including the original password, so CloudVault sends only a score and a fixed label. The 72-character analysis limit follows the Python package's performance guidance. The generator uses the same maximum so every generated value can be analysed. The estimate depends on the available dictionaries and patterns. It cannot establish whether a password has been reused, disclosed or compromised. [Estimator design](https://github.com/dropbox/zxcvbn)

## Document lifecycle and local storage

The upload route checks the session, origin and CSRF token before it parses the body. It checks the declared size and counts streamed bytes, including requests without a content length. The multipart parser accepts one file and keeps the bounded request in memory. The application validates the extension, declared media type, signature and parsed structure before allocating a record. Structural checks do not establish that a document is malware-free. [OWASP file upload guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html) · [Pillow image verification](https://pillow.readthedocs.io/en/stable/reference/Image.html) · [pypdf strict parsing](https://pypdf.readthedocs.io/en/stable/user/robustness.html)

The filename, media type, source length and SHA-256 digest form an encrypted metadata envelope in SQLite. The digest distinguishes same-length uploads on retry. Earlier records without a digest still use authenticated encryption and length checks. The file bytes use a separate envelope and nonce. Both bind the owner UUID, document UUID, field type and version. The local object name is the UUID in hexadecimal. Exclusive file creation protects an existing object, and the adapter flushes the ciphertext before publishing the record.

The database records `pending_upload` before the storage write. The service changes it to `ready` only after the write succeeds. Failed validation inserts no row. An interrupted write leaves an invisible pending record for future reconciliation. Listings select only ready rows belonging to the authenticated account and decrypt only metadata.

The local and S3 adapters share a storage contract for exclusive writes, bounded reads and repeatable deletes. Production requires explicit bucket and region settings and uses S3 exclusively. The [S3 data flow](diagrams/s3-flow.png) shows encryption before the SDK call. The [permission matrix](s3.md) explains why the instance role needs only three object actions. The storage contract is verified with stubs. Live AWS verification belongs to checkpoint 18.

The [document sequence](diagrams/documents.png) shows the storage transitions. A client-supplied retry key produces a stable UUID within the owner's account. SQLite reserves the ID with a conflict-safe insert. A repeated request compares encrypted metadata after authentication and can reuse a verified object. The server returns the existing record when an identical request has already succeeded.

Download selects a ready row by owner and ID before accessing storage. The service bounds the read to the expected envelope size plus one byte, verifies the full authentication tag and checks the digest before sending any file bytes. The response uses an attachment with a UTF-8 filename and `Cache-Control: no-store`. [HTTP Content-Disposition](https://www.rfc-editor.org/rfc/rfc6266.html)

Deletion commits `pending_delete` before removing the object. The row is hidden immediately. Removing an absent object is safe, so a retry can finish the database deletion even after storage removal succeeded. The [offline recovery guide](management.md) covers interrupted operations.

## Account authentication and sessions

The [authentication sequence](diagrams/authentication.png) and [editable source](diagrams/authentication.puml) show registration, login, current-account lookup and logout. Registration validates and casefolds the email and inserts the account in one transaction. SQLite ignores a duplicate email without replacing the password. Both outcomes return the same 202 response. Passwords are hashed with Argon2id using a fresh salt, 19 MiB of memory, two iterations and parallelism of one. These settings follow the [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html).

Login releases the read transaction before verifying the password. An unknown email triggers verification against a dummy hash to keep the work comparable. Both failure cases return the same 401 response. Successful login replaces the presented session in a single transaction. The browser receives a random token generated from 32 bytes. SQLite stores its SHA-256 digest, owner and expiry. Other browsers retain independent sessions.

The cookie uses HttpOnly and SameSite=Strict, with Secure on HTTPS and in production. The server checks the eight-hour absolute expiry and a 15-minute idle window in the same database update that records activity. A successful request refreshes the idle window only. Logout deletes the matching session and clears the cookie. Account responses expose only the UUID and email. [OWASP session management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)

## Request protection

Account and credential writes require an exact trusted origin. The server checks `Origin` first and uses the origin of `Referer` if the first header is absent. It rejects missing or foreign origins and cross-site requests. Production requires a configured HTTPS origin so the public address is independent of the reverse proxy's internal address.

The CSRF endpoint returns an HMAC-SHA256 token derived from the current HttpOnly session cookie. Before login it uses a separate random pre-login cookie with a ten-minute lifetime. The client sends the proof in `X-CSRF-Token`. The server compares it in constant time. Login rotates the session and clears the pre-login cookie. Clients must refresh the token after each login or logout. [OWASP CSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)

The login limiter reserves capacity before password verification and releases successful attempts. Five failed attempts within 60 seconds from one client IP trigger a 429 response with `Retry-After` on the next attempt. The counters are local to one process and reset on restart. Shared IP addresses can share a limit. The planned EC2 configuration uses one worker and must trust forwarding headers only from its own proxy. [OWASP authentication guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)

API responses use `Cache-Control: no-store`. The application also sets a content security policy, frame and content-type protections, a referrer policy and restrictions on camera, microphone and geolocation. Production adds HSTS. The local Swagger page alone permits inline scripts and styles for its bootstrap. Validation errors return a generic message without the submitted fields. [OWASP HTTP headers guidance](https://cheatsheetseries.owasp.org/cheatsheets/HTTP_Headers_Cheat_Sheet.html)

## Browser account and vault screens

FastAPI renders the account forms and vault shell with Jinja2. The same-origin JavaScript client requests a fresh CSRF token before each write, sends it in the request header and relies on the browser to send the HttpOnly cookies. The account forms clear the password after submission. The client keeps tokens and vault data out of Web Storage and uses fixed messages for errors.

The vault checks the session through `GET /api/v1/auth/me` before displaying the account and requesting the selected list. The API scopes the results to the current owner. The client renders titles and filenames as text. A 401 on a protected request clears the view and returns the user to sign-in. A failed login stays on the form. Sign-out requires a successful logout response before the client confirms it.

The account and vault pages use `Cache-Control: no-store`. Leaving the vault clears the rendered records. Restoring a page from the browser’s back-forward cache triggers a fresh load. The [browser evidence](evidence/index.md#checkpoint-12--browser-account-access-and-vault-navigation) records the local checks.

### Credential controls

Both vault lists request 51 records and display 50 per page. The extra result determines whether to offer a next page. Ordinary browsing uses GET. Searching sends the query and category in a POST body to keep them out of URLs. Category choices come from the owner's records. Saving or deleting a credential refreshes the categories and returns to the first unfiltered page.

The editor compares metadata with the original record and sends only changed fields on PATCH. Clearing an optional value sends null. An empty password field preserves the saved password. Generation uses the password API. A 350 ms delay groups typing before the strength request, and a revision counter discards outdated responses.

The client renders metadata through text nodes. Reveal retrieves one password on demand and enables the clipboard action. A new reveal masks the previous value. Navigation, a hidden tab or a 30-second timeout clears the displayed password. The client discards late responses after masking. The system clipboard has its own lifetime. The [browser checks](evidence/index.md#checkpoint-13--credential-management) cover these interactions.

### Document controls

The browser checks the selected file's size, extension and media type before sending it. The server validates the actual content. The client sends a single file as multipart form data and lets the browser set the boundary. It disables selection and submission while uploading. A UUIDv4 retry key stays in memory for that selection until success, a new selection or navigation. Retrying after a lost response can recover the completed upload without creating a duplicate.

The download uses the same authenticated request handling as the vault lists. The client checks the returned size and media type against the listing, starts a named download and revokes the temporary object URL. Leaving the view clears the selection and cancels pending downloads. Both lists use a confirmation dialog that initially focuses Cancel and displays the item name as text. The [document evidence](evidence/index.md#checkpoint-14--document-management) records the local checks.

## Proposed deployment

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| N[Nginx on EC2]
    N -->|Loopback| A[FastAPI and Uvicorn]
    A --> D[(SQLite on encrypted EBS)]
    A --> K[Restricted key file]
    A -->|EC2 role and encrypted bytes| S[(Private S3)]
    E[EC2 instance] --> M[CloudWatch metrics]
```

| Decision | Reason and trade-off |
|---|---|
| Same-origin browser client | Jinja2, CSS and JavaScript keep deployment simple and allow the client to call the service directly. Cookie sessions still require CSRF controls. |
| EC2 IaaS | One Ubuntu VM gives direct control of the reverse proxy, TLS, service process and persistent volume. The operator must patch, back up and recover the instance. Elastic Beanstalk would manage more of the deployment lifecycle, but instance replacement would require a durable plan for the database and key. |
| SQLite on encrypted EBS | Use one schema locally and on the single VM. Short transactions suit a small testbed. Concurrent writes and availability are limited. Private PostgreSQL on RDS is a candidate if the service needs multiple instances. |
| Private S3 | Store encrypted document bytes under opaque keys. The application checks ownership before retrieving and decrypting content. An EC2 role supplies temporary access to the required object prefix. |
| Server-side encryption | Argon2id hashes account passwords. AES-256-GCM protects recoverable vault data. The service can decrypt it, so compromise of the VM or master key could expose all users. Keep the key separate from the database and rehearse recovery with fictional data. |
| HTTPS and monitoring | Use Nginx with a trusted certificate and renewal checks. Keep Uvicorn private. Use CloudWatch instance metrics and sanitised service logs to investigate failures. |

The [use-case diagram](diagrams/use-cases.png) shows the proposed service boundary. Its [PlantUML source](diagrams/use-cases.puml) is editable. The browser supports the health check, account access, vault navigation, credential management and document management.

## Provider comparison criteria

Use the same workload for all three estimates. Record the date, currency, region, operating system, CPU, memory, storage, request volume and outbound data. Compare a 24-hour demonstration with 730 hours of continuous operation. Show list prices separately from any account credits.

| Comparison | AWS | Microsoft Azure | Google Cloud |
|---|---|---|---|
| Virtual machine | EC2 | Azure Virtual Machines | Compute Engine |
| Persistent disk | EBS | Managed Disks | Persistent Disk |
| Private object storage | S3 | Blob Storage | Cloud Storage |
| Monitoring | CloudWatch | Azure Monitor | Cloud Monitoring |
| Pricing source | [AWS calculator](https://calculator.aws/) | [Azure calculator](https://azure.microsoft.com/en-us/pricing/calculator/) | [Google Cloud calculator](https://cloud.google.com/products/calculator) |

Compare the cost of compute, public IPv4, volumes, backups, requests, data transfer and monitoring. Check region availability, account eligibility, administrator responsibilities, recovery options and the SLA conditions for a single VM. Record observed latency and costs only after measurement. The recommended AWS deployment remains subject to the account, spending limit and availability window.
