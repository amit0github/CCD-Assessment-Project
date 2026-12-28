# CloudVault architecture decisions

## Current local service

The browser loads a Jinja2 page from FastAPI and requests `GET /health` using a same-origin JavaScript fetch. Uvicorn listens on loopback during development. The page checks the HTTP status and JSON body, reports a failure after five seconds or an invalid response, and allows a retry. The status endpoint exposes no host details, credentials or configuration.

The local documentation uses FastAPI’s generated OpenAPI schema and locally served Swagger UI assets through [fastapi-offline](https://pypi.org/project/fastapi-offline/). This keeps the documentation usable when external CDNs are unavailable. The production profile hides the schema and interactive documentation.

## Local database and ownership

The [entity relationship diagram](diagrams/vault-schema.png) and [editable source](diagrams/vault-schema.puml) describe revision `0001`. Each user can own multiple sessions, credentials and documents. Every child record has exactly one owner. The connection factory enables SQLite foreign keys on every connection, sets a five-second busy timeout and explicitly starts transactions so migration changes can roll back together.

Records use random UUIDs. Account emails are unique under SQLite’s ASCII case-insensitive comparison. Session token digests are unique. Timestamps use UTC Unix seconds. Deleting a user with dependent records is restricted to avoid silently losing the information needed to clean up stored documents.

Credential metadata and passwords have separate binary columns. Documents have binary metadata and a state of `pending_upload`, `ready` or `pending_delete`. The document UUID can identify the future S3 object without exposing the original filename. The schema defines storage for encrypted bytes. Commit 3 implements encryption, and later service code must enforce owner checks on every request.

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

The [use-case diagram](diagrams/use-cases.png) shows the proposed service boundary. Its [PlantUML source](diagrams/use-cases.puml) is editable. The browser health check is the implemented use case at this checkpoint.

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
