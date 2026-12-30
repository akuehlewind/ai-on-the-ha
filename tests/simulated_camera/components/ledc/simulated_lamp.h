#pragma once
#include "esphome/components/output/float_output.h"
#include "esphome/core/component.h"

namespace esphome::ledc {

inline float lamp_level = 0;

class SimulatedLamp : public output::FloatOutput, public Component {
 protected:
  void write_state(float state) override { lamp_level = state; }
};

}  // namespace esphome::ledc
