# Camera commissioning and confirmed readings

This is an experimental path for the classic 4 MB ESP32-CAM with an AI Thinker pin layout and OV2640. The USB base supplies power and serial access. Verify the pin layout and keep a recovery copy of existing firmware before overwriting a camera. The board and USB base still need physical qualification.

## First installation

1. Use the packaged compiler or install ESPHome 2026.11.3 separately on the server and put its executable on PATH. The first compile downloads a toolchain and requires storage and internet access. Use localhost or a trusted HTTPS session for setup.
2. Open **Add meter**, choose the type, unit and name and select **Install over USB**. Select **This computer** or **Home Assistant** to match the cable location. The host option requires a configured serial port. Enter the camera's 2.4 GHz Wi-Fi credentials. Builds run one at a time. Leave the app running. Reopen **Prepare firmware** to see a job in progress.
3. Attach the USB base to the computer running the browser. Choose **Flash via USB**, confirm the erase and choose the correct serial port. A browser with serial access is required. If the browser or embedded page blocks access, use **Download firmware** and a trusted local installer for a merged factory image at offset zero. The default package has no host USB access. A [custom local build](local-package.md) can provide one dedicated port for experimental installation.
4. Allow the camera network in the app settings or use the standalone loopback test mode. The server needs access to TCP 6053. A DHCP reservation helps keep the address stable.
5. Keep USB connected during restart. The browser reads the Wi-Fi address from the boot messages. If unavailable, the server resolves the generated device name via mDNS. The app attempts an encrypted test photo automatically. If discovery fails, choose **Restart and find via USB** on a computer with the camera attached, or enter its private IPv4 address. When several meters share a camera, choose which one will receive the test photo. The server checks the encrypted API on port 6053, the expected node and project names, the device MAC and a decoded JPEG. A successful connection binds the MAC and takes precedence over an existing HTTP source. Use **Check connection** after an address change. If a freshly flashed camera is already assigned, confirm the transfer to the new setup. The previous meter and captures are kept, and its capture schedule is paused.
6. Inspect the test photo. Adjust the camera and choose **Take another photo** as needed. Each attempt that returns a valid image saves it to the selected meter’s history. Choose **Use photo and mark reading areas** to calibrate on that exact frame. Set the interval and enable the schedule once the image is usable. Keep an eye on available storage. Choose 1, 3 or 10 photos per meter in storage settings. Older JPEGs are cleaned up automatically while reading history is preserved.

Build percentages are estimates based on compiler milestones, elapsed time and the previous successful build on this server. The first estimate assumes three minutes. A slow toolchain download can take longer. USB write progress uses transferred bytes. Address discovery and camera verification have no reliable percentage.

The USB process checks the chip family. Only a verified photo completes pairing. The camera card shows the last observed firmware version and check time. Check the camera again if its state is uncertain.

## Generic counters

Choose **Generic meter** for a cumulative numeric display, such as a machine’s operating hours or completed cycles. Give it a name and select its displayed unit, select **No unit** for a plain count, or select **Custom** to enter a unit. The selected unit labels the readings and chart directly. Reading areas support the same digit wheels, digital digits and pointer dials as the other meter types.

Set **Maximum increase per hour** in meter settings to suit the device. A decreasing value fails the counter plausibility check. For example, an LCD showing total operating hours fits this mode, while an LCD showing the current room temperature requires a different measurement mode. MQTT Discovery uses the configured name and unit for a generic sensor and leaves its device class unspecified.

## Light and picture

After pairing, open **Meter settings → Light and picture**. In a dark enclosure enable the light and choose **Save and take photo**. Inspect the new image before marking digits. The same settings apply to scheduled photos. Start with moderate intensity where available and reduce it if the glass reflects the LED.

The light defaults to off. Firmware 0.1.0-alpha.1 supports off or full power. [Upgrade](device-updates.md) to 0.1.0-alpha.2 for adjustable intensity. The camera has a five-second shutoff. With firmware 0.1.0-alpha.3 the camera waits for a fresh frame after exposure settles. The server requires the first JPEG packet during illumination, switches off the LED, and allows the rest of the JPEG to arrive separately. Earlier firmware uses two frame requests within the original light window. The server sends an off command after an error. Verify actual illumination, exposure and shutoff on the board before unattended use.

Brightness, contrast and sharpness are server-side adjustments applied before storage and recognition. Start at 100% for each. Existing images remain unchanged. After substantial changes, check saved reading areas and training samples against a fresh photo.

## Photo checks

The connection dialog uses one encrypted snapshot per attempt and checks the linked meter before contacting the device. It saves the frame through the regular capture pipeline. The whole-frame luminance mean below 35 or above 225 on a 0–255 scale triggers an exposure hint. Otherwise a standard deviation below 15 suggests low contrast. These provisional hints cannot establish focus, freshness or digit accuracy. They never confirm or publish a reading. The IP-only connection endpoint still checks a frame without saving it.

## Privacy and recovery

Wi-Fi credentials are submitted to the server and embedded in each binary. The compiler runs in a private temporary directory. The server discards compiler output and removes the workspace after normal completion or cancellation. A hard crash can leave temporary files. Factory downloads expire after 30 minutes or on restart. A downloaded copy remains sensitive until removed. Never publish firmware binaries or credentials.

Choosing to remember Wi-Fi details stores a private password file for updates. See [update preferences](device-updates.md). The app keeps per-device API and fallback access keys in the private `device-keys` directory under its data root. Protect backups like network passwords. Restoring those keys preserves pairing. Losing the keys requires USB installation again. Refreshing a browser never initiates a flash.

## Home Assistant MQTT Discovery

In standalone mode, open **Settings** and enter the MQTT broker host, port, optional credentials and TLS preference. Test the connection and save it. The connection applies to all meters. Existing environment configuration is used until settings are saved in the UI. In the Home Assistant add-on, configure the broker in the add-on options, or leave the host unset to use a broker registered with Supervisor.

With MQTT enabled, the server publishes the latest valid reading for each meter automatically. Home Assistant Discovery uses the meter name and a stable identifier based on the meter ID. Discovery configuration is retained on `homeassistant/sensor/ai_on_the_ha_<meter-id>/config` and state on `ai_on_the_ha/<meter-id>/baseline`. A successful connection test checks broker access. Confirm entity discovery in Home Assistant.

## Hardware acceptance before release

- Flash a spare module over USB. Record board revision, camera, flash size, USB base and host browser. Check reset and recovery after a cancelled installation.
- Confirm the expected camera identity, Wi-Fi reconnect and image quality across power cycles. Test two cameras, denied network access, an invalid key and an unavailable camera.
- Compare real photos with human readings through digit and dial transitions. Measure image storage growth, capture duration, lighting and failures over a full day.
- Check retained state and entity identity in a real Home Assistant installation after a broker restart. Confirm estimates cannot appear as confirmed readings.
- Follow the [update checks](device-updates.md) and [host upgrade procedure](releases.md) before publishing.
