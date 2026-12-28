from uuid import UUID


async def sign_in(client, email):
    client.headers["Origin"] = "http://test"
    account = {"email": email, "password": "Fictional login password"}
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    assert (await client.post("/api/v1/auth/register", json=account)).status_code == 202
    session = await client.post("/api/v1/auth/login", json=account)
    assert session.status_code == 200
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    return UUID(session.json()["id"])
