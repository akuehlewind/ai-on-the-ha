# Changelog

## 0.1.0-alpha.3

- Camera firmware builds now use one compiler worker to leave more CPU time for Home Assistant. The first build still downloads tools and compiles the camera software.
- Later builds reuse compiled SDK components. Each camera still gets its own Wi-Fi and pairing settings. The add-on update does not require reflashing your cameras.
- Firmware setup now warns before the build if the camera network needs to be allowed. The setup guide explains how to resume after flashing.
