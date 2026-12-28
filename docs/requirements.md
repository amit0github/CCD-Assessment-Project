# CloudVault requirements and assessment mapping

The project targets an original browser client and REST service for a personal vault. The client and service run on one origin. The user controls their own records. The service authenticates the account and authorises each operation. Use fictional credentials and sample documents throughout testing.

## Functional requirements

The checkpoint numbers identify when each requirement is scheduled. The current implementation covers the foundation, account API, session controls, credential lifecycle, private search, categories, password tools and encrypted document storage. The S3 adapter has passed stub tests. Checkpoints 12 and 13 cover browser account access, vault navigation and credential controls. Document controls follow in checkpoint 14. Live cloud verification is scheduled separately.

| ID | Requirement | Acceptance check | Checkpoints |
|---|---|---|---|
| F01 | Show API availability and document the public health contract. | The browser requests `GET /health`, displays HTTP 200 and offers a retry. Local OpenAPI lists the endpoint. | 1 |
| F02 | Register, sign in, sign out and identify the active account. | A valid login creates a session. Logout invalidates it. Expired sessions require a new login. | 2, 4–5, 12 |
| F03 | Create, view, edit and delete personal credentials. | The owner can complete the lifecycle. A second account cannot read or change the record. | 3, 6–7, 13 |
| F04 | Reveal or copy an individual saved password on demand. | List and detail responses omit the password. A deliberate action retrieves it. The UI masks it again on navigation. | 7, 13 |
| F05 | Search and categorise vault entries. | Search and category filters return only the current user’s matching records. | 8, 13 |
| F06 | Generate passwords and estimate strength. | Generated values match requested constraints. Strength feedback is local and identified as an estimate. | 8, 13 |
| F07 | Upload, list, download and delete private JPEG, PNG and PDF documents. | Valid files round-trip byte-for-byte. Invalid files are rejected. Deletion removes the stored object. | 9–11, 14, 18 |
| F08 | Support desktop and mobile browsers. | Forms, feedback and navigation remain usable at both widths and by keyboard. | 1, 12–15 |

## Security and operational requirements

| ID | Requirement | Acceptance check | Checkpoints |
|---|---|---|---|
| S01 | Hash account passwords with Argon2id and encrypt recoverable data with authenticated encryption. | Stored records contain no plaintext secrets. Wrong keys, changed ciphertext and swapped record identities fail safely. | 3–4, 6–7, 9–10 |
| S02 | Enforce ownership, session expiry, secure cookies, CSRF checks and login limits. | Anonymous requests fail. Cross-account requests return a consistent 404. Invalid tokens, expired sessions and repeated failed logins are handled safely. | 4–7, 10, 15, 18 |
| S03 | Validate uploads and enforce the proposed 5 MiB limit. | Reject empty, malformed, mismatched or oversized files. Deliver valid files as attachments. | 9–10, 14–15 |
| S04 | Keep secrets, local databases and raw evidence out of Git and sensitive values out of logs. | Check ignored paths, staged contents and logs using synthetic test values. | 1, 3, 5, 15–20 |
| S05 | Use HTTPS and private S3 storage with a scoped EC2 role. | A trusted certificate protects the deployed client. Anonymous S3 access fails. Object keys contain no original filenames. | 11, 16–18 |
| O01 | Deploy, test and manage the service on AWS. | The browser completes the live workflow. Data survives a restart. Monitoring, recovery and costs are documented. | 16–19 |
| O02 | Make the project reproducible. | A clean checkout installs the locked dependencies, passes the test suite and follows the documented setup. | 1, 15–16, 20 |

## Coursework rubric

| Criterion | Weight | Requirements and evidence | Report sections |
|---|---:|---|---|
| Critical evaluation | 40% | Compare provider costs, SLAs, service models and operational responsibilities. Assess the trade-offs behind O01 and S05. | 2.1–2.5 |
| Service and client development | 15% | F01–F08, S01–S04 and O02. Use the original UML diagram, API contracts, code excerpts and local test outcomes. | 3.1.1–3.1.4 |
| Deployment and management | 15% | S05 and O01. Record configuration steps, monitoring, recovery and remaining costs. | 3.2–3.3 |
| Demonstration | 20% | F02–F07, S02, S05 and O01. Show two accounts, live API calls, persistence, private storage and deletion. | 3.2 |
| Academic writing | 10% | Third-person report, consistent formatting, Harvard citations and 20+ relevant sources for the distinction target. | 1–5 |

The practical experience report targets 3,500 words within the handbook’s 3,000–4,000 range. The coursework assesses LO2 and LO4. Confirm the applicable submission window and demonstration format with the tutor.
