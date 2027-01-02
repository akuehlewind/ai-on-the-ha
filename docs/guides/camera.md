# Camera commissioning and confirmed readings

This guide covers the classic 4 MB ESP32-CAM with an AI Thinker pin layout and OV2640. The USB base supplies power and serial access. Verify the pin layout and keep a recovery copy of existing firmware before overwriting a camera. The setup is experimental and has been used on one physical water meter so far. The firmware for the Seeed Studio XIAO ESP32S3 Sense compiles but has not been tested on a board.

## First installation

1. The Home Assistant app and the Docker image include the compiler. Only a checkout needs a separate ESPHome 2026.11.3 on PATH. The first build downloads a toolchain and requires storage and internet access. Use localhost or a trusted HTTPS session for setup.
2. Open **Add meter**, choose the type, unit and name and select **Set up a new camera over USB**. Select **This computer** or **Home Assistant** to match the cable location. The host option requires a configured serial port. Enter the camera's 2.4 GHz Wi-Fi credentials. Builds run one at a time. Leave the app running. To see a build in progress again, open **Cameras → ⋯ → Prepare USB firmware**.
3. Attach the USB base to the computer running the browser. Choose **Flash via USB**, confirm the erase and choose the correct serial port. A browser with serial access is required. If the browser blocks access, see [Install without USB access in the browser](#install-without-usb-access-in-the-browser). The default package has no host USB access. A [custom local build](home-assistant.md) can provide one dedicated port for experimental installation.
4. In Home Assistant, the app allows cameras in the home networks Home Assistant is connected to. For a camera in another network, see [Camera in another network](../../addon/DOCS.md#camera-in-another-network). With Docker or a checkout, no network is known. The app asks you to allow the camera when it connects to it. The server needs access to TCP 6053. A DHCP reservation helps keep the address stable.
5. Keep USB connected during restart. The browser reads the Wi-Fi address from the boot messages. If unavailable, the server resolves the generated device name via mDNS. The app attempts an encrypted test photo automatically. If discovery fails, choose **Find via USB** on a computer with the camera attached, or enter its private IPv4 address. When several meters share a camera, choose which one will receive the test photo. The server checks the encrypted API on port 6053, the expected node and project names, the device MAC and a decoded JPEG. A successful connection binds the MAC and takes precedence over an existing HTTP source. Use **Check connection** after an address change. If a freshly flashed camera is already assigned, confirm the transfer to the new setup. The previous meter and captures are kept, and its capture schedule is paused.

On routed networks, allow the camera in the app when it asks and allow the server to initiate TCP connections to camera port 6053, including replies on those connections. USB reads the address. The server still fetches the photo over Wi-Fi. For initial discovery across VLANs, the camera name must resolve from the server. Otherwise, use the IP address supplied by DHCP or USB. After pairing, the app can reuse the saved address. A newly discovered address replaces it only after the camera identity matches.

6. Inspect the test photo. Adjust the camera and choose **Take another photo** as needed. Each attempt that returns a valid image saves it to the selected meter’s history. Choose **Use photo and mark reading areas** to set up the meter on that exact frame. The app detects the reading areas by itself. Compare the values with your meter and choose **Looks right, start reading**. This starts automatic reading every five minutes. You can change the interval in the meter settings. Choose 1, 3 or 10 photos per meter in storage settings. Older JPEGs are cleaned up automatically while their readings are preserved. Single readings are kept for 30 days and can be corrected during this time. Consumption and the course of a gauge stay available for longer periods.

The USB process checks the chip family. Only a verified photo completes pairing. The camera card shows the last observed firmware version and check time. Check the camera again if its state is uncertain.

### Install without USB access in the browser

Browsers only allow USB access over HTTPS or on localhost. If you open Home Assistant over plain HTTP, or in a browser without USB support such as Safari, the app says so at the USB step. You can continue anyway. After the build, the app shows these steps instead of **Flash via USB**.

1. Choose **Download firmware**.
2. Connect the camera to your computer and open [ESPHome Web](https://web.esphome.io) in Chrome, Edge or Firefox 151 or newer.
3. Choose **Connect**, select the serial port, then choose **Install** and the downloaded file. The file is processed in your browser. You can also write it with `esptool write-flash 0x0 <file>`.
4. Return to the app and choose **Connect camera**. If you closed the dialog, choose **Cameras → ⋯ → Connect camera**. For a camera that was already connected, the entry is called **Check connection**.
5. Delete the downloaded file, because it contains your Wi-Fi credentials.

### Build time and storage

A first build downloads the ESP toolchain and compiles the software for the selected board. On a small Home Assistant VM this can take considerably longer than on a desktop. The app allows one compiler job at a time. In the packaged app, later builds can reuse compiled SDK components from a local cache of up to 512 MB in the app data directory. Changing boards, SDK versions or build options can require fresh compilation. The cache is disposable and excluded from Home Assistant backups. Wi-Fi and pairing settings are compiled separately for each camera.

Build percentages are estimates based on compiler milestones, elapsed time and the previous successful build on this server. The first estimate assumes three minutes. A slow toolchain download can take longer. USB write progress uses transferred bytes. Address discovery and camera verification have no reliable percentage.

## Update an installed camera

App and camera firmware have separate versions. Cameras with firmware 0.1.0-alpha.7 or newer keep working after app updates, even if you never update their firmware. After an app update that includes newer firmware, a paired camera under **Cameras** shows **Firmware update available**. Choose **Update** to build the firmware on your server and send it over Wi-Fi. The update runs on the server and the card shows its progress, so you can open another page or close the browser. The app asks for the Wi-Fi details only if none are saved. If an update fails, the card shows the reason and offers **Try again**. The camera keeps its pairing, and your meters, readings and photos stay on the server. Keep the camera powered until the app confirms the new version and a valid photo.

**Automatic updates** are on for every camera whose Wi-Fi details are saved. Such a camera gets new firmware at the time chosen in **Settings**, one camera after the other. Turn the switch off on the card of a camera to update it yourself.

With MQTT, the update also appears in Home Assistant under **Settings → Updates**. You can install it there if the Wi-Fi details are saved in the app. Several requested cameras are updated one after the other.

The wireless transfer stops after 180 seconds. If it fails, check the camera's connection before retrying. A camera that no longer responds needs installation over USB.

### Update firmware older than 0.1.0-alpha.7 over USB

Older firmware can slow the camera's own Wi-Fi to about one kilobyte per second, because the clock of the camera sensor causes interference in the 2.4 GHz band. A wireless update can therefore fail. Install the newer firmware over USB once:

1. Under **Cameras**, open **More camera actions** and choose **Prepare USB firmware**.
2. Choose **This computer**, then your Wi-Fi network, and choose **Build firmware**.
3. Connect the camera with a USB data cable, choose **Flash via USB**, select the serial port and confirm. This requires Chrome, Edge or Firefox 151 or newer on a desktop and a trusted HTTPS connection or localhost.
4. Keep the cable connected until the app shows a new test photo.

If the browser cannot access USB, see [Install without USB access in the browser](#install-without-usb-access-in-the-browser).

The server keeps the camera's key, meters, readings, photos and settings. From 0.1.0-alpha.7, the sensor clock only runs while the camera takes a photo. The first photos after a restart can be darker or tinted until the exposure has adapted.

## Gauges with a needle

Choose **Gauge with a needle** for a round instrument with a scale whose value rises and falls, for example a pressure gauge or a dial thermometer. This type is experimental. Compare the values with your instrument for a while before you rely on them. It is not meant for medical purposes, and it does not replace a safety device or an alarm.

1. Mount the camera so that it looks at the dial as straight as possible. The needle floats above the scale, so a photo from the side shifts the value. From 30 degrees, the difference can be several percent of the scale. The whole dial has to be visible. Avoid reflections on the needle: if one hides only a part of it, the app extends the visible part to the scale. If too little is left, the photo gives no value.
2. The first photo is turned upright, and the app looks for the numbers, the unit and the needle. If a dial has two scales, choose the one you want to read and its unit.
3. Compare the value with the photo. If it is wrong, check the start and the end of the scale, or drag their points and the center of the needle in the photo. You can also enter the value that the needle shows. The app then knows which end of the needle is the tip.
4. If the numbers are not evenly spaced, enter the value that the needle shows or change the scale. **More numbers on the scale** then appears, and you can add the missing ones.
5. Choose **Looks right, start reading**. Automatic reading starts, and the photo becomes the reference for all later ones.

![Settings of a pressure gauge with the detected scale, the needle and the value 6.2 bar](../screenshots/gauge.png)

*A generated picture of a pressure gauge.*

The app reads about a hundredth of the scale. It compares every new photo with the reference, so small movements of the camera do not matter. If the dial or the needle is not clear, it stores no value. A change of more than a quarter of the scale counts only after a second scheduled photo confirms it, so a short interval suits values that change quickly. After a larger movement of the camera, set up the scale again on a new photo.

The meter page shows the course of the values with the lowest and the highest one instead of a consumption. Home Assistant receives a measurement. If no photo could be read for a while, the sensor becomes unknown or unavailable instead of showing an old value. Once the scale is saved, the light of the camera is no longer changed automatically for a gauge.

Rectangular instruments, needles that turn around more than once and several needles on one scale are not supported. This includes a second hand that marks the highest or lowest value.

## Generic counters

Choose **Generic meter** for a cumulative numeric display, such as a machine’s operating hours or completed cycles. Give it a name and select its displayed unit, select **No unit** for a plain count, or select **Custom** to enter a unit. The selected unit labels the readings and chart directly. Reading areas support the same digit wheels, digital digits and pointer dials as the other meter types.

Set **Maximum increase per hour** in meter settings to suit the device. A decreasing value fails the counter plausibility check. For example, an LCD showing total operating hours fits this mode, while an LCD showing the current room temperature requires a different measurement mode. MQTT Discovery uses the configured name and unit for a generic sensor and leaves its device class unspecified.

## Light and picture

Keep every dial completely inside the photo. If a dial is cut off at the edge of the photo, the decimal places of the reading can be wrong.

To align the camera, open **Cameras** and choose **⋯ → Take test photo** on the camera. You can also select its photo. **Take another photo** shows what the camera sees right now, so you can move it, take the next photo and check whether the register is sharp and completely visible. This view shows the whole photo as the camera sends it, neither turned nor cropped, and without the brightness, contrast and sharpness set in the app. Use **Flash intensity** to light up a meter in a dark housing. The intensity you choose here applies only to this view. To change it for readings, open **Light and picture** in the meter settings. These photos are not stored and create no reading.

After pairing, open the settings of the meter. On first setup the app takes a photo, turns it upright and shows the detected value above each digit and dial. Digits have turquoise frames and dials have yellow ones. Compare the values and the decimal point with your meter, then choose **Looks right, start reading**. This also starts automatic reading. To correct a frame, choose **Adjust manually** or select the frame in the photo.

To mark the positions yourself, choose **Discard suggestions** or **Adjust manually**. From then on, new photos and other light leave your frames alone. **Detect reading areas automatically** takes a new photo and searches it again.

To change the light or the picture, open **Light and picture**. When you release a slider, the app takes a trial photo and reads the meter again. A trial photo creates no reading and is kept only if you save the settings. **Save settings** saves light, rotation and reading areas together, and is available only while the meter is readable in the current photo. The same settings apply to scheduled photos. Start with moderate intensity where available and reduce it if the glass reflects the LED.

The photo is enlarged so that the whole register fills the view. Use the **Zoom** slider, and drag the photo to move it. The chosen view is saved with the settings and also used on the meter page. The meter page also shows the detected value above each digit and dial, with a question mark where it is unclear. Select the photo there to see it in large. It changes only the display. Readings always use the whole photo.

You usually don't need to change anything here. The app evens out dark, tinted and unevenly lit photos before it looks for digits and dials. While a new meter has no reading areas yet and the controls are untouched, **Take new photo** also corrects the camera: it dims the light when reflections hide a large part of the picture and lengthens the exposure when the picture is almost black. This takes up to two more photos. Settings you choose yourself are kept.

Scheduled photos get the same help. A photo that is too dark is brightened before it is read. If it still cannot be read, the app takes up to two more photos with different light or exposure. It stores an extra photo only if the meter is readable in it, and the usual checks on the new value still apply. If nothing helps, the app waits 30 minutes before the next attempt, then longer each time, up to six hours. A wheel between two digits does not start an attempt. When the same light helps three times in a row, the app keeps it, unless you chose the current light yourself. In that case your settings stay as they are and the other light is used only for the extra photo. A light you switched off stays off. Resetting all controls to their original values lets the app choose again.

The last digit wheel of a meter with pointer dials turns while the first pointer goes from 9 to 0. During this time the wheel can be between two digits, or already show the next one. The app then uses the pointers to decide which digit counts. If two pairs of digits look alike, such as 8 and 9 or 9 and 0, the last value helps to choose, as long as it is not older than a day. If the wheel, the pointers and the last value do not clearly fit together, it stores no value and waits for the next photo.

The app reads dark digits on light wheels and light digits on black wheels, as found on many gas meters. On black wheels, the last one often has a scale between its digits and never stops on a digit. While it turns, the app uses the digit it has passed. Automatic setup also finds wheels in deep, shadowed windows and dials with wide red pointers. The small wheel that only shows a flow is left out.

If a reflection covers a part of a digit, the app reads it only when the visible part clearly fits one digit. Otherwise it stores no value. On black wheels, a lamp shows as a bright line across the digits. The app leaves this line out and compares the rest. If the reflection hides a wheel completely during setup, this wheel can be missing in the suggestion. Move the camera or dim the flash, then choose **Reading areas → Detect reading areas again**.

If a digit on a wheel is unclear, for example a 1 that could also be a 7, the app checks which of the two is possible since the last reading. A step from 4167 to 4767 cubic meters within minutes is not possible, so only the 1 remains. This works for the wheels that cannot have moved on by a whole digit in the meantime. The digit still has to be visible in the photo, and all other wheels have to be clearly readable: a clear digit is never replaced, and the last reading is not used while a photo disagrees with it.

An unusual step, for example a whole cubic meter within a few minutes, is not stored right away either. The app shows **Checking the reading** and compares the next photos. If they confirm the step and that much could have been used, it is stored. If the photos show that the last stored value was wrong, the app corrects it and sends the right value to Home Assistant. You do not have to do anything. Values that you entered yourself are never changed. If your photos disagree with such a value, the app follows the photos after three days. After replacing the meter, enter its new value to continue right away.

The camera can sit at any angle. **Reading areas → Detect reading areas again** turns or mirrors the photo until the register is upright, also when the saved areas come from a different photo. Check the result and save or discard it. If you rotate the photo yourself, your rotation is used. Every dial must be completely visible. If one is cut off at the edge, the decimal places can be wrong.

Once detected reading areas are saved, every new photo is aligned with the saved one. You don't have to set up the meter again if the camera is turned or removed and put back, as long as the whole register is visible. If a photo cannot be aligned, no reading is recorded from it.

A camera that moved or turned a little does no harm. But if the meter comes much closer to the edge of the photo within a day, the meter page shows **The camera has moved**. Readings still work at that point, but the holder is probably loose. Fasten the camera before part of the meter leaves the photo. Once that has happened, align the camera again so that all digits and dials are visible with some space around them. The saved reading areas follow by themselves.

The app shows the photo of a turned camera upright and moves the frames along. With detected reading areas there is nothing to do or to save. If you placed the areas yourself, the settings show them at their new position above the photo that was turned upright. Check them and choose **Save settings**. The app remembers this view and changes it only when the camera has really moved.

When you open the settings and the latest photo is older than 30 seconds, the app takes a new one. It creates no reading. If the camera does not answer, the previous photo stays. The settings of a gauge keep the photo that belongs to the saved scale.

New cameras with a flash use it at full power for the first test photo. Adjust or disable the flash under **Light and picture**. Existing cameras retain their settings. Firmware 0.1.0-alpha.1 supports off or full power. Upgrade to 0.1.0-alpha.2 for adjustable intensity. The camera has a five-second shutoff. With firmware 0.1.0-alpha.3 the camera waits for a fresh frame after exposure settles. The server requires the first JPEG packet during illumination, switches off the LED, and allows the rest of the JPEG to arrive separately. Earlier firmware uses two frame requests within the original light window. The server sends an off command after an error. Verify actual illumination, exposure and shutoff on the board before unattended use.

Brightness, contrast and sharpness are server-side adjustments applied before storage and recognition. Start at 100% for each. Existing images remain unchanged. After substantial changes, check saved reading areas and training samples against a fresh photo.

## Photo checks

The connection dialog uses one encrypted snapshot per attempt and checks the linked meter before contacting the device. It saves the frame through the regular capture pipeline. The whole-frame luminance mean below 35 or above 225 on a 0–255 scale triggers an exposure hint. Otherwise a standard deviation below 15 suggests low contrast. These provisional hints cannot establish focus, freshness or digit accuracy. They never confirm or publish a reading. The IP-only connection endpoint still checks a frame without saving it.

## Privacy and recovery

Wi-Fi credentials are submitted to the server and embedded in each binary. The compiler runs in a private temporary directory. The server discards compiler output and removes the workspace after normal completion or cancellation. A hard crash can leave temporary files. Factory downloads expire after 30 minutes or on restart. A downloaded copy remains sensitive until removed. Never publish firmware binaries or credentials.

Choosing to remember Wi-Fi details stores a private password file for updates. Every camera keeps the network it was set up with, so your cameras can use different networks. Once the first camera is connected, its details also become the Wi-Fi in **Settings**, which is offered for new cameras. A camera whose network is not saved is never updated on its own. If you save Wi-Fi details in **Settings**, you can use them to update such a camera. Before every update with saved details, the app asks the camera which Wi-Fi it uses. If that does not match, for example because the camera was moved with an earlier app version, nothing is installed and the app asks for the Wi-Fi details. Cameras from earlier versions are updated automatically only after their network has been confirmed this way. You can forget the saved Wi-Fi details in Settings. The app keeps per-device API and fallback access keys in the private `device-keys` directory under its data root. Protect backups like network passwords. Restoring those keys preserves pairing. Losing the keys requires USB installation again. Refreshing a browser never initiates a flash.

## Home Assistant MQTT Discovery

In standalone mode, open **Settings** and enter the MQTT broker host, port, optional credentials and TLS preference. Test the connection and save it. The connection applies to all meters. Existing environment configuration is used until settings are saved in the UI. In Home Assistant, configure the broker on the app's **Configuration** tab, or leave the host empty to use the broker registered with Home Assistant, such as the Mosquitto broker app. The **Settings** page of the app then shows the connection and can test it.

With MQTT enabled, the server publishes the latest valid reading for each meter automatically. Home Assistant Discovery uses the meter name and a stable identifier based on the meter ID. Discovery configuration is retained on `homeassistant/sensor/ai_on_the_ha_<meter-id>/config` and state on `ai_on_the_ha/<meter-id>/baseline`. A successful connection test checks broker access. Confirm entity discovery in Home Assistant.

Meter sensors are published as continuously increasing counters, so Home Assistant records long-term statistics for them. You can select water, gas and electricity meters as sources in the Energy dashboard. Sensors created by 0.1.0-alpha.6 or earlier gain this with the first accepted reading after the app update. The first statistics can take up to an hour to appear.

Water and gas meters have a second sensor for the current flow, with its own topics `homeassistant/sensor/ai_on_the_ha_<meter-id>_flow/config` and `ai_on_the_ha/<meter-id>/flow`. The flow is the difference between two camera readings divided by the time between the two photos. One step of the last digit limits its precision: with 0.0001 m³, that is 0.02 L/min at an interval of five minutes and 0.2 L/min at 30 seconds. Meters with fewer decimal places are averaged over up to 15 minutes. If that is not enough, as with whole cubic meters, the flow stays unknown.

The flow is also unknown until two photos were read, after a reading was corrected by hand, while automatic reading is off and if more than two photos in a row are missing.

The day view on the meter page shows the flow over the day below the consumption. Each value is the average between two photos. The chart shows the highest of them for every five minutes, so that a short peak stays visible, although it can look wider than it was. The line has a gap where photos are missing and the reading rose by more than one step of the last digit, because the time at which it was used is then unknown. The consumption still counts the whole amount at the later reading. The app keeps the highest flow of every quarter of an hour when it deletes single readings after 30 days.

## Diagnose a slow test photo

USB identifies the camera's Wi-Fi address. Home Assistant retrieves the JPEG over the camera's encrypted network connection for all three connection methods. If a photo stalls, request one photo and open the app's **Log** tab in Home Assistant. For failed captures and captures taking at least five seconds, the `Camera photo` line reports times in seconds since the start of the attempt. A dash means the corresponding stage was never reached. Compare `verified_s`, `requested_s`, and `first_packet_s` with `elapsed_s`. The byte count shows how much image data reached the app. A disconnect before completion can leave the previous photo on screen.
