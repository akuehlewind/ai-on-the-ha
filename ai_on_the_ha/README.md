# Turn a meter photo into a Home Assistant reading

AI on the HA reads water and gas meters, electricity meters and other numeric displays. A small camera takes the photo. The add-on reads the digits and pointers locally, records accepted values and shows how consumption changes over time.

![An ESP32-CAM housing mounted on a water meter](https://raw.githubusercontent.com/akuehlewind/ai-on-the-ha/main/docs/hardware/water-meter-housing.webp)

The camera in this [printable water meter housing](https://makerworld.com/en/models/2362297-esp32-cam-water-meter-ai-housing-ai-on-the-edge#profileId-2584784) faces the dial at a fixed distance. You can also use your own mount.

## Your first reading

1. Enter your home network in `camera_networks` on the **Configuration** tab, for example `192.168.1.0/24`. Save, then start the app and open its web interface.
2. Choose **Add meter** and install the camera firmware over USB. You can also connect a network camera that delivers single JPEG pictures.
3. The app finds the digits and dials and shows the value it read. Compare it and the decimal point with your meter, then save. This starts automatic reading.
4. With the Mosquitto broker and the MQTT integration, each meter appears as a sensor in Home Assistant after its first valid reading.

![The reading-area editor with frames around the digit wheels and pointer dials](https://raw.githubusercontent.com/akuehlewind/ai-on-the-ha/main/docs/screenshots/reading-areas.png)

The picture above shows a generated meter. This is an experimental alpha version, so compare the readings with your meter, especially during the first days. Open the **Documentation** tab for camera network settings, retention and firmware updates.

[Installation and hardware guide](https://github.com/akuehlewind/ai-on-the-ha#setup-in-a-nutshell) · [Report a problem](https://github.com/akuehlewind/ai-on-the-ha/issues/new/choose)
