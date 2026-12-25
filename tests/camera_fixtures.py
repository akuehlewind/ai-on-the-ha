"""Install a private fixture-ingestion route on disposable test apps."""

import asyncio

from fastapi import HTTPException, Request

from backend.app.api import CaptureOut, secrets_equal
from backend.app.api import create_app as production_app
from backend.app.imaging import ImageError, decode_jpeg


def create_app(settings=None):
    app = production_app(settings)

    @app.post(
        "/api/v1/meters/{meter_id}/fixture-image",
        status_code=201,
        response_model=CaptureOut,
        include_in_schema=False,
    )
    async def insert_fixture(meter_id: str, request: Request):
        token = app.state.settings.api_token
        if not token or not secrets_equal(
            request.headers.get("Authorization", ""), f"Bearer {token}"
        ):
            raise HTTPException(401)
        data = await request.body()
        try:
            image = decode_jpeg(data)
        except ImageError as exc:
            raise HTTPException(422, str(exc)) from exc
        cap = await asyncio.to_thread(app.state.save_photo, meter_id, data, image, "snapshot")
        return app.state.capture_row(cap["id"])

    # The static frontend is mounted at the root and must remain the last route.
    app.router.routes.insert(0, app.router.routes.pop())
    return app
