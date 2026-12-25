# Run standalone

## Local setup

Use Python 3.13 and Node.js 24 or newer. From the repository root:

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
npm ci --prefix frontend
npm run build --prefix frontend
.venv/bin/python scripts/server.py
```

Open `http://127.0.0.1:8099`. The launcher creates an API token in `.data/api-token` with owner-only permissions. Select **Choose key file** and open `.data/api-token` in the project folder. On macOS press Command + Shift + Period to show hidden folders. Keep this file private. Alternatively provide `METER_API_TOKEN` through the process environment. The browser stores it in session storage only. Local data lives in `.data` by default; `METER_DATA_DIR` changes this location.

For frontend development, run the backend plus `npm run dev --prefix frontend`. The Vite proxy forwards API calls to port 8099.

## USB test without Home Assistant

For an existing development checkout, make sure ESPHome 2026.11.3 is on the launcher's PATH. Keep it separate from the backend Python environment. Start one instance from the project root.

```sh
.venv/bin/python scripts/server.py --local-camera
```

Open [the local app](http://127.0.0.1:8099/) in desktop Chrome or Edge. Choose the key file as described above. The camera uses onboard flash for firmware and PSRAM for image buffering. Leave the microSD slot empty. There is no offline photo queue. Keep the token and downloaded firmware private.

1. For a network camera, choose **Connect an existing camera** and enter its snapshot address.
2. For USB installation, use a spare ESP32-CAM or back up its existing firmware and configuration. Verify the AI Thinker pin layout and OV2640 first. Flashing erases the existing firmware. The USB base needs a data cable.
3. Choose **Add meter**, select the type and unit, name the meter, then select **Install over USB** and **This computer**. Supply the camera's 2.4 GHz Wi-Fi credentials and build the firmware. Building alone does not write to the board.
4. Choose **Flash via USB** only when ready to erase the board. Select the corresponding serial port. If no port appears, compare `ls /dev/cu.*` on macOS with the adapter unplugged and plugged in. Check the cable, USB base and driver before continuing.
5. Keep the board powered. Wait for address detection and the encrypted test photo. For an already installed camera, open **Connect camera**. If discovery fails, choose **Restart and find via USB** or enter the private address manually. The server must be able to reach the camera on TCP 6053. After verification, inspect the photo and open the reading areas.

The optional flag works only on 127.0.0.1 outside Home Assistant. It permits encrypted pairing for provisioned devices and subsequent native captures. It enables wireless firmware updates for paired cameras. HTTP snapshots still require an explicit network. Explicit METER_CAMERA_NETWORKS restrictions take priority. Use the same flag on restart or configure a /32 for the camera. Stop the foreground launcher with Ctrl+C. Keep the workbench running for scheduled photos. Home Assistant and MQTT are optional for these tests.

Keep the local database and device keys together when moving to Home Assistant. A fresh installation has different keys. See [offline migration](home-assistant.md#offline-data-migration).
