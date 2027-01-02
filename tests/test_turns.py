"""Analyses run one after the other, and a photo goes before previews."""

import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import api as backend_api
from backend.app import turns as backend_turns
from backend.app.main import Settings
from backend.app.turns import Priority, Replaced, Turns
from backend.recognition.analysis import Estimate
from tests.camera_fixtures import create_app


def wait_until(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_photos_go_before_previews_and_background_work():
    turns, order = Turns(), []

    def work(priority):
        with turns.take(priority):
            order.append(priority)

    with ThreadPoolExecutor(3) as pool:
        with turns.take(Priority.PREVIEW):
            for count, priority in enumerate(reversed(Priority), 1):
                pool.submit(work, priority)
                wait_until(lambda count=count: len(turns._waiting) == count)
            assert not order
    assert order == list(Priority)


def test_a_preview_gets_its_turn_although_photos_keep_coming(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(backend_turns, "monotonic", lambda: clock[0])
    turns, order = Turns(), []

    def work(priority):
        with turns.take(priority):
            order.append(priority)

    with ThreadPoolExecutor(2) as pool:
        with turns.take(Priority.PHOTO):
            pool.submit(work, Priority.PREVIEW)
            wait_until(lambda: len(turns._waiting) == 1)
            clock[0] = backend_turns.PATIENCE
            pool.submit(work, Priority.PHOTO)
            wait_until(lambda: len(turns._waiting) == 2)
    assert order == [Priority.PREVIEW, Priority.PHOTO]


def test_a_newer_request_replaces_only_the_waiting_one_of_the_same_editor():
    turns = Turns()

    def work(editor):
        with turns.take(Priority.PREVIEW, replaces=editor):
            return editor

    with ThreadPoolExecutor(4) as pool:
        with turns.take(Priority.PREVIEW, replaces="a"):
            waiting = []
            for editor in ("a", "b", "a"):
                waiting.append(pool.submit(work, editor))
                wait_until(lambda: waiting[-1].running() and len(turns._waiting) >= 1)
                time.sleep(0.05)
            with pytest.raises(Replaced):
                waiting[0].result(5)
        assert [waiting[1].result(5), waiting[2].result(5)] == ["b", "a"]
    assert not turns._waiting and not turns._newest


def test_an_error_passes_the_turn_on():
    turns = Turns()
    with pytest.raises(ValueError), turns.take(Priority.PHOTO):
        raise ValueError
    with turns.take(Priority.PHOTO):
        pass


def test_moving_an_area_repeatedly_only_reads_the_latest_position(tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()
    positions, running, most = [], 0, 0

    def analyze(frame):
        nonlocal running, most
        running += 1
        most = max(most, running)
        positions.append(frame.areas[0].x)
        started.set()
        release.wait(5)
        running -= 1
        return Estimate(frame.capture_id, frame.revision, "unreadable", "Test")

    monkeypatch.setattr(backend_api, "analyze", analyze)
    app = create_app(Settings(data_dir=tmp_path, api_token="secret", worker_enabled=False))
    with (
        TestClient(app, headers={"Authorization": "Bearer secret"}) as client,
        ThreadPoolExecutor(8) as pool,
    ):
        device = {"name": "Hall", "board": "esp32cam-ai-thinker", "snapshot_url": None}
        setup = {"name": "Water", "quantity": "water", "device": device}
        path = f"/api/v1/meters/{client.post('/api/v1/setup', json=setup).json()['id']}"
        jpeg = io.BytesIO()
        Image.new("RGB", (200, 100), "white").save(jpeg, "JPEG")
        capture = client.post(path + "/fixture-image", content=jpeg.getvalue()).json()

        def preview(x):
            area = {"id": "a", "label": "1", "x": x, "y": 10, "width": 30, "height": 50}
            return client.post(
                path + "/preview-draft",
                headers={"Draft-Editor": "editor"},
                json={
                    "capture_id": capture["id"],
                    "regions": [area | {"kind": "digit", "decimal_place": 0}],
                },
            )

        answers = [pool.submit(preview, 10)]
        assert started.wait(5)
        for x in range(11, 16):
            answers.append(pool.submit(preview, x))
            time.sleep(0.1)
        release.set()
        codes = [answer.result(5).status_code for answer in answers]
    assert codes == [200, 409, 409, 409, 409, 200]
    assert positions == [10, 15]
    assert most == 1
