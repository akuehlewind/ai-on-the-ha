<div align="center">
  <img src="addon/icon.png" width="88" height="88" alt="AI on the HA logo">
  <h1>AI on the HA: read your water, gas or electricity meter with a camera in Home Assistant</h1>
  <p>A Home Assistant add-on that turns photos from an ESP32-CAM into meter readings. It runs on your own hardware, without a cloud service.</p>
  <p>
    <a href="https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fakuehlewind%2Fai-on-the-ha"><img src="https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg" alt="Add this app repository to Home Assistant"></a><br>
    <small>For Home Assistant OS on 64-bit ARM or x86. See <a href="#install-in-home-assistant">installation and updates</a>.</small>
  </p>
</div>

[![Checks](https://github.com/akuehlewind/ai-on-the-ha/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/akuehlewind/ai-on-the-ha/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Project status: early stage](https://img.shields.io/badge/status-early%20stage-orange)](docs/guides/releasing.md)

**Early stage.** The project is still young and looking for testers. Compare the readings with your physical meter, and don't rely on them for billing. See the [add-on changelog](ai_on_the_ha/CHANGELOG.md) for the version offered in Home Assistant and what changed.

**Other installation options:** [Docker Compose and Proxmox VE](#start-with-docker-compose).

**Is it for you?** You have a water, gas or electricity meter without a smart interface and want its reading and consumption in Home Assistant. A small camera in front of the meter is enough. The meter itself stays unchanged.

## Setup in a nutshell

**What you need**

- Home Assistant OS on 64-bit ARM (for example a Raspberry Pi 4 or 5) or x86.
- An AI Thinker–style **ESP32-CAM with an OV2640 camera and an ESP32-CAM-MB USB base**. A blank board is fine.
- A USB data cable and a computer with Chrome, Edge or Firefox (151 or newer) for the first installation. Some USB cables only charge and don't work.
- A 2.4 GHz Wi-Fi network that reaches the meter, and a USB power supply for the camera.
- An MQTT broker, such as the Mosquitto broker app, if you want the readings as sensors in Home Assistant.

**What happens**

1. **Install the app** in Home Assistant. See [Install in Home Assistant](#install-in-home-assistant).
2. **Plug in the camera.** Choose **Add meter → Set up a new camera over USB** and enter your Wi-Fi details. The app builds the firmware, installs it and takes a test photo.
3. **Point the camera at your meter.** The app turns the photo upright, finds the digits and dials and shows the value it read. Compare it with your meter and save. From then on the app reads the meter automatically.

<p>
  <img src="docs/hardware/water-meter-housing.webp" height="200" alt="Black 3D-printed camera housing mounted over the blue water meter on a water pipe">
  <img src="frontend/src/assets/esp32-cam-mb.jpg" height="200" alt="ESP32-CAM board with its OV2640 lens and USB base">
</p>

**No camera yet?** Try the app with a [virtual camera](docs/guides/virtual-camera.md). It draws a meter and takes photos of it.

The housing holds the camera above the meter face at a fixed distance. To print the one shown here, see the [ESP32-CAM water meter housing on MakerWorld](https://makerworld.com/en/models/2362297-esp32-cam-water-meter-ai-housing-ai-on-the-edge#profileId-2584784). Check your meter’s diameter and mounting tabs against the model before printing.

Water and gas meters are the primary use cases. A water meter might show whole cubic metres on digit wheels and fractions on pointer dials. A gas meter might show the entire reading in one row of wheels. The app suggests a frame for each digit and pointer and its place in the reading. You can correct both.

The same editor works with electricity meters showing a kWh total and with other numeric displays that use digit wheels, seven-segment digits or pointer dials. For example, choose **Generic meter** for a machine's cycle counter and select **No unit**. You can also enter a custom unit.

Round instruments whose needle goes up and down, such as the pressure gauge on a compressor, have their own type, **Gauge with a needle**. See [Gauges with a needle](docs/guides/camera.md#gauges-with-a-needle). This type is experimental.

## How it differs from AI-on-the-edge-device

The name “AI on the HA” is a nod to [AI-on-the-edge-device](https://github.com/jomjol/AI-on-the-edge-device), which showed how an ESP32-CAM can photograph a meter and read its digits on the device itself.

In **AI on the HA**, the camera’s job is to light the meter, take a photo and deliver it. The Home Assistant add-on (or the same app on your own server) finds the reading areas during setup, then reads the digits and dials in subsequent photos. This happens on your own hardware, without a cloud service. The host keeps the reading history and can publish accepted readings over MQTT.

![Water meter in AI on the HA showing consumption, flow, valid readings and the latest photo with the detected values](docs/screenshots/meter-history.png)

*The running app with a generated picture of a meter. Consumption and history are example data.*

## Install in Home Assistant

1. **Add the repository.** Use the Home Assistant button at the top of this page and confirm **Add**. You can also open **Settings → Apps → Install app → ⋮ → Repositories** and add `https://github.com/akuehlewind/ai-on-the-ha`. Older Home Assistant versions call apps *add-ons*.
2. **Install the app.** Open **AI on the HA** in the app store and choose **Install**.
3. **Start the app** on the **Info** tab and choose **Open web UI**.
4. **Set up your camera and meter.** Choose **Add meter** and follow the steps. The first firmware build downloads its tools and can take a long time on a small Home Assistant system. Leave the app running.

**If the browser cannot access USB:** Browsers only allow this over HTTPS, not when you open Home Assistant through an address that starts with `http://`. The app tells you so before you start. Use your HTTPS address if you have one. Otherwise continue and follow the steps in the app, or see [Install without USB access in the browser](docs/guides/camera.md#install-without-usb-access-in-the-browser).

**If the camera is in a different network:** The app contacts cameras only in the home networks your Home Assistant is connected to. It detects these by itself. For a camera in another network, such as a separate network for smart devices, the app shows its address and asks you once to allow it. See [Camera in another network](addon/DOCS.md#camera-in-another-network).

### Water, gas and electricity in the Energy dashboard

The app publishes each meter as a sensor through MQTT. If you use the Mosquitto broker app with Home Assistant's MQTT integration, the app finds the broker by itself. The sensor appears after the first valid reading. Water and gas meters also get a sensor for the current flow. You can then select water, gas and electricity meters in the **Energy** dashboard. Statistics can take up to an hour to appear.

### Updates

Home Assistant offers new versions of the app under **Settings**. Everyone receives the same versions. Read the update notes, and create a backup before you update, because an older version may not be able to open data from a newer one. To return to an older version, restore the backup you made before the update.

Camera firmware is updated separately. Cameras with firmware 0.1.0-alpha.7 or newer keep working if you skip a firmware update. If an app update includes newer firmware, the app shows **Firmware update available** under **Cameras**. See [Update an installed camera](docs/guides/camera.md#update-an-installed-camera).

For a test installation built directly from a checkout, use the [local installation guide](docs/guides/home-assistant.md). That package uses separate storage and is updated manually.

## Start with Docker Compose

With Docker and Compose running on Linux or macOS, start the app with one command:

```sh
curl -fsSL https://raw.githubusercontent.com/akuehlewind/ai-on-the-ha/main/scripts/start-standalone.sh | sh
```

Open [AI on the HA](http://127.0.0.1:8099), select **Choose key file**, and open `~/ai-on-the-ha/api-token`. The [startup script](scripts/start-standalone.sh) selects the image for your Docker host and keeps readings in a persistent volume.

**Proxmox VE:** Use the [Community Scripts Docker helper](https://community-scripts.org/scripts/docker) to create a Docker container. Run the command above inside that guest. To open the app from another computer, follow [remote access](docs/guides/standalone.md#remote-access).

## From a photo to the first reading

1. **Add a meter.** Choose **Water**, **Gas**, **Energy**, **Gauge with a needle** or **Generic meter**, then set the name and unit. Set up a new camera over USB, or connect a network camera that delivers single JPEG pictures over HTTP at a local IP address. Video streams, HTTPS addresses and cameras that require a login are not supported.
2. **Get a sharp photo.** Adjust the mount until the whole register is sharp and completely visible, including every dial. If a dial is cut off at the edge of the photo, the decimal places of the reading can be wrong. The camera can sit at any angle. The app turns the photo upright and evens out the light.
3. **Compare the values.** The app shows the detected value above each digit and dial. Check the values and the decimal point against your meter. Correct a frame if needed, then choose **Looks right, start reading**.
4. **Let it run.** Saving starts automatic reading every five minutes. You can change the capture interval at any time. If a photo cannot be read, no reading is recorded from it.
5. **Check the first days.** Compare the readings with your meter from time to time, and use the history to review readings and consumption.

[Camera setup and MQTT guide](docs/guides/camera.md) · [Run the standalone app](docs/guides/standalone.md) · [Virtual camera](docs/guides/virtual-camera.md)

## Features

![Meter settings with the detected value above each digit wheel and each of the four pointer dials](docs/screenshots/reading-areas.png)

The meter settings with the same generated picture. Both screenshots show the English interface. The app offers 37 language and regional options and follows your browser’s language by default. To switch, select a language by its native name in the top bar.

- **Recognition.** Configure mechanical digit wheels, seven-segment displays and pointer dials. Adjust regions and review uncertain results against the photo. Accuracy depends on the meter face, lighting and mount.
- **History and consumption.** Browse usage by day, week, month or year. For water and gas, the day view also shows how fast it flowed. Inspect accepted readings, set an initial value and correct a reading when needed. Single readings are kept for 30 days, consumption for good.
- **Camera management.** Inspect connection and firmware status, capture a new test photo, and prepare USB or optional wireless firmware updates. App and camera firmware are versioned separately.
- **Local storage.** Photos, configuration and readings live in the app data directory. Photo retention is configurable. Backups can contain camera keys and saved network credentials. [Backup and restore guide](docs/guides/home-assistant.md#offline-data-migration)

## Hardware and release status

| Component | Current scope |
| --- | --- |
| Home Assistant | Home Assistant OS. App images target 64-bit ARM (`aarch64`) and x86 (`amd64`). The release workflow builds and starts both images. |
| Camera | Firmware based on ESPHome. AI Thinker-style ESP32-CAM with OV2640: used on a physical water meter. Seeed Studio XIAO ESP32S3 Sense: the firmware compiles but has not been tested on a board. Verify your board and pinout before flashing. |
| USB setup | Browser-based flashing requires Chrome, Edge or Firefox 151 or newer on a computer and an HTTPS connection or localhost. The first flash erases the board. Firmware preparation needs internet access for the toolchain. |
| Meter qualification | Experimental. Used on one water meter model so far. Recognition was also checked with photos of a second water meter and a gas meter, but not yet in daily use. Long-term accuracy has yet to be verified. See the [release criteria](docs/guides/releasing.md) for what is measured. |

## Frequently asked questions

**Can I read a gas meter or an electricity meter too?** Yes, if the meter shows its reading as digit wheels, seven-segment digits or pointer dials. Digits can be dark on light wheels or light on black ones, as on many gas meters. So far the app has been in daily use on one water meter model only. Recognition was also checked with photos of a second water meter and a gas meter, but not in daily use yet, so check the first readings carefully.

**Does it need a cloud service?** No. Photos are read on your Home Assistant system or your own server. Internet access is needed to install the app and to download the tools for the camera firmware.

**Can I use a camera I already have?** Yes, if it delivers single JPEG pictures over HTTP at a local IP address without a login. Video streams are not supported.

**Can I reuse the ESP32-CAM from an AI-on-the-edge-device setup?** Yes, if it is an AI Thinker–style board with an OV2640 camera. You install the new camera firmware over USB, which erases the old software on the board.

**Can I run it without Home Assistant OS?** Yes. Use the [Docker image](#start-with-docker-compose). It can send the readings to Home Assistant through MQTT.

## Development and support

**Found a problem or tested another meter?** [Open an issue](https://github.com/akuehlewind/ai-on-the-ha/issues/new/choose). Include the app version, the camera board and what you expected. **Settings → Download diagnostics** in the app creates a report with versions and counts only. If a meter is read wrongly, **Collect photos for diagnostics** under **Settings → Diagnostics** gathers photos and results for a week. Share that file only privately, because it contains your readings and photos. Issues are public, so remove serial numbers, addresses, Wi-Fi details and private readings from photos and logs.

[Contributor setup and tests](CONTRIBUTING.md) · [Release process](docs/guides/releasing.md) · [Report a bug](https://github.com/akuehlewind/ai-on-the-ha/issues) · [Report a security issue privately](SECURITY.md)

Project code is distributed under the [MIT License](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for artwork and dependencies.
