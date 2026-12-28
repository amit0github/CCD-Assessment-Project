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
