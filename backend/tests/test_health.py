from sqlalchemy.engine import Engine


def test_health_get_returns_ok_without_login(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_head_returns_ok_without_body(client):
    response = client.head("/health")

    assert response.status_code == 200
    assert response.content == b""
    assert response.headers["content-type"].startswith("application/json")


def test_health_routes_allow_get_and_head():
    from app.main import app

    health_path = app.openapi()["paths"]["/health"]

    assert "get" in health_path
    assert "head" in health_path


def test_health_does_not_query_database(client, monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("Health check must not query the database")

    monkeypatch.setattr(Engine, "connect", fail_if_called)

    get_response = client.get("/health")
    head_response = client.head("/health")

    assert get_response.status_code == 200
    assert get_response.json() == {"status": "ok"}
    assert head_response.status_code == 200
