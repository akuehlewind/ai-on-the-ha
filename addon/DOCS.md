# Set up AI on the HA

## First reading

Open the app through Home Assistant. Use **Add meter** to start with a JPEG or choose experimental USB installation. Check your ESP32-CAM pin layout first. Installing over USB erases the camera. Connect the USB base to the browser computer. The first build downloads compiler tools. Keep downloaded firmware private because it contains Wi-Fi credentials.

## Configuration

- Set **Camera networks** to the allowed private IPv4 networks, separated by commas. Prefer a single reserved camera address such as `192.168.10.42/32`. Leave empty to block network capture.
- Wait for automatic discovery after installation. If it fails, choose **Connect camera** and enter the address. Check a photo before enabling scheduled capture. New photos are evaluated after you save a profile. Check estimates manually.
- **keep_per_meter** defaults to 3. Choose 1, 3 or 10 photos per meter. Cleanup runs after captures, on startup and hourly. The active reference and latest successfully read photo remain available. Older JPEGs are removed while readings and teaching features are retained. Change this limit in the add-on options.
- For MQTT Discovery the app can use the broker registered with Supervisor. To override it set `mqtt_host`, `mqtt_port`, `mqtt_user` and `mqtt_password`. Enable `mqtt_tls` for a TLS broker. Use a trusted private network for plain MQTT.

In **Meter settings**, review the digit and dial frames on the reference photo. Compare the preview with the meter face, save the reading areas, then choose a capture interval for automatic readings. With MQTT configured, the latest accepted value is sent automatically. If the broker is unavailable, the server retries with increasing delays up to five minutes. A newer accepted reading takes precedence.

The app stores images, database state and device keys under `/data`. Protect backups. App updates leave camera firmware unchanged.

Open the language menu at the top and choose a language by its native name. **Automatic** follows your browser’s preferred languages and falls back to English. The browser remembers a manual choice when storage is available.

The optional local host USB build also offers **Install via Home Assistant** after preparation. Confirm that only the intended ESP32-CAM is attached to the indicated port before erasing it. A completed write still requires a camera connection and a successful test photo.

After a successful USB write, wait for the test photo. If several meters share the camera, choose the correct meter before connecting. Each successful test stores a photo in its history. Inspect the digits and reflections, then choose **Open reading areas** to calibrate on that image. Exposure hints are approximate.

## Lighting and updates

Under **Meter settings → Light and picture**, enable the light in a dark enclosure. Choose **Save and take photo**. Adjust brightness, contrast and sharpness before calibrating. Adjustable light intensity requires camera firmware 0.1.0-alpha.2 or later.

Under **Cameras**, choose **Update firmware** for a paired camera with an older version. Keep it powered until the server verifies its version and test photo. A failed transfer can require USB recovery. Test a manual update before enabling **Automatic updates**. Choose a daily start time and verify the time zone. The app can start during the following hour until midnight, including immediately if you save within that window.

Automatic installation is off by default. It requires storing Wi-Fi credentials in an owner-only plaintext file under the app data directory. Backups can include that file. Forgetting the credentials disables future scheduled updates.
