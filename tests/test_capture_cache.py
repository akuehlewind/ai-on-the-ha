"""Run the camera's capture header on the host with minimal hardware stand-ins."""

import shutil
import subprocess

import pytest

from firmware.generator import CAPTURE_HEADER, FirmwareSettings, render_esphome_yaml

STUBS = {
    "driver/ledc.h": """
#pragma once
enum { LEDC_LOW_SPEED_MODE, LEDC_TIMER_0 };
inline bool clock_running = true;
inline int ledc_timer_pause(int, int) { clock_running = false; return 0; }
inline int ledc_timer_resume(int, int) { clock_running = true; return 0; }
""",
    "esp_heap_caps.h": """
#pragma once
#include <cstdlib>
#define MALLOC_CAP_SPIRAM 1
#define MALLOC_CAP_8BIT 2
inline void *heap_caps_malloc(size_t size, int) { return std::malloc(size); }
""",
    "esp_random.h": "#pragma once\ninline unsigned esp_random() { return 1; }\n",
    "mbedtls/base64.h": """
#pragma once
#include <cstddef>
inline int mbedtls_base64_encode(unsigned char *, size_t, size_t *, const unsigned char *, size_t) {
  return 1;
}
""",
    "esphome/components/esp32_camera/esp32_camera.h": """
#pragma once
#include <cstdint>
#include <memory>
#include <vector>
namespace esphome {
inline uint64_t now_ms = 1000;
inline uint64_t millis_64() { return now_ms; }
inline uint32_t millis() { return now_ms; }
namespace camera {
enum CameraRequester { IDLE, API_REQUESTER, WEB_REQUESTER };
struct CameraImage {
  std::vector<uint8_t> bytes{0xff, 0xd8, 0xff, 0xd9};
  CameraRequester requester;
  explicit CameraImage(CameraRequester source) : requester(source) {}
  uint8_t *get_data_buffer() { return bytes.data(); }
  size_t get_data_length() { return bytes.size(); }
  bool was_requested_by(CameraRequester source) const { return source == requester; }
};
struct CameraListener {
  virtual void on_camera_image(const std::shared_ptr<CameraImage> &) {}
  virtual void on_stream_start() {}
  virtual void on_stream_stop() {}
};
}  // namespace camera
namespace esp32_camera {
enum { ESP32_GC_MODE_AUTO, ESP32_GC_MODE_MANU };
struct ESP32Camera {
  bool failed = false;
  int requests = 0;
  bool is_failed() const { return failed; }
  void add_listener(camera::CameraListener *) {}
  void request_image(camera::CameraRequester) { requests++; }
  void set_capture_delay(int) {}
  void set_aec_mode(int) {}
  void set_aec_value(int) {}
  void set_ae_level(int) {}
  void set_agc_mode(int) {}
  void set_agc_value(int) {}
  void update_camera_parameters() {}
};
}  // namespace esp32_camera
}  // namespace esphome
""",
}

PROGRAM = """
#include "capture_cache.h"
#include <cstdlib>
#include <iostream>

using namespace esphome;
#define CHECK(condition) \\
  if (!(condition)) { std::cerr << "line " << __LINE__ << ": " #condition "\\n"; std::exit(1); }

int main() {
  esp32_camera::ESP32Camera sensor;
  meter_capture::CaptureCache cache;
  auto manual = std::make_shared<camera::CameraImage>(camera::API_REQUESTER);
  auto scheduled = std::make_shared<camera::CameraImage>(camera::WEB_REQUESTER);

  cache.setup(&sensor);
  CHECK(!clock_running);  // idle after boot

  cache.exposure_started();
  CHECK(clock_running);
  cache.exposure_finished();
  CHECK(clock_running);  // a timed-out capture still waits for its frame
  cache.on_camera_image(manual);
  CHECK(!clock_running);  // the transfer starts with a silent clock

  cache.tick(&sensor, 60);
  CHECK(sensor.requests == 1);
  cache.exposure_started();
  CHECK(clock_running);
  cache.exposure_finished();
  cache.on_camera_image(scheduled);
  CHECK(!clock_running);
  CHECK(cache.size() == 4);

  // A capture that times out delivers its frame late. Its photo is unusable.
  now_ms += 60000;
  cache.tick(&sensor, 60);
  cache.exposure_started();
  now_ms += 5000;
  cache.exposure_finished();
  CHECK(clock_running);
  cache.on_camera_image(scheduled);
  CHECK(!clock_running);
  CHECK(cache.age() == 65000);  // the previous photo is kept

  cache.on_stream_start();
  cache.on_camera_image(manual);
  CHECK(clock_running);  // a live view needs every frame
  cache.on_stream_stop();
  CHECK(!clock_running);

  clock_running = true;
  esp32_camera::ESP32Camera broken;
  broken.failed = true;
  meter_capture::CaptureCache unavailable;
  unavailable.setup(&broken);
  CHECK(clock_running);  // the driver has already released the clock
}
"""


def test_sensor_clock_only_runs_while_a_frame_is_needed(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("No C++ compiler")
    for name, content in STUBS.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    source = tmp_path / "main.cpp"
    source.write_text(PROGRAM)
    binary = tmp_path / "capture"
    includes = ["-I", str(tmp_path), "-I", str(CAPTURE_HEADER.parent)]
    subprocess.run(
        [compiler, "-std=c++20", *includes, str(source), "-o", str(binary)], check=True, timeout=120
    )
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("board", ["esp32cam-ai-thinker", "xiao-esp32s3-sense"])
def test_each_capture_starts_the_clock_before_sensor_access(board):
    rendered = render_esphome_yaml(FirmwareSettings(board_profile=board))
    start = rendered.index("on_capture_start:")
    assert (
        start
        < rendered.index("capture_cache.exposure_started();", start)
        < rendered.index("apply_sensor_settings(", start)
    )
