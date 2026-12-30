"""Requests for choosing and adjusting a virtual camera."""

from collections.abc import Callable
from functools import lru_cache
from threading import Lock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response

from backend.simulator.instruments import INSTRUMENTS, small
from backend.simulator.photo import NORMAL

from .imaging import encode_jpeg
from .photo_settings import PhotoSettings
from .virtual_cameras import (
    Change,
    Preview,
    VirtualCamera,
    VirtualCameras,
    VirtualInstrument,
    describe,
)

JPEG: dict[str, Any] = {
    "response_class": Response,
    "responses": {200: {"content": {"image/jpeg": {}}}},
}


drawing = Lock()


@lru_cache
def example(ident: str) -> bytes:
    instrument = INSTRUMENTS[ident]
    return encode_jpeg(instrument.photograph(instrument.value, small(NORMAL, 320)))


def virtual_camera_routes(
    cameras: VirtualCameras, light: Callable[[str], PhotoSettings]
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    def camera(device_id: str) -> dict[str, Any]:
        row = cameras.row(device_id)
        if not row:
            raise HTTPException(404, "Virtual camera was not found.")
        return row

    Camera = Annotated[dict[str, Any], Depends(camera)]

    @router.get("/virtual-instruments")
    def instruments() -> list[VirtualInstrument]:
        return [describe(instrument) for instrument in INSTRUMENTS.values()]

    @router.get("/virtual-instruments/{instrument_id}/image", **JPEG)
    def instrument_image(instrument_id: str) -> Response:
        if instrument_id not in INSTRUMENTS:
            raise HTTPException(404, "Instrument was not found.")
        # A list asks for all images at once. One after the other needs less memory.
        with drawing:
            photo = example(instrument_id)
        return Response(photo, media_type="image/jpeg")

    @router.get("/devices/{device_id}/virtual-camera")
    def get_camera(row: Camera) -> VirtualCamera:
        return cameras.get(row)

    @router.put("/devices/{device_id}/virtual-camera")
    def save_camera(device_id: str, row: Camera, body: Change) -> VirtualCamera:
        try:
            with cameras.store.lock, cameras.store.db:
                camera(device_id)
                cameras.change(device_id, body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return cameras.get(camera(device_id))

    @router.post("/devices/{device_id}/virtual-camera/photo", **JPEG)
    def preview_photo(row: Camera, body: Preview) -> Response:
        """Show changed settings without saving them."""
        try:
            settings = light(row["device_id"])
            photo = settings.enhance(cameras.preview(row, body, settings))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return Response(encode_jpeg(photo), media_type="image/jpeg")

    return router
