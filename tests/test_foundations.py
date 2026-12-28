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
