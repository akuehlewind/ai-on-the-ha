# Turn a meter photo into a Home Assistant reading

AI on the HA reads water and gas meters, electricity meters and other numeric displays. A small camera takes the photo. The add-on reads the digits and pointers locally, records accepted values and shows how consumption changes over time.

![An ESP32-CAM housing mounted on a water meter](https://raw.githubusercontent.com/akuehlewind/ai-on-the-ha/main/docs/hardware/water-meter-housing.webp)

The camera in this [printable water meter housing](https://makerworld.com/en/models/2362297-esp32-cam-water-meter-ai-housing-ai-on-the-edge#profileId-2584784) faces the dial at a fixed distance. You can also use your own mount or try the reader with a JPEG before connecting a camera.

## Your first reading

1. Start the add-on, open its web interface and choose **Add meter**.
2. Upload a clear photo or connect a supported ESP32 camera using the setup wizard.
3. Check each highlighted digit or dial against the photo. Confirm the decimal point and save the reading areas.
4. Choose a capture interval for automatic readings. Enable MQTT in **Settings** to publish accepted values to Home Assistant through MQTT Discovery.

![The reading-area editor with frames around the digit wheels and pointer dials](https://raw.githubusercontent.com/akuehlewind/ai-on-the-ha/main/docs/screenshots/reading-areas.png)

The editor above uses a photographed test target. When setting up a real meter, compare the first readings with the physical display. Open the **Documentation** tab for camera network settings, retention and firmware updates.

[Installation and hardware guide](https://github.com/akuehlewind/ai-on-the-ha#setup-in-a-nutshell) · [Report a problem](https://github.com/akuehlewind/ai-on-the-ha/issues)
