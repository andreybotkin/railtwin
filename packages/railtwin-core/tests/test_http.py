import httpx2
from fastapi import APIRouter, FastAPI

from railtwin_core.observability.health import health_router
from railtwin_core.observability.http import install_observability


def _app(*, ready: bool = True) -> FastAPI:
    async def dependency() -> None:
        if not ready:
            raise RuntimeError("down")

    app = FastAPI()
    install_observability(app)
    app.include_router(health_router(dependency))

    @app.get("/items/{item_id}")
    async def item(item_id: int) -> dict[str, int]:
        return {"id": item_id}

    return app


def _client(app: FastAPI) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://t"
    )


async def test_request_id_is_generated_and_propagated() -> None:
    async with _client(_app()) as client:
        generated = await client.get("/items/1")
        propagated = await client.get("/items/1", headers={"X-Request-ID": "abc-123"})
        rejected = await client.get("/items/1", headers={"X-Request-ID": "bad id!"})

    assert len(generated.headers["x-request-id"]) == 32
    assert propagated.headers["x-request-id"] == "abc-123"
    assert rejected.headers["x-request-id"] != "bad id!"


async def test_metrics_use_route_templates() -> None:
    async with _client(_app()) as client:
        await client.get("/items/42")
        body = (await client.get("/metrics")).text

    assert 'route="/items/{item_id}"' in body
    assert "/items/42" not in body


async def test_readiness_reports_failing_dependency() -> None:
    async with _client(_app(ready=False)) as client:
        live = await client.get("/health")
        ready = await client.get("/ready")

    assert live.status_code == 200
    assert ready.status_code == 503
    assert ready.json() == {"status": "not_ready", "detail": "dependency"}


async def test_metrics_use_the_full_template_of_included_routers() -> None:
    inner = APIRouter()

    @inner.get("/{train_id}/trajectory")
    async def trajectory(train_id: int) -> dict[str, int]:
        return {"train_id": train_id}

    app = FastAPI()
    app.include_router(inner, prefix="/api/v1/trains")
    install_observability(app)

    async with _client(app) as client:
        await client.get("/api/v1/trains/42/trajectory")
        await client.get("/wp-admin.php")
        metrics = (await client.get("/metrics")).text

    assert 'route="/api/v1/trains/{train_id}/trajectory"' in metrics
    assert 'route="unmatched"' in metrics
    assert "/42/" not in metrics
