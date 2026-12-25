<div align="center">
  <img src="addon/icon.png" width="88" height="88" alt="">
  <h1>AI on the HA</h1>
  <p>Camera-based readings for water, gas, electricity and other numeric displays in Home Assistant.</p>
  <p>
    <a href="https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fakuehlewind%2Fai-on-the-ha"><img src="https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg" alt="Add this app repository to Home Assistant"></a><br>
    <small>For Home Assistant OS on 64-bit ARM or x86. See <a href="#install-in-home-assistant">installation and updates</a>.</small>
  </p>
</div>

[![Checks](https://github.com/akuehlewind/ai-on-the-ha/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/akuehlewind/ai-on-the-ha/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Release status: experimental alpha](https://img.shields.io/badge/status-experimental%20alpha-orange)](docs/guides/releasing.md)

**Alpha 1 (0.1.0-alpha.1)** is intended for testing. Both add-on images and camera firmware builds have passed automated checks. Installation and upgrades on real Home Assistant OS hardware and long-term reading accuracy are still being verified.

**Other installation options:** [Docker Compose and Proxmox VE](#start-with-docker-compose).

## Setup in a nutshell

1. **Get the camera.** Choose an AI Thinker–style **ESP32-CAM with an OV2640 camera and an ESP32-CAM-MB USB base**. A blank board is fine.
2. **Plug it in.** Install and open the Home Assistant add-on in desktop Chrome or Edge. Connect the camera’s USB base to that computer with a USB data cable.
3. **Let the wizard install the firmware.** Choose **Add meter → Install over USB**, enter your 2.4 GHz Wi-Fi details, select the camera’s USB port and confirm the installation. The app builds and flashes the firmware for you, then checks the camera with a test photo. Point it at your meter and review the suggested reading areas.

<p>
  <img src="docs/hardware/water-meter-housing.webp" height="200" alt="Black 3D-printed camera housing mounted over the blue water meter on a water pipe">
  <img src="frontend/src/assets/esp32-cam-mb.jpg" height="200" alt="ESP32-CAM board with its OV2640 lens and USB base">
</p>

The housing holds the camera above the meter face at a fixed distance. To print the one shown here, see the [ESP32-CAM water meter housing on MakerWorld](https://makerworld.com/en/models/2362297-esp32-cam-water-meter-ai-housing-ai-on-the-edge#profileId-2584784). Check your meter’s diameter and mounting tabs against the model before printing.

Water and gas meters are the primary use cases. A water meter might show whole cubic metres on digit wheels and fractions on pointer dials. A gas meter might show the entire reading in one row of wheels. In both cases, you mark each digit or pointer on a reference photo and assign its place in the reading.

The same editor works with electricity meters showing a kWh total and with other numeric displays that use digit wheels, seven-segment digits or pointer dials. For example, choose **Generic meter** for a machine's cycle counter and select **No unit**. You can also enter a custom unit.

## Why “AI on the HA”?

The name is a nod to [AI on the Edge Device](https://github.com/jomjol/AI-on-the-edge-device), which showed how an ESP32-CAM can photograph a meter and read its digits on the device itself.

In **AI on the HA**, the camera’s job is to light the meter, take a photo and deliver it. The Home Assistant add-on (or the same app on your own server) suggests reading areas during setup, then reads the digits and dials in subsequent photos. The host keeps the reading history and can publish accepted readings over MQTT.

![Water meter detail showing consumption, accepted readings and a photographed meter face with its reading regions](docs/screenshots/meter-history.png)

*The running app with a camera photograph of a printed meter face. Consumption and history are example data.*

## Install in Home Assistant

1. Use the Home Assistant button at the top of this page and confirm **Add**. The button adds this repository to your Home Assistant instance.
2. Once the release is available in the repository, open **AI on the HA**, choose **Install**, then **Start → Open web UI**.
3. To try it without a camera, choose **Add meter** and upload a clear JPEG of your meter. Review the reading areas and compare the preview with the digits in the photo.

Home Assistant offers subsequent add-on versions through this repository. For a test installation built directly from a checkout, use the [local installation guide](docs/guides/home-assistant.md). That package uses separate storage and is updated manually.

## Start with Docker Compose

On a Linux machine or a Mac with Docker and the Compose plugin, paste this block into a terminal. On **Proxmox VE**, run it inside a Linux VM with Docker installed. It selects the image for the Docker host and keeps readings in a persistent volume.

```sh
mkdir -p "$HOME/ai-on-the-ha" && cd "$HOME/ai-on-the-ha" &&
curl -fsSLo compose.yaml https://raw.githubusercontent.com/akuehlewind/ai-on-the-ha/main/compose.yaml &&
(
  case "$(docker info --format '{{.Architecture}}')" in
    x86_64|amd64) export METER_ARCH=amd64 ;;
    aarch64|arm64) export METER_ARCH=aarch64 ;;
    *) echo "Start Docker on a supported 64-bit x86 or ARM host first."; exit 1 ;;
  esac
  if ! grep -qs '^METER_ARCH=' .env; then
    printf '\nMETER_ARCH=%s\n' "$METER_ARCH" >> .env || exit 1
  fi
  docker compose up -d --wait
)
```

Open [AI on the HA](http://127.0.0.1:8099). For the first sign-in, save the key locally with the command below, then select **Choose key file** and open `meter.key`.

```sh
(umask 077 && docker compose exec -T meter cat /data/workbench/api-token > meter.key)
```

**Remote server or Proxmox VM:** Run the following on your own computer, replacing `user@server` with the VM’s SSH login. Keep the SSH session open while using the app, then open the same local link and choose the copied key.

```sh
(umask 077 && ssh user@server 'cat ai-on-the-ha/meter.key' > meter.key) &&
ssh -N -L 8099:127.0.0.1:8099 user@server
```

See the [standalone guide](docs/guides/standalone.md#docker-compose) for camera network access, MQTT, backups and updates.

## From a photo to the first reading

1. **Add a meter.** Choose **Water**, **Gas**, **Energy** or **Generic meter**, then set the name and unit. Upload a JPEG to try calibration, or select a camera. The firmware wizard guides you through preparing and flashing a supported board over USB.
2. **Get a clear reference photo.** Adjust the mount and lighting until every digit is visible. Rotate or mirror the image in the editor and take another photo if needed.
3. **Check the reading areas.** Review the suggested frames, assign each digit or pointer to its place value, and compare the complete preview with the physical register. Save your setup.
4. **Choose a capture interval.** Use the meter history to review accepted readings and consumption over time. An unreadable photo and a period of zero consumption have different meanings.
5. **Connect Home Assistant sensors.** Enable MQTT publication in Settings and configure the broker. Accepted readings are published automatically. If the broker goes offline, delivery is retried.

[Camera setup and MQTT guide](docs/guides/camera.md) · [Run the standalone app](docs/guides/standalone.md)

## Inside the app

![Reading-area editor with individual frames around the digit wheels and circles over the four pointer dials](docs/screenshots/reading-areas.png)

The calibration view uses the same photographed test target. Both screenshots show the English interface. The app offers 37 language and regional options and follows your browser’s language by default. To switch, select a language by its native name in the top bar.

- **Recognition.** Configure mechanical digit wheels, seven-segment displays and pointer dials. Adjust regions and review uncertain results against the photo. Accuracy depends on the meter face, lighting and mount.
- **History and consumption.** Browse usage by day, week, month or year. Inspect accepted readings, set an initial value and correct a reading when needed.
- **Camera management.** Inspect connection and firmware status, capture a new test photo, and prepare USB or optional wireless firmware updates. App and camera firmware are versioned separately.
- **Local storage.** Photos, configuration and readings live in the app data directory. Photo retention is configurable. Backups can contain camera keys and saved network credentials. [Backup and restore guide](docs/guides/home-assistant.md#offline-data-migration)

## Hardware and release status

| Component | Current scope |
| --- | --- |
| Home Assistant | Add-on images target 64-bit ARM (`aarch64`) and x86 (`amd64`). The release workflow builds and starts both images. |
| Camera | Firmware profiles for the AI Thinker-style ESP32-CAM with OV2640 and the Seeed Studio XIAO ESP32S3 Sense. Verify your board and pinout before flashing. |
| USB setup | Browser-based flashing requires a browser with Web Serial and a trusted connection or localhost. The first flash erases the board. Firmware preparation needs internet access for the toolchain. |
| Meter qualification | Experimental. Long-term accuracy on installed meters has yet to be verified. See the [release criteria](docs/guides/releasing.md) for what is measured. |

## Development and support

[Contributor setup and tests](CONTRIBUTING.md) · [Release process](docs/guides/releasing.md) · [Report a bug](https://github.com/akuehlewind/ai-on-the-ha/issues) · [Report a security issue privately](SECURITY.md)

Project code is distributed under the [MIT License](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for artwork and dependencies.
