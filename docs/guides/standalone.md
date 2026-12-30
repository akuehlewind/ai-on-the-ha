# Run standalone

## Docker Compose

Install Docker Engine with Compose or Docker Desktop on a 64-bit x86 or ARM machine. On Proxmox VE, use a Linux VM with Docker and run the following commands **inside the VM**. Home Assistant is optional.

1. In a new directory, download the [Compose file](../../compose.yaml) as `compose.yaml`. The image version is pinned so restarts use the same release.
2. On a 64-bit ARM host (including a 64-bit Raspberry Pi), add `METER_ARCH=aarch64` to a file named `.env` next to `compose.yaml`. x86-64 uses the default.
3. Start the service and copy its generated sign-in key to a private file:

   ```sh
   docker compose up -d --wait
   (umask 077 && docker compose exec -T meter cat /data/workbench/api-token > api-token)
   ```

   If the app is still starting, wait for the startup message in `docker compose logs meter` and repeat the key-copy command.
4. Open [the app](http://127.0.0.1:8099) and select **Choose key file**. Choose `api-token`. The app only accepts a file with this name. You can also paste its contents. For a remote server or VM, run `ssh -L 8099:127.0.0.1:8099 user@server` on your computer, replacing `user@server` with your SSH destination. Copy the key file privately to that computer and open the same local address.
5. Choose **Add meter**. When the app connects to the camera, it shows the address and asks you to allow it. To allow a whole network in advance, add e.g. `METER_CAMERA_NETWORKS=192.168.1.0/24` to `.env` and apply it with `docker compose up -d`. For smart-home integration, enable MQTT in **Settings** and enter a broker address reachable from the container.

The named volume holds the readings, camera credentials and sign-in key. Keep the Compose directory name stable. To back up, stop the service and copy the volume contents before restarting. To update, back up first, select the new release tag in the Compose file, then run `docker compose pull` and `docker compose up -d`. To stop and retain the data, run `docker compose down`.

## Remote access

The default port is bound to the Docker host's loopback interface. With SSH access to the VM, container or server, run these commands on your own computer, replacing `user@server` with its SSH login:

```sh
(umask 077 && scp user@server:ai-on-the-ha/api-token ./api-token)
ssh -N -L 8099:127.0.0.1:8099 user@server
```

Keep the tunnel open, visit [the local address](http://127.0.0.1:8099), and select the copied key. The startup script creates the key file in the home directory of the account that ran it, under `ai-on-the-ha`.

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

1. For a network camera, choose **Add meter**, select **Network camera** and enter its snapshot address. It must deliver a single JPEG over HTTP at a private IPv4 address, without a login.
2. For USB installation, use a spare ESP32-CAM or back up its existing firmware and configuration. Verify the AI Thinker pin layout and OV2640 first. Flashing erases the existing firmware. The USB base needs a data cable.
3. Choose **Add meter**, select the type and unit, name the meter, then select **Set up a new camera over USB** and **This computer**. Supply the camera's 2.4 GHz Wi-Fi credentials and build the firmware. Building alone does not write to the board.
4. Choose **Flash via USB** only when ready to erase the board. Select the corresponding serial port. If no port appears, compare `ls /dev/cu.*` on macOS with the adapter unplugged and plugged in. Check the cable, USB base and driver before continuing.
5. Keep the board powered. Wait for address detection and the encrypted test photo. For an already installed camera, open **Connect camera**. If discovery fails, choose **Find via USB** or enter the private address manually. The server must be able to reach the camera on TCP 6053. After verification, inspect the photo and open the reading areas.

The optional flag works only on 127.0.0.1 outside Home Assistant. It permits encrypted pairing for provisioned devices and subsequent native captures. It enables wireless firmware updates for paired cameras. HTTP snapshots still require an explicit network. Explicit METER_CAMERA_NETWORKS restrictions take priority. Use the same flag on restart or configure a /32 for the camera. Stop the foreground launcher with Ctrl+C. Keep the workbench running for scheduled photos. Home Assistant and MQTT are optional for these tests.

Keep the local database and device keys together when moving to Home Assistant. A fresh installation has different keys. See [offline migration](home-assistant.md#offline-data-migration).
