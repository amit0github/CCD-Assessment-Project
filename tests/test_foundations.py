import pytest

pytestmark = pytest.mark.anyio


async def test_health_returns_only_service_status(client):
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_browser_page_serves_its_assets(client):
    page = await client.get("/")
    assert page.status_code == 200
    assert "CloudVault" in page.text
    for path in ("/static/status.js", "/static/style.css"):
        assert path in page.text
        assert (await client.get(path)).status_code == 200


async def test_local_openapi_documents_the_health_endpoint(client):
    assert (await client.get("/docs")).status_code == 200
    schema = await client.get("/openapi.json")
    assert schema.status_code == 200
    assert "200" in schema.json()["paths"]["/health"]["get"]["responses"]


@pytest.mark.parametrize(
    ("path", "script", "marker"),
    [
        ("/register", "account", 'autocomplete="new-password"'),
        ("/login", "account", 'autocomplete="current-password"'),
        ("/vault", "vault", 'data-section="credentials"'),
        ("/vault?section=documents", "vault", 'data-section="documents"'),
    ],
)
async def test_private_client_pages_use_local_assets_and_disable_caching(
    client, path, script, marker
):
    page = await client.get(path)
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert "unsafe-inline" not in page.headers["content-security-policy"]
    assert marker in page.text
    for asset in (f"/static/{script}.js", "/static/client.css"):
        assert asset in page.text
        assert (await client.get(asset)).status_code == 200
    assert (await client.get("/static/api.js")).status_code == 200


async def test_vault_rejects_unrecognised_sections(client):
    page = await client.get("/vault?section=unknown")
    assert page.status_code == 422


async def test_credential_controls_are_scoped_to_the_credentials_view(client):
    page = await client.get("/vault")
    documents = await client.get("/vault?section=documents")
    for marker in ('id="filters"', 'id="editor"', 'type="password"'):
        assert marker in page.text
        assert marker not in documents.text
    for module in ("credentials", "credential-dialogs"):
        assert (await client.get(f"/static/{module}.js")).status_code == 200


async def test_document_controls_are_scoped_to_the_documents_view(client):
    page = await client.get("/vault?section=documents")
    credentials = await client.get("/vault")
    for marker in ('type="file"', 'id="upload"', 'class="download"', "Delete document?"):
        assert marker in page.text
        assert marker not in credentials.text
    for module in ("documents", "record-list", "confirmation"):
        assert (await client.get(f"/static/{module}.js")).status_code == 200
