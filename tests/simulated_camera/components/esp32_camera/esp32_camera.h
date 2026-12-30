#pragma once

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <memory>
#include <string>
#include <vector>

#include "esphome/components/camera/camera.h"
#include "esphome/core/application.h"
#include "esphome/core/automation.h"
#include "esphome/core/hal.h"
#if __has_include("esphome/components/ledc/simulated_lamp.h")
#include "esphome/components/ledc/simulated_lamp.h"
#endif

namespace esphome::esp32_camera {

enum ESP32GainControlMode { ESP32_GC_MODE_MANU, ESP32_GC_MODE_AUTO };

class SimulatedImage : public camera::CameraImage {
 public:
  SimulatedImage(std::vector<uint8_t> bytes, uint8_t requesters) : bytes_(std::move(bytes)), requesters_(requesters) {}
  uint8_t *get_data_buffer() override { return bytes_.data(); }
  size_t get_data_length() override { return bytes_.size(); }
  bool was_requested_by(camera::CameraRequester requester) const override { return requesters_ & 1 << requester; }

 protected:
  std::vector<uint8_t> bytes_;
  uint8_t requesters_;
};

class SimulatedImageReader : public camera::CameraImageReader {
 public:
  void set_image(std::shared_ptr<camera::CameraImage> image) override {
    image_ = std::move(image);
    offset_ = 0;
  }
  size_t available() const override { return image_ ? image_->get_data_length() - offset_ : 0; }
  uint8_t *peek_data_buffer() override { return image_->get_data_buffer() + offset_; }
  void consume_data(size_t consumed) override { offset_ += consumed; }
  void return_image() override { image_.reset(); }

 protected:
  std::shared_ptr<camera::CameraImage> image_;
  size_t offset_{0};
};

// Delivers the JPEG named by SIMULATED_PHOTO. A comment in each photo states the light and
// sensor settings that were active during its exposure.
class ESP32Camera final : public camera::Camera {
 public:
  void set_capture_delay(uint16_t delay) { delay_ = delay; }
  void set_aec_mode(ESP32GainControlMode mode) { manual_exposure_ = mode == ESP32_GC_MODE_MANU; }
  void set_aec_value(uint32_t value) { exposure_ = value; }
  void set_ae_level(int level) { compensation_ = level; }
  void set_agc_mode(ESP32GainControlMode mode) { manual_gain_ = mode == ESP32_GC_MODE_MANU; }
  void set_agc_value(uint8_t value) { gain_ = value; }
  void update_camera_parameters() {}
  template<typename F> void add_on_capture_callback(F &&callback) { capture_callback_.add(std::forward<F>(callback)); }

  void add_listener(camera::CameraListener *listener) override { listeners_.push_back(listener); }
  camera::CameraImageReader *create_image_reader() override { return new SimulatedImageReader; }
  void request_image(camera::CameraRequester requester) override { requesters_ |= 1 << requester; }
  void start_stream(camera::CameraRequester requester) override {
    for (auto *listener : listeners_)
      listener->on_stream_start();
  }
  void stop_stream(camera::CameraRequester requester) override {
    for (auto *listener : listeners_)
      listener->on_stream_stop();
  }

  void loop() override {
    const uint32_t now = millis();
    if (!capturing_) {
      if (!requesters_)
        return;
      capturing_ = requesters_;
      requesters_ = 0;
      capture_callback_.call(true);
      started_ = now;
    }
    if (now - started_ < delay_)
      return;
    auto image = std::make_shared<SimulatedImage>(this->expose_(), capturing_);
    capture_callback_.call(false);
    capturing_ = 0;
    for (auto *listener : listeners_)
      listener->on_camera_image(image);
  }

 protected:
  std::vector<uint8_t> expose_() const {
    const char *path = std::getenv("SIMULATED_PHOTO");
    std::ifstream file(path ? path : "", std::ios::binary);
    std::vector<uint8_t> jpeg{std::istreambuf_iterator<char>(file), {}};
    if (jpeg.size() < 2)
      return {};
    int light = 0;
#if __has_include("esphome/components/ledc/simulated_lamp.h")
    light = static_cast<int>(ledc::lamp_level * 100 + 0.5f);
#endif
    char text[96];
    const int length =
        snprintf(text, sizeof(text), "light=%d delay=%d exposure=%d compensation=%d gain=%d", light, delay_,
                 manual_exposure_ ? exposure_ : -1, compensation_, manual_gain_ ? gain_ : -1);
    const uint8_t header[]{0xff, 0xfe, 0, static_cast<uint8_t>(length + 2)};
    jpeg.insert(jpeg.begin() + 2, text, text + length);
    jpeg.insert(jpeg.begin() + 2, std::begin(header), std::end(header));
    return jpeg;
  }

  std::vector<camera::CameraListener *> listeners_;
  LazyCallbackManager<void(bool)> capture_callback_;
  uint8_t requesters_{0}, capturing_{0};
  uint32_t started_{0};
  uint16_t delay_{0};
  bool manual_exposure_{false}, manual_gain_{false};
  int exposure_{0}, compensation_{0}, gain_{0};
};

}  // namespace esphome::esp32_camera
