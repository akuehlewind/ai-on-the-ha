"""Photos are read in separate processes, so that no camera holds up another one."""

import io
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app import analyses as backend_analyses
from backend.app import analysis_store
from backend.app import api as backend_api
from backend.app.analyses import Analyses, Closed, Priority, Replaced, Unfinished
from backend.app.main import Settings
from backend.recognition.analysis import Estimate
from tests.camera_fixtures import create_app


def wait_until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.005)


class Work:
    """Calculations that run until they are released, in the order in which they started."""

    def __init__(self, size):
        self.analyses = Analyses(size)
        self.pool = ThreadPoolExecutor(8)
        self.started = []
        self.ends = {}

    def hold(self, name):
        self.started.append(name)
        assert self.ends[name].wait(5)
        return name

    def begin(self, name, priority=Priority.SCHEDULED, meter_id="", replaces=None):
        self.ends[name] = threading.Event()
        before = next(iter(self.analyses._numbers))
        job = self.pool.submit(
            self.analyses.run,
            self.hold,
            name,
            priority=priority,
            meter_id=meter_id or name,
            replaces=replaces,
        )
        wait_until(
            lambda: any(
                waiter.number > before for waiter in self.analyses._waiting + self.analyses._running
            )
        )
        return job

    def finish(self, *names):
        for name in names:
            self.ends[name].set()


@pytest.fixture
def work():
    created = []

    def create(size):
        created.append(Work(size))
        return created[-1]

    yield create
    for entry in created:
        entry.finish(*entry.ends)
        entry.pool.shutdown()


def test_a_slow_meter_never_takes_the_place_of_another_one(work):
    work = work(2)
    slow = work.begin("slow")
    repeated = work.begin("slow again", meter_id="slow")
    other = work.begin("other")
    wait_until(lambda: work.started == ["slow", "other"])
    work.finish("other")
    assert other.result(5) == "other"
    assert not repeated.done() and work.started == ["slow", "other"]
    work.finish("slow", "slow again")
    assert slow.result(5) == "slow" and repeated.result(5) == "slow again"


def test_previews_leave_one_place_for_photos(work):
    work = work(3)
    for number in range(3):
        work.begin(f"preview {number}", Priority.PREVIEW)
    work.begin("photo")
    wait_until(lambda: len(work.started) == 3)
    assert sorted(work.started) == ["photo", "preview 0", "preview 1"]


def test_requested_photos_go_first_and_background_work_last(work):
    work = work(2)
    work.begin("a")
    work.begin("b")
    for priority in reversed(Priority):
        work.begin(priority.name, priority)
    for count, name in enumerate(["a", *(priority.name for priority in Priority)], 3):
        work.finish(name)
        if count <= 2 + len(Priority):
            wait_until(lambda count=count: len(work.started) == count)
    assert work.started[2:] == [priority.name for priority in Priority]


def test_a_preview_gets_its_turn_although_photos_keep_coming(work, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(backend_analyses, "monotonic", lambda: clock[0])
    work = work(2)
    work.begin("a")
    work.begin("b")
    work.begin("preview", Priority.PREVIEW)
    clock[0] = backend_analyses.PATIENCE
    work.begin("photo")
    work.finish("a")
    wait_until(lambda: len(work.started) == 3)
    assert work.started[2] == "preview"


def test_a_newer_request_replaces_only_the_waiting_one_of_the_same_editor(work):
    work = work(2)
    running = work.begin("first", Priority.PREVIEW, replaces="a")
    wait_until(lambda: work.started == ["first"])
    outdated = work.begin("second", Priority.PREVIEW, replaces="a")
    other = work.begin("other", Priority.PREVIEW, replaces="b")
    latest = work.begin("third", Priority.PREVIEW, replaces="a")
    with pytest.raises(Replaced):
        outdated.result(5)
    work.finish("first", "other", "third")
    assert [job.result(5) for job in (running, other, latest)] == ["first", "other", "third"]
    assert not work.analyses._waiting and not work.analyses._newest


def test_an_error_frees_the_place():
    analyses = Analyses(2)
    for _ in range(3):
        with pytest.raises(ValueError):
            analyses.run(int, "x", priority=Priority.SCHEDULED)
    assert analyses.run(int, "7", priority=Priority.SCHEDULED) == 7


@pytest.fixture
def processes(real_processes, monkeypatch):
    analyses = Analyses(2)
    # The first start can take a while and does not count.
    with ThreadPoolExecutor(2) as pool:
        for meter in "ab":
            pool.submit(analyses.run, time.sleep, 0.2, priority=Priority.SCHEDULED, meter_id=meter)
    assert len(analyses._idle) == 2
    monkeypatch.setattr(backend_analyses, "LIMIT", 1.0)
    yield analyses
    analyses.close()


def test_a_calculation_that_hangs_is_ended_and_delays_no_other_meter(processes):
    def read(meter, function=os.getpid, *arguments, priority=Priority.SCHEDULED):
        return processes.run(function, *arguments, priority=priority, meter_id=meter)

    with ThreadPoolExecutor(1) as pool:
        hanging = pool.submit(read, "broken", time.sleep, 60)
        wait_until(lambda: processes._running)
        started = time.monotonic()
        helpers = {read(f"meter {number}") for number in range(10)}
        assert time.monotonic() - started < 0.8 and not hanging.done()
        assert len(helpers) == 1 and os.getpid() not in helpers
        with pytest.raises(Unfinished):
            hanging.result(5)
    # The next scheduled photo of this meter waits, but a person can try again at once.
    with pytest.raises(Unfinished):
        read("broken")
    assert read("broken", priority=Priority.REQUESTED)
    assert read("meter 1")


def test_a_process_that_ends_is_replaced(processes):
    with pytest.raises(Unfinished):
        processes.run(os._exit, 1, priority=Priority.PREVIEW)
    for helper in processes._idle:
        helper.stop()
        helper._process.join()
    assert processes.run(int, "7", priority=Priority.PREVIEW) == 7
    with pytest.raises(ValueError):
        processes.run(int, "x", priority=Priority.PREVIEW)


def test_closing_does_not_wait_for_a_calculation(processes):
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(processes.run, time.sleep, 60, priority=Priority.SCHEDULED)
        wait_until(lambda: processes._busy)
        processes.close()
        with pytest.raises(Closed):
            running.result(0.8)
    with pytest.raises(Closed):
        processes.run(int, "7", priority=Priority.SCHEDULED)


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


def test_a_photo_that_cannot_be_finished_is_unreadable_and_others_go_on(tmp_path, monkeypatch):
    attempts = []

    def analyze(frame):
        attempts.append(frame.meter_id)
        if frame.meter_id == broken:
            raise Unfinished("No result after 120 seconds.")
        return Estimate(frame.capture_id, frame.revision, "needs_review", "Test", "12")

    monkeypatch.setattr(analysis_store, "analyze", analyze)
    app = create_app(
        Settings(
            data_dir=tmp_path,
            api_token="secret",
            worker_enabled=False,
            camera_networks=["192.168.10.0/24"],
        )
    )
    photo = Image.new("RGB", (200, 100), "white")
    jpeg = io.BytesIO()
    photo.save(jpeg, "JPEG")
    area = {"id": "a", "label": "1", "x": 10, "y": 10, "width": 30, "height": 50}
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        meters = []
        for name in ("Hall", "Cellar"):
            device = {
                "name": name,
                "board": "esp32cam-ai-thinker",
                "snapshot_url": "http://192.168.10.4/photo",
            }
            setup = {"name": name, "quantity": "water", "device": device}
            meters.append(client.post("/api/v1/setup", json=setup).json()["id"])
            path = f"/api/v1/meters/{meters[-1]}"
            capture = client.post(path + "/fixture-image", content=jpeg.getvalue()).json()
            profile = {
                "expected_revision": 0,
                "reference_capture_id": capture["id"],
                "regions": [area | {"kind": "digit", "decimal_place": 0}],
            }
            assert client.post(path + "/profiles", json=profile).status_code == 201
        broken, other = meters
        attempts.clear()

        def take(meter_id, scheduled=True):
            app.state.save_photo(
                meter_id, jpeg.getvalue(), photo, "snapshot", accept_snapshot=scheduled
            )
            row = next(
                m for m in client.get("/api/v1/meters").json()["items"] if m["id"] == meter_id
            )
            return row["latest_analysis"], row["latest_analysis_reason"]

        unreadable = "unreadable", "The last photo could not be read."
        assert [take(broken), take(broken)] == [unreadable, unreadable]
        # The second photo did not take up time again, unlike one that a person asks for.
        assert attempts == [broken]
        assert take(broken, scheduled=False) == unreadable
        assert take(other)[0] != "unreadable"
        assert attempts == [broken, broken, other]
