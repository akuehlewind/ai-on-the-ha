# Run the development workbench

This is an unreleased application workbench, not a qualified meter reader. It supports device/meter setup, uploaded JPEG images, optional isolated-LAN HTTP snapshots, visual regions, experimental reading previews, image diagnostics and audited manual baseline values. See [camera commissioning](commissioning.md) for experimental USB installation, encrypted capture and automatic MQTT publishing of valid readings. Saved profiles generate automatic estimates. Readings accepted by the plausibility checks can be published automatically.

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

The optional flag works only on 127.0.0.1 outside Home Assistant. It permits encrypted pairing for provisioned devices and subsequent native captures. It enables [wireless firmware updates](device-updates.md) for paired cameras. HTTP snapshots still require an explicit network. Explicit METER_CAMERA_NETWORKS restrictions take priority. Use the same flag on restart or configure a /32 for the camera. Stop the foreground launcher with Ctrl+C. Keep the workbench running for scheduled photos. Home Assistant and MQTT are optional for these tests.

Keep the local database and device keys together when moving to Home Assistant. A fresh installation has different keys. See [offline migration](local-package.md#offline-data-migration).

## First image

1. In standalone mode, connect using your local token. The Home Assistant package uses the existing ingress session.
2. Choose **Add meter**, its type and unit, then connect a camera.
3. Take a photo with the assigned camera.
4. Draw one area per digit or dial. Select the corresponding position in the example number beside the photo. For 27.4 choose tens, ones and tenths. Use the plus and minus controls to move or resize a frame, then choose **Use frame**. Save the profile.
5. Select **Check image** to inspect the crops and try a reading.
6. Optionally enter a human-confirmed baseline with an optional note.

## Check a reading

- **Mechanical digit** — Frame a single complete numeral with a little background. Use **Teach digit** to label clear examples. Select **Forget** to remove a label. All mechanical areas in this profile share the examples, so use a consistent typeface. A label can match its own photo. Test on a different photo before judging accuracy.
- **Seven-segment digit** — Include the entire cell, even for narrow digits like 1. Leave a plain border and exclude decimal points. The minimum cell is 30 × 50 pixels.
- **Red pointer dial** — Center a ten-position dial in a square crop. Enter the angle of zero in clockwise degrees from twelve o'clock, then select the direction in which numbers increase. The reader uses the last crossed tick and skips uncertain transitions.

Keep the camera fixed. Check a fresh capture in the meter settings. A question mark means the area could not be read. Missing or duplicate decimal positions prevent a complete estimate. Reflections, partial digits, movement and unfamiliar fonts can still cause wrong estimates.

Labels and compact pixel templates stay in the local database. Each saved profile revision starts with an empty set of examples, with a limit of 200 per revision. Previous examples remain tied to their old revision. The preview never writes a baseline or publishes a sensor.

## Optional bench camera

Configure `METER_CAMERA_NETWORKS` as a comma-separated allowlist of camera IPv4 networks, preferably a single device `/32`. Example: `192.168.10.42/32`. Restart the server after changing the environment. Configure the corresponding camera snapshot URL in the UI. Redirects and hostnames are not supported.

The HTTP capture path is for an explicitly allowed isolated bench camera only. It does not authenticate the device or prove image freshness. Camera settings under Photo storage keep 1, 3 or 10 recent photos per meter (default 3), plus the active reference and latest successful reading image. Cleanup releases JPEGs after processing while keeping reading history. The default firmware configuration uses an encrypted native API; the HTTP camera endpoint must be explicitly opted into in the generator. See the [commissioning guide](commissioning.md).

## Tests and review

```sh
.venv/bin/python scripts/check.py
```

After building the frontend, run `npm --prefix frontend test` with Chrome installed locally. The tests start an isolated server, exercise the guided setup and image controls, and check the offline concept. CI uses Playwright Chromium. Hardware, Home Assistant installation, cross-architecture container execution and firmware flashing need separate physical evidence; passing local tests does not establish those claims.

## Home Assistant distribution

See [release preparation](releases.md) for generated add-on metadata and the normal HA update path. No GitHub repository or release has been published by this implementation task. The first proposed candidate version is `0.1.0-alpha.1`.

## Compensating for small shifts

If automatic alignment fails, use **Add fixed landmark** beside the warning on the photo to frame two separate, distinctive stationary markings. Use 12–96 pixels per side, keep clear of digits and moving pointers and place the boxes far apart. Add at least one digit or dial. Landmarks are optional and count toward the 16-area limit.

Save the profile and check a new camera capture. The settings show the current photo with the saved areas at their matched positions. Select a frame or digit to adjust it on that photo. A missing, ambiguous or inconsistent match prevents an estimate. Check mounting, lighting and camera orientation. The current algorithm handles translations up to 12 pixels per axis. It does not correct rotations.

## Daily use

Open **Overview** for consumption charts across your meters. The period applies to every chart and covers the last 24 hours, 7 days or 30 days. An empty chart shows a grey placeholder without values. Open **Meters** to browse devices and choose an individual meter for its readings and settings. The chart groups changes by the later reading into hourly or daily intervals. Two usable readings within the selected period are required. Missing data is distinct from zero consumption. Decreases and unreadable photos break the series. Camera estimates use the current profile and remain unverified. A confirmed review replaces the matching estimate. Manual entries appear in confirmed history.

Open **Meter settings** for photos, light, calibration and the capture schedule. **Switch to classic** restores the earlier appearance in this browser while keeping the current navigation.

## Reading setup

Open **Meter settings → Open reading setup**. Start with a captured or uploaded reference photo. Use **Straighten photo** before drawing the first frame. The saved angle is applied to subsequent photos by the reading pipeline.

Select a position in the digit strip, choose the wheel, digital display or dial type, and draw its frame on the photo. Click an empty part of the photo to clear the selection. Use the plus buttons to add whole or decimal positions. Drag positions horizontally to reorder their frames, or use Alt and the arrow keys. Removing a position shifts the remaining frames on that side toward the decimal separator. Use **Undo removal** to restore the previous arrangement before making another change. Missing whole positions and gaps must be marked before saving. Trailing decimal positions are optional.

Click a frame to refine its geometry or configure a fixed landmark. Save the profile, then check a photo before relying on scheduled estimates.

Changing the angle after drawing requires confirmation and clears the draft frames. A saved profile remains active until you save the replacement.
