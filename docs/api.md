# CloudVault credential API

Run the database migration and configure a disposable key outside the repository before testing with fictional data. See the [local setup](../README.md) and [key management guide](key-management.md). Open [Swagger UI](http://127.0.0.1:8000/docs) or the [OpenAPI schema](http://127.0.0.1:8000/openapi.json) while the local service is running.

## Authentication and request protection

Use a signed-in browser session. Obtain a new token from `GET /api/v1/auth/csrf` after login. For the POST request, send it in `X-CSRF-Token` with the session cookie and an exact trusted origin. A same-origin browser sends the cookie and origin automatically. API responses use `Cache-Control: no-store`.

## Create a credential

`POST /api/v1/credentials` accepts a JSON body. The following OpenAPI-compatible example uses only fictional values.

```json
{
  "title": "Example portal",
  "username": "demo-user",
  "url": "https://example.com/portal",
  "category": "Personal",
  "password": "FictionalExampleOnly"
}
```

The title and username are required. The title and optional category each accept 1–120 characters after trimming. The username accepts 1–256 characters after trimming. The optional URL must use HTTP or HTTPS without embedded login information. Passwords accept 1–4096 characters and preserve whitespace. Extra fields, including a supplied owner or record ID, are rejected.

A successful creation returns `201 Created` with a `CredentialView`. The ID and timestamp below illustrate the response format.

```json
{
  "id": "6df95ccb-4fa0-413a-b1d4-881b49ac8531",
  "created_at": 1798444800,
  "title": "Example portal",
  "username": "demo-user",
  "url": "https://example.com/portal",
  "category": "Personal"
}
```

## Read credentials

| Request | Result |
|---|---|
| `GET /api/v1/credentials?limit=50&offset=0` | 200 with a JSON array of the authenticated user's views. A new vault returns `[]`. The limit accepts 1–100 and the offset starts at zero. |
| `GET /api/v1/credentials/{record_id}` | 200 with one view for the signed-in owner. Substitute the UUID returned when creating the credential. |

Both routes return metadata only. The list is ordered by creation time descending, with the UUID as a tie-breaker. Password reveal, changes and deletion belong to the next checkpoint.

| Status | Meaning |
|---|---|
| 401 | Missing or expired authenticated session. |
| 403 | Missing or invalid CSRF token or untrusted origin on a write. |
| 404 | No record matches both the requested UUID and the authenticated owner. |
| 422 | Invalid request fields, identifier or pagination. |
| 503 | The vault encryption key is unavailable. |
| 500 | Stored metadata failed authentication or validation. No partial list is returned. |
