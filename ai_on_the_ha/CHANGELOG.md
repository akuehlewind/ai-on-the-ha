# Changelog

## 0.1.0-alpha.2

- Fix startup on AMD64 virtual CPUs that do not expose x86-64-v2 instructions.
- Show the project logo, mounted camera, reading-area editor and setup steps on the Home Assistant Info tab.

## 0.1.0-alpha.1

First experimental release for Home Assistant OS on 64-bit ARM and x86.

- Add a water, gas, electricity or generic meter. Start with a JPEG or use the USB wizard to set up a supported ESP32 camera.
- Review suggested reading areas for digit wheels, seven-segment displays and pointer dials. Adjust the image, check place values and save the profile.
- Schedule captures, review accepted readings and view consumption by day, week, month or year.
- Home Assistant sensor publication uses MQTT Discovery. With MQTT enabled and a broker configured, accepted readings are published automatically.
- Camera firmware is unchanged by add-on installation or updates. Use the camera wizard for a first flash and the camera's update controls for later firmware versions.

Compare early readings with the physical meter. Long-term accuracy and upgrades on real Home Assistant OS installations are still being verified.
