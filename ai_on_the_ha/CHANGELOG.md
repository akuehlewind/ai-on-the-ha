# Changelog

## 0.1.0-alpha.8

- Reading areas are now found in dark, tinted and unevenly lit photos. Previously the app could miss the digits and dials or place the frames next to them.
- The camera can sit at any angle. **Detect reading areas again** turns the photo upright by itself, also on meters with saved reading areas. Check the result and accept it. Saved areas stay unchanged until then.
- Digit wheels with narrow, square numerals are read more reliably. A zero could previously be read as a one.
- For a new meter, the app corrects the light by itself when the first photos are almost black or overexposed. Settings you choose yourself are kept.
- With accepted suggestions, new photos are aligned with the saved one if the camera is turned or removed and put back. If a photo cannot be aligned, no reading is recorded from it.
- **Take new photo** no longer waits for a background download that started just before it. The photo could be delayed by more than a minute.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- Known limitation: Detection was checked with photos of one physical water meter and with generated images. The automatic light correction was only tested with a simulated camera.

## 0.1.0-alpha.7

- Meters can now be used in Home Assistant's **Energy** dashboard. Their sensors previously showed the current value but had no long-term statistics. This applies to sensors published over MQTT.
- Existing sensors keep their entity IDs. They gain statistics with the first accepted reading after the update. The first statistics can take up to an hour to appear. Consumption from before that is not added afterwards.
- In the firmware update settings, the daily time and time zone no longer overlap on small screens.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- Known limitation: The statistics were checked with automated tests, not yet with a physical meter in the Energy dashboard.

## 0.1.0-alpha.6

- After a new photo in **Meter settings**, the app suggests reading areas when the saved ones no longer fit, for example because the camera moved. Your saved areas stay in use until you accept the suggestions. A rotated photo without reading areas is now also checked again after each new photo.
- The dialog for wireless camera updates closes by itself when the update has succeeded, and the page shows a confirmation.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- Known limitation: The app cannot suggest a digit or dial that is cut off in the photo. Move the camera so that the whole register is visible, then check the assigned positions before accepting.

## 0.1.0-alpha.5

- **Install the new camera firmware over USB once.** Camera firmware 0.1.0-alpha.7 fixes slow and failed photos on the ESP32-CAM. The sensor's clock disturbed the camera's own Wi-Fi and now only runs while a photo is taken. Under **Cameras**, open **More camera actions** and choose **Prepare USB firmware**. Meters, readings, photos, settings and pairing are kept.
- With older camera firmware, a wireless update can fail because of the same interference. The camera then normally keeps its previous firmware. Later updates work over Wi-Fi.
- **Take new photo** no longer waits for a background download from the camera. With the new firmware, photos appeared within three seconds in tests on one AI Thinker ESP32-CAM on Wi-Fi channel 11.
- Known limitations: The first photos after a camera restart can be darker or tinted. The firmware for the XIAO ESP32S3 Sense was compiled but not tested on a board.

## 0.1.0-alpha.4

- New cameras with a supported light illuminate the first setup photo. Existing cameras retain their light settings.
- Photo requests take priority over background connection checks. Setup retries a connection that drops immediately and can reuse a previously paired camera address across routed networks.
- Slow or incomplete photos produce transfer timings in the add-on log. Reading area suggestions refresh after rotating or mirroring the image.

## 0.1.0-alpha.3

- Camera firmware builds now use one compiler worker to leave more CPU time for Home Assistant. The first build still downloads tools and compiles the camera software.
- Later builds reuse compiled SDK components. Each camera still gets its own Wi-Fi and pairing settings. The add-on update does not require reflashing your cameras.
- Firmware setup now warns before the build if the camera network needs to be allowed. The setup guide explains how to resume after flashing.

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
