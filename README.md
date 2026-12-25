<div align="center">
  <img src="addon/icon.png" width="88" height="88" alt="">
  <h1>AI on the HA</h1>
  <p>Read a physical meter with a camera and bring its readings into Home Assistant.</p>
</div>

[![Checks](https://github.com/akuehlewind/ai-on-the-ha/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/akuehlewind/ai-on-the-ha/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Release status: experimental alpha](https://img.shields.io/badge/status-experimental%20alpha-orange)](docs/guides/releasing.md)

Mount a camera in front of a water meter and take a reference photo. Mark the digit windows and pointer dials once. AI on the HA uses those regions to read later photos, keeps a history of accepted values, and can publish the latest value to Home Assistant through MQTT Discovery. Image processing runs on your server. You can try the reading editor with a JPEG before connecting a camera.

![Water meter detail showing consumption, accepted readings and a photographed meter face with its reading regions](docs/screenshots/meter-history.png)

*The running app with a camera photograph of a printed meter face. Consumption and history are example data.*

## Install in Home Assistant

**Private alpha.** To try the app today, follow the [local installation guide](docs/guides/home-assistant.md). It covers building the package, installing it on Home Assistant OS and opening the web interface.

**Repository installation** becomes available when the first public candidate and its container images are published. At that point, use the button below, confirm the repository in Home Assistant, then select **AI on the HA → Install → Start → Open web UI**. Repository installs receive versioned app updates through Home Assistant. The local test package has its own update procedure.

[![Add this app repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fakuehlewind%2Fai-on-the-ha)

## From a photo to the first reading

1. **Add a meter.** Give it a name and unit. Upload a JPEG to try calibration, or select a camera. The firmware wizard guides you through preparing and flashing a supported board over USB.
2. **Get a clear reference photo.** Adjust the mount and lighting until every digit is visible. Rotate or mirror the image in the editor and take another photo if needed.
3. **Check the reading areas.** Review the suggested frames, assign each digit or pointer to its place value, and compare the complete preview with the physical register. Save your setup.
4. **Choose a capture interval.** Use the meter history to review accepted readings and consumption over time. An unreadable photo and a period of zero consumption have different meanings.
5. **Connect Home Assistant sensors.** Enable MQTT publication in Settings and configure the broker. Accepted readings are published automatically. If the broker goes offline, delivery is retried.

[Camera setup and MQTT guide](docs/guides/camera.md) · [Run the standalone app](docs/guides/standalone.md)

## Inside the app

![Reading-area editor with individual frames around the digit wheels and circles over the four pointer dials](docs/screenshots/reading-areas.png)

The calibration view uses the same photographed test target. The interface supports English and German.

- **Recognition.** Configure mechanical digit wheels, seven-segment displays and pointer dials. Adjust regions and review uncertain results against the photo. Accuracy depends on the meter face, lighting and mount.
- **History and consumption.** Browse usage by day, week, month or year. Inspect accepted readings, set an initial value and correct a reading when needed.
- **Camera management.** Inspect connection and firmware status, capture a new test photo, and prepare USB or optional wireless firmware updates. App and camera firmware are versioned separately.
- **Local storage.** Photos, configuration and readings live in the app data directory. Photo retention is configurable. Backups can contain camera keys and saved network credentials. [Backup and restore guide](docs/guides/home-assistant.md#offline-data-migration)

## Hardware and release status

| Component | Current scope |
| --- | --- |
| Home Assistant | Add-on images target 64-bit ARM (`aarch64`) and x86 (`amd64`). Installation, update and restore on real HA OS hosts are release qualification steps. |
| Camera | Firmware profiles for the AI Thinker-style ESP32-CAM with OV2640 and the Seeed Studio XIAO ESP32S3 Sense. Verify your board and pinout before flashing. |
| USB setup | Browser-based flashing requires a browser with Web Serial and a trusted connection or localhost. The first flash erases the board. Firmware preparation needs internet access for the toolchain. |
| Meter qualification | Experimental. The long-running installed water-meter trial is pending. See the [release criteria](docs/guides/releasing.md) for what is measured. |

## Development and support

[Contributor setup and tests](CONTRIBUTING.md) · [Release process](docs/guides/releasing.md) · [Report a bug](https://github.com/akuehlewind/ai-on-the-ha/issues) · [Report a security issue privately](SECURITY.md)

Project code is distributed under the [MIT License](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for artwork and dependencies.
