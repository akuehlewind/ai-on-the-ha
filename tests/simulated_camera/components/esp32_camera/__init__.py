"""Stand-in for ESPHome's camera driver. Released settings pass through unchecked."""

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome import automation
from esphome.const import CONF_ID
from esphome.core.entity_helpers import entity_duplicate_validator, setup_entity

AUTO_LOAD = ["camera"]

ESP32Camera = cg.esphome_ns.namespace("esp32_camera").class_(
    "ESP32Camera", cg.Component, cg.EntityBase
)
CAPTURE_EVENTS = (
    automation.CallbackAutomation(
        "on_capture_start",
        "add_on_capture_callback",
        forwarder=automation.TriggerOnTrueForwarder,
    ),
    automation.CallbackAutomation(
        "on_capture_end",
        "add_on_capture_callback",
        forwarder=automation.TriggerOnFalseForwarder,
    ),
)

CONFIG_SCHEMA = cv.All(
    cv.ENTITY_BASE_SCHEMA.extend(
        {
            cv.GenerateID(): cv.declare_id(ESP32Camera),
            cv.Optional("capture_delay", default="0ms"): cv.positive_time_period_milliseconds,
            cv.Optional("on_capture_start"): automation.validate_automation({}),
            cv.Optional("on_capture_end"): automation.validate_automation({}),
        },
        extra=cv.ALLOW_EXTRA,
    ).extend(cv.COMPONENT_SCHEMA),
    entity_duplicate_validator("camera"),
)


async def to_code(config):
    cg.add_define("USE_CAMERA")
    var = cg.new_Pvariable(config[CONF_ID])
    await setup_entity(var, config, "camera")
    await cg.register_component(var, config)
    cg.add(var.set_capture_delay(config["capture_delay"]))
    await automation.build_callback_automations(var, config, CAPTURE_EVENTS)
