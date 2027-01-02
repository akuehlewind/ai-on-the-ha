# Set up AI on the HA

## First reading

1. Open the app through Home Assistant and choose **Add meter**. Select the type, name and unit.
2. Choose **Set up a new camera over USB** for a new ESP32 camera. Check first that your board matches the picture. Installing erases the board. Connect it with a USB data cable to the computer that runs the browser. USB access needs Chrome, Edge or Firefox 151 or newer and an HTTPS connection. Without it, download the firmware and follow the [camera guide](https://github.com/akuehlewind/ai-on-the-ha/blob/main/docs/guides/camera.md#install-without-usb-access-in-the-browser).
3. Enter your 2.4 GHz Wi-Fi details and build the firmware. The first build downloads its tools and can take a long time on a small system. Keep downloaded firmware private because it contains your Wi-Fi password.
4. Wait for the test photo. Adjust the camera until the whole register is sharp and completely visible, including every dial, then choose **Use photo and mark reading areas**. If a dial is cut off at the edge of the photo, the decimal places of the reading can be wrong.
5. The app turns the photo upright, finds the digits and dials and shows the detected values. Compare them and the decimal point with your meter, then choose **Looks right, start reading**. This starts automatic reading every five minutes. You can change the capture interval at any time.

Compare the readings with your meter during the first days. If a photo cannot be read, no reading is recorded from it.

If the camera is turned or moved later, the app aligns new photos with the saved one as long as the whole register is visible. If this fails, choose **Take new photo** and **Detect reading areas again** in **Meter settings**. Your saved areas stay in use until you save new ones.

## Try it without a camera

Choose **Add meter → Virtual camera for trying out**. The app then draws a meter and takes photos of it. Everything about it is marked with **Test**, and Home Assistant receives nothing from it unless you allow it. See the [virtual camera guide](https://github.com/akuehlewind/ai-on-the-ha/blob/main/docs/guides/virtual-camera.md).

## Camera in another network

The app contacts cameras only in the home networks your Home Assistant is connected to. It detects these by itself, so you usually don't need to set anything. For this, the app has read access to system information of Home Assistant and only requests the network settings and the MQTT broker.

If your camera is in another network, the app shows its address and asks **Allow this camera?** when you connect it. Choose **Allow and connect**. This allows only this one address. The app asks again if the address changes, so a DHCP reservation helps. Deleting the camera also removes the permission.

To allow a whole network instead, open the **Configuration** tab and show the unused optional settings. Enter the network in `camera_networks`. If the address of the camera starts with `192.168.20.`, for example, enter `192.168.20.0/24`. Separate several networks with commas. Save and restart the app. Your entry replaces the detected networks. If you also use cameras in your home network, include it. Clear the entry to return to automatic detection.

## Sensors in Home Assistant

Readings are sent through MQTT. With the Mosquitto broker app and Home Assistant's MQTT integration, leave `mqtt_host`, `mqtt_user` and `mqtt_password` empty. The app then uses the broker registered with Home Assistant. The sensor appears after the first valid reading and can be used in the **Energy** dashboard for water, gas and electricity.

Water and gas meters also get a sensor for the current flow, in L/min for water and m³/h for gas. It is the average between the last photos, so a capture interval of 30 seconds or one minute follows changes faster than the usual five minutes. A shorter interval turns on the camera flash more often. You can add this sensor to the water or gas meter in the **Energy** dashboard as its flow rate. If several photos in a row are missing, the sensor becomes unknown until the flow can be measured again. On the meter page, the day view also shows the flow over the day. A tap that runs all the time stands out there more clearly than in the consumption per hour.

For another broker, set `mqtt_host`, `mqtt_port`, `mqtt_user` and `mqtt_password`, and enable `mqtt_tls` for a TLS connection. Use plain MQTT only in a trusted private network. If the broker is unavailable, the app tries again with increasing delays of up to five minutes. MQTT is optional. The app also works without it.

## Photos and storage

`keep_per_meter` sets how many photos are kept per meter: 1, 3 (default) or 10. The reference photo and the latest photo that was read successfully are kept as well. Older photos are deleted, but their readings stay.

Single readings are kept for 30 days and can be corrected during this time. The current reading, the consumption, the highest flow and the course of a gauge stay for longer periods. A paused meter keeps its last 30 days.

The app stores photos, readings and camera keys in its data directory. Home Assistant backups include them, so protect your backups.

## Light and picture

To align the camera, open **Cameras** and choose **⋯ → Take test photo** on the camera. **Take another photo** repeats it. You see the whole photo exactly as the camera sends it. **Flash intensity** lights up a dark housing and applies only to this view. These photos are not stored and create no reading.

You usually don't need to change anything here. To adjust the light or the picture, open **Meter settings → Light and picture**. When you release a slider, the app takes a trial photo and reads the meter again. Choose **Save settings** to keep the change. An adjustable flash requires camera firmware 0.1.0-alpha.2 or later.

When no new photo arrives for longer than the capture interval, the meter page shows a message and the app writes a log entry.

Photos that are too dark are brightened before they are read. If a scheduled photo still cannot be read, the app takes up to two more with different light. Light that helps several times in a row is kept, unless you chose the current light yourself. See the [camera guide](https://github.com/akuehlewind/ai-on-the-ha/blob/main/docs/guides/camera.md#light-and-picture).

## Updates

**App:** Home Assistant offers new versions. Create a backup before updating. An older version may not be able to open data from a newer one, so returning to it requires that backup.

**Camera:** App updates leave the camera firmware unchanged, and cameras with firmware 0.1.0-alpha.7 or newer keep working without a firmware update. If newer firmware is included, a camera shows **Firmware update available** under **Cameras**. Choose **Update**. Your server builds the firmware and sends it over Wi-Fi. Keep the camera powered until the app confirms the new version. If the transfer fails and the camera no longer responds, install the firmware over USB. Replace firmware older than 0.1.0-alpha.7 over USB once, as described in the [camera guide](https://github.com/akuehlewind/ai-on-the-ha/blob/main/docs/guides/camera.md#update-firmware-older-than-010-alpha7-over-usb).

With MQTT, each camera also has an update entity in Home Assistant. Available firmware appears under **Settings → Updates**, where you can install it, follow the progress or skip the version. Installing it there requires saved Wi-Fi details in the app. If an update fails, the camera card in the app shows the reason. Without MQTT, updates are shown only in the app.

**Automatic updates** for cameras are on by default. You can turn them off for each camera under **Cameras**. They need the Wi-Fi details of the camera, which are stored in a plain text file in the app data directory and can be part of backups. If you do not save them during setup, the camera is not updated automatically. Each camera keeps its own network. Choose a daily start time and check the time zone. The update can start within the following hour, but not after midnight. If you remove the saved Wi-Fi details, scheduled updates stop.

## Language

Choose a language in the menu at the top. **Automatic** follows your browser and falls back to English.

## Help

### Collect photos for diagnostics

If a meter is not read or is read wrongly, collect photos under **Settings → Diagnostics** with **Collect photos for diagnostics**. The app collects for seven days and then stops by itself. You can download the file at any time, also before the seven days are over.

The file contains photos and the result of every photo: the digits that were found, the reason if a photo could not be read, the rotation, the areas that are read, the light and the versions of the app and the camera. The app keeps about two photos an hour for a meter that is read well and up to six for one that is not, 500 MB at most. The collection is not part of backups and is deleted seven days after it ends, or right away with **Delete collected photos**.

Names, addresses and Wi-Fi details are left out. The photos show what the camera sees, which can include the serial number, and the file contains your readings. Do not attach it to a public issue. Describe the problem in the issue and share the file privately with the person who helps you.

### Report a problem

[Camera guide](https://github.com/akuehlewind/ai-on-the-ha/blob/main/docs/guides/camera.md) · [Report a problem](https://github.com/akuehlewind/ai-on-the-ha/issues/new/choose). Issues are public. Remove serial numbers, addresses and Wi-Fi details from photos and logs.
