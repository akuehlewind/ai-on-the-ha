#pragma once

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstring>
#include <string>
#include <driver/ledc.h>
#include <esp_heap_caps.h>
#include <esp_random.h>
#include <mbedtls/base64.h>

#include "esphome/components/esp32_camera/esp32_camera.h"

namespace esphome::meter_capture {

using CaptureSettings = std::array<int, 6>;

// Harmonics of the sensor clock fall into the 2.4 GHz band and can slow Wi-Fi to about 1 KB/s.
// The camera component drives the clock with this timer; only run it while a frame is needed.
inline void run_sensor_clock(bool run) {
  if (run) {
    ledc_timer_resume(LEDC_LOW_SPEED_MODE, LEDC_TIMER_0);
  } else {
    ledc_timer_pause(LEDC_LOW_SPEED_MODE, LEDC_TIMER_0);
  }
}

// The sensor owns its working framebuffer. This is the only retained JPEG.
class CaptureCache : public camera::CameraListener {
 public:
  static constexpr size_t CAPACITY = 256 * 1024;
  // Keep the Base64 payload below ESPHome's bounded JSON response size.
  static constexpr size_t CHUNK_SIZE = 2304;

  void setup(esp32_camera::ESP32Camera *camera) {
    jpeg_ = static_cast<uint8_t *>(heap_caps_malloc(CAPACITY, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    boot_id_ = esp_random();
    camera->add_listener(this);
    if (!camera->is_failed())
      run_sensor_clock(false);
  }

  void tick(esp32_camera::ESP32Camera *camera, int interval_seconds) {
    const uint64_t now = millis_64();
    if (pending_ && now - requested_at_ > 15000)
      pending_ = false;
    if (interval_seconds != interval_) {
      interval_ = interval_seconds;
      next_at_ = now;
      size_ = 0;
    }
    if (!jpeg_ || interval_ <= 0 || pending_ || now < next_at_)
      return;
    requested_at_ = now;
    next_at_ = now + static_cast<uint64_t>(interval_) * 1000;
    pending_ = true;
    camera->request_image(camera::WEB_REQUESTER);
  }

  void on_camera_image(const std::shared_ptr<camera::CameraImage> &image) override {
    // Stop here rather than when the capture ends: after a capture timeout the camera
    // component still needs a running sensor to deliver the next frame.
    if (!streaming_)
      run_sensor_clock(false);
    if (!pending_ || !image->was_requested_by(camera::WEB_REQUESTER))
      return;
    pending_ = false;
    const auto length = image->get_data_length();
    const auto *bytes = image->get_data_buffer();
    if (!jpeg_ || interval_ <= 0 || !exposure_valid_ || length < 4 || length > CAPACITY ||
        bytes[0] != 0xff || bytes[1] != 0xd8 || bytes[length - 2] != 0xff || bytes[length - 1] != 0xd9)
      return;
    std::memcpy(jpeg_, bytes, length);
    size_ = length;
    captured_at_ = millis_64();
    snprintf(id_, sizeof(id_), "%08lx-%08lx", static_cast<unsigned long>(boot_id_),
             static_cast<unsigned long>(++sequence_));
  }

  void on_stream_start() override {
    streaming_ = true;
    run_sensor_clock(true);
  }
  void on_stream_stop() override {
    streaming_ = false;
    run_sensor_clock(false);
  }

  void exposure_started() {
    run_sensor_clock(true);
    exposure_at_ = millis();
    exposure_valid_ = false;
  }
  void exposure_finished() { exposure_valid_ = millis() - exposure_at_ <= 4000; }

  size_t size() const { return size_; }
  bool available() const { return jpeg_ != nullptr; }
  const char *id() const { return size_ ? id_ : ""; }
  uint64_t age() const { return size_ ? millis_64() - captured_at_ : 0; }
  bool autonomous() const { return pending_; }

  std::string read(const std::string &frame_id, int offset) const {
    if (frame_id != id() || offset < 0 || static_cast<size_t>(offset) >= size_)
      return {};
    const size_t count = std::min(CHUNK_SIZE, size_ - offset);
    std::string encoded(((count + 2) / 3) * 4 + 1, '\0');
    size_t written = 0;
    if (mbedtls_base64_encode(reinterpret_cast<unsigned char *>(encoded.data()), encoded.size(),
                              &written, jpeg_ + offset, count) != 0)
      return {};
    encoded.resize(written);
    return encoded;
  }

 private:
  uint8_t *jpeg_{nullptr};
  size_t size_{0};
  uint64_t next_at_{0}, requested_at_{0}, captured_at_{0};
  uint32_t sequence_{0}, boot_id_{0};
  uint32_t exposure_at_{0};
  int interval_{0};
  bool pending_{false}, exposure_valid_{false}, streaming_{false};
  char id_[18]{};
};

inline CaptureCache capture_cache;

inline void apply_sensor_settings(esp32_camera::ESP32Camera *camera, const CaptureSettings &settings) {
  camera->set_capture_delay(settings[2]);
  static std::array<int, 3> previous{-2, -3, -2};
  const std::array<int, 3> requested{settings[3], settings[4], settings[5]};
  if (requested == previous)
    return;
  previous = requested;
  camera->set_aec_mode(settings[3] < 0 ? esp32_camera::ESP32_GC_MODE_AUTO : esp32_camera::ESP32_GC_MODE_MANU);
  camera->set_aec_value(settings[3] < 0 ? 300 : settings[3]);
  camera->set_ae_level(settings[4]);
  camera->set_agc_mode(settings[5] < 0 ? esp32_camera::ESP32_GC_MODE_AUTO : esp32_camera::ESP32_GC_MODE_MANU);
  camera->set_agc_value(settings[5] < 0 ? 0 : settings[5]);
  camera->update_camera_parameters();
}

}  // namespace esphome::meter_capture
