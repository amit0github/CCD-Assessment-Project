# CloudVault credential API

Run the database migration and configure a disposable key outside the repository before testing with fictional data. See the [local setup](../README.md) and [key management guide](key-management.md). Open [Swagger UI](http://127.0.0.1:8000/docs) or the [OpenAPI schema](http://127.0.0.1:8000/openapi.json) while the local service is running.

## Authentication and request protection

Use a signed-in browser session. Obtain a new token from `GET /api/v1/auth/csrf` after login. For each POST, PATCH or DELETE request, send it in `X-CSRF-Token` with the session cookie and an exact trusted origin. A same-origin browser sends the cookie and origin automatically. API responses use `Cache-Control: no-store`.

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

Both routes return metadata only. The list is ordered by creation time descending, with the UUID as a tie-breaker.

## Reveal, update and delete

Use the UUID returned at creation. The [reveal sequence](diagrams/encryption.png) shows the ownership and authentication checks.

| Request | Result |
|---|---|
| `POST /api/v1/credentials/{record_id}/reveal` | 200 with a single `password` field. No request body is required. Only call this endpoint on an explicit user action. |
| `PATCH /api/v1/credentials/{record_id}` | 200 with the updated password-free `CredentialView`. The record ID and creation timestamp stay the same. |
| `DELETE /api/v1/credentials/{record_id}` | 204 with an empty body. The server removes only the authenticated owner's matching record. A second deletion returns 404. |

For a partial update, supply at least one field. Omitted fields retain their previous values. Use `null` to clear the optional URL or category. Title, username and password cannot be cleared. For example, this request changes the title and removes the category while retaining the password.

```json
{"title": "Updated portal", "category": null}
```

To replace only the password, send `{"password": "NewFictionalExample"}`. The response still contains metadata only. Deletion works without decrypting the stored data, so an owner can remove a damaged record.

## Search and categories

Use `POST /api/v1/credentials/search` with a JSON body so private search text stays out of the URL. For example, this request selects the first 20 credentials in the Personal category whose metadata contains the word portal.

```json
{"query": "portal", "category": "Personal", "limit": 20, "offset": 0}
```

The optional query matches a case-insensitive substring of the title, username, URL or category. The optional category filter matches the entire category case-insensitively. Both filters must match when supplied together. A blank query matches all eligible metadata. Passwords are excluded. The response is an array of `CredentialView` objects, or `[]` for no matches. The query accepts up to 256 characters. Pagination follows filtering and uses the same bounds as ordinary listing.

`GET /api/v1/credentials/categories` returns the owner's distinct non-empty category names in case-insensitive order. Categories come from saved credentials. Both operations support up to 1,000 credentials per owner. Above this limit the service returns 409 instead of silently omitting matches. Ordinary paginated listing remains available.

## Password tools

Both endpoints require authentication, a trusted origin and a valid CSRF token. They use JSON bodies and do not save credentials.

| Request | Input and result |
|---|---|
| `POST /api/v1/passwords/generate` | Send `{}` for a 20-character password or specify `length` from 8 to 72. The Boolean options `lowercase`, `uppercase`, `digits` and `symbols` default to true. Enable at least one. The response contains only `password`. |
| `POST /api/v1/passwords/strength` | Send `{"password":"FictionalExampleOnly"}` with 1–72 characters. The response contains only `score` and `label`. |

The generator includes at least one character from each enabled group and excludes disabled groups. Symbols use Python's ASCII punctuation set. The strength estimator runs locally and assigns scores from 0 to 4 with the labels Very weak, Weak, Fair, Strong and Very strong. These are estimates based on recognisable patterns. See the [implementation decisions](architecture.md) for the limits.

## Error responses

| Status | Meaning |
|---|---|
| 401 | Missing or expired authenticated session. |
| 403 | Missing or invalid CSRF token or untrusted origin on a write. |
| 404 | No record matches both the requested UUID and the authenticated owner. |
| 409 | The vault exceeds the search and category scan limit. |
| 422 | Invalid request fields, identifier or pagination. |
| 503 | The vault encryption key is unavailable. |
| 500 | Stored data failed authentication or validation. No plaintext or partial list is returned. |
