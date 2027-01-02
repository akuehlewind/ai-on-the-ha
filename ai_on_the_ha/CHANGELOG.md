# Changelog

## 0.1.5

- **Cameras now update their firmware automatically by default.** This applies to every camera whose Wi-Fi details are saved and confirmed. You can turn it off for each camera under **Cameras**. Where it was turned off, it stays off.
- Each camera keeps its own Wi-Fi network during an update, so your cameras can use different networks. Before an update with saved details, the app checks which network the camera uses. If it does not match, nothing is installed.
- Wi-Fi details entered while setting up a camera are now saved unless you turn this off. They also appear under **Settings → Wi-Fi network**.
- Cameras no longer hold each other up. Photos are fetched and evaluated separately for each camera, and an evaluation that hangs is stopped after two minutes. Taking a photo no longer hangs while you adjust reading areas, and if something takes too long, the app says so.
- Reading digits is faster, especially on meters with light digits on black wheels.
- On meters with light digits on black wheels, more digits are read when a bright reflection lies across them.
- The meter page now tells you when the camera has moved and part of the meter is no longer in the photo. It also warns in advance when the meter gets much closer to the edge.
- A dial is now also read when the tip of its needle lies under a printed number.
- Automatic setup no longer takes a barcode for the register. If the first digits of a meter with light digits on black wheels are outside the photo, no reading areas are suggested.
- While a photo is being evaluated, the meter settings are locked, so nothing gets mixed up.
- The question about unsaved reading areas appears only after you changed something yourself, no longer after the app adjusted the areas on its own.
- On phones, the menu of the Wi-Fi settings is back in the top right corner of its card.

## 0.1.4

- A last digit wheel that stands between two digits is now read reliably, for example while it turns from 8 to 9. Such photos often gave no reading until the wheel had finished its turn, which could take hours.
- Gas meters with light digits on black wheels: a bright reflection across the wheels no longer turns a 0 into an 8. If it covers too much of a digit, the reading stays open instead of showing a wrong value.
- On these meters, a digit that rests a little lower or higher in its window is now read as well. The last wheel is found and read more often, and the register is also found in dim photos.
- A bold 0 that fills its frame is no longer read as a 1.
- Automatic setup no longer takes the small silver wheel that shows a flow for a dial. It also finds dials whose needle lies partly in the shadow.
- **Take new photo** now always takes a new photo, also after you change the flash or other picture settings.
- **Detect reading areas** now takes a new photo first. A new meter is no longer set up with an old photo.
- After you discard or adjust the suggested reading areas, a new photo or a different flash no longer replaces them.

## 0.1.3

- Automatic setup and reading now support meters with light digits on black wheels, as found on many gas meters. A barcode next to the register is no longer mistaken for the digits.
- A last wheel with a scale between its digits is now read even while it is turning.
- Automatic setup now also finds the digits and dials of water meters with deep, shadowed digit windows and wide red pointers. It no longer mistakes the approval mark for the register.
- A reflection across a digit no longer makes an 8 look like a 9. Digits that are partly covered are read only when the visible part clearly fits one digit. Otherwise the reading stays open.
- Automatic setup no longer turns a photo upside down when the digits look similar both ways.
- To align a camera, choose **⋯ → Take test photo** under **Cameras**, or select its photo. You see the whole photo as the camera sends it, can adjust the flash for dark housings and repeat the photo until it is sharp. This also works before the camera has any photo. These photos create no reading.
- The camera light is now called **flash** everywhere in the app.
- New under **Settings → Diagnostics**: collect photos for seven days and download them with the result of every photo. This helps to find out why a meter is not read or is read wrongly. The collection turns itself off.
- In Safari, the consumption of a water meter stays in its place, in the overview and on the meter page. It could run out of the card or cover the date.

## 0.1.2

- A clearly visible 6 on a digit wheel is read reliably again. Since 0.1.1, photos with it were often refused.
- If a digit on a wheel is unclear, the last reading helps to decide which of the similar digits is possible.
- The meter page shows the detected value above each digit and dial in the photo. Select the photo to see it in large.
- All charts show the time and value of the selected bar or point in the same way, in a small label inside the chart. The label moves to a free place, so the selected bar and its neighbours stay visible where possible.
- On phones and tablets, a tap outside a chart clears the selection.
- On phones, **Add meter** and **Add camera** are now small buttons beside the page title. On the meter page, the menu and the settings, now shown as a gear, are in the same corner. The gray line below the title is gone there, so the content starts with an even gap on every page.
- On phones, the period (day, week, month, year) and its date now share one row, in the overview and on the meter page. Weeks of the current year and months use a shorter label there. Narrow phones show two rows.
- The note you enter when correcting a reading now appears below it in the list of valid readings.
- Later updates download less: new kernel headers alone, which the app only uses for compiling, no longer make Home Assistant download most of the app again.

## 0.1.1

- Single readings are now deleted after 30 days, including older ones that are already stored. The current reading, the consumption and the charts stay complete, also for past months and years. A wrong reading can be corrected within these 30 days. A meter that is paused keeps its last 30 days.
- New meter type **Gauge with a needle** for round instruments with a scale, such as a pressure gauge or a thermometer. The app finds the scale, its numbers and the unit in the photo by itself, shows the course of the values and sends them to Home Assistant as a measurement. This is new and experimental, so compare the values with your instrument for a while.
- Try the app without hardware: **Virtual camera for trying out** draws a water, gas or electricity meter, an operating hours counter or a gauge and takes photos of it. You can set the value, the consumption and typical faults of a photo. With **Natural course**, the values change as in everyday use, so you get real charts after a while. These meters are marked with **Test** and send nothing to Home Assistant unless you allow it.
- The day view of water and gas meters now also shows the flow over the day, below the consumption. Missing photos stay visible as a gap.
- The app now shows the photo of a turned camera upright, on the meter page, in the overview and in the settings, and moves the frames along. Detected reading areas need no action. For areas you placed yourself, the settings offer to save the new position.
- Blurred photos: the pointers of a water meter are read even when their outline is no longer visible. Blurred digits are mixed up less often.
- Water meters with pointer dials: a digit wheel that already turns to the next number no longer adds a whole unit to the reading. Wheels between two digits can now be read, too. If wheel, pointers and the last value do not fit together, the app waits for the next photo.
- Unusual readings are checked with the next photos before they are stored. If a stored reading turns out to be wrong, the app corrects it by itself and keeps reading.
- New readings no longer make the page flicker. The chart, the readings and the photo stay visible and only the changed parts are replaced, on the meter page, in the overview, in the camera list and in the meter settings.
- On phones and small tablets, the meter page shows the current reading and the latest photo above the list of readings.
- In the overview, the label of a chart now appears at the selected bar instead of always in the middle.
- The lines in the consumption charts now show their value, for example 50 L and 100 L.
- Opening the settings of a counter now takes a new photo if the latest one is older than 30 seconds. This photo creates no reading.
- The app remembers which part of the photo it shows for each meter. Photos appear in place right away and no longer turn or zoom when a page is opened or refreshed. The part changes only when the camera or the meter has really moved.
- The preview and the button that saves the meter settings are now above the photo, next to the current camera. **Replace camera** is below the photo. During the first setup, the button says that it starts the automatic reading.
- **Valid readings** shows the current reading only once, with the time of the latest photo that confirmed it.
- The list of valid readings shows the 20 newest entries. "Show older" adds more below instead of switching pages.
- On phones, you rename a camera from the menu on its card. The pencil next to the name stays on larger screens.
- While there is no meter or camera yet, the overview and the camera page show a drawing and a clear next step.
- If USB does not work on the current page, the app now says why before the firmware is built. It also shows how to install the firmware with ESPHome Web instead.
- A camera outside your home network can now be allowed with one click when you connect it. You no longer need to enter `camera_networks` for it.
- **Download diagnostics** moved from **Cameras** to **Settings**.
- When Home Assistant ends the session of a page that was open for a long time, the app reconnects or reloads by itself instead of asking for a local key. Unsaved changes stay on the page.
- A new photo no longer disappears from the meter settings for a few seconds when the connection is slow.
- The advanced exposure settings no longer fold out. They appear when you turn off **Automatic exposure** or have already changed them.
- The generic meter has a new symbol, because the needle now stands for gauges.
- The database gets a new format on the first start. To return to 0.1.0, restore a Home Assistant backup from before this update.

## 0.1.0

- Existing readings are converted once on the first start, after a safety copy is made. Readings, times and consumption stay the same. To return to 0.1.0-alpha.12 or older, restore a Home Assistant backup from before this update.
- Water and gas meters now show the current flow, in the app and as an additional sensor in Home Assistant. It is the average between the last photos: every five minutes by default, or as often as every 30 seconds with a shorter capture interval. The existing meter sensor and its history stay unchanged.
- Water consumption is also shown in liters, below the cubic meters in the total and next to them when you select a bar. Water meters set to liters, and the sensors in Home Assistant, are unchanged.
- When scheduled photos are missing for longer than the capture interval, the app shows this on the meter page and in its log.
- Camera firmware updates now start with one click and run in the background. The camera card shows the progress and the result, so you can open another page or close the browser meanwhile. If an update fails, the card shows the reason and offers another attempt. The switch for automatic updates stays visible.
- With MQTT, new camera firmware now also appears in Home Assistant under **Settings → Updates**. You can install it there, follow the progress or skip the version. Installing it there requires saved Wi-Fi details in the app. Each camera is added as a device with an update entity. The existing meter sensors stay unchanged.
- The database grows much more slowly. While the meter shows the same value, the app now extends the stored reading instead of adding a new one for every photo. Consumption is kept as ready-made totals, so charts and history open quickly even after years.
- Correcting or deleting a reading now applies to the whole time the meter showed this value without a longer break.
- App updates keep working with cameras whose firmware you have not updated, from camera firmware 0.1.0-alpha.7 on. Every release is now checked against each of these firmware versions.
- On phones, the tab bar now sits at the bottom of the screen in the Home Assistant app. The pencil no longer covers the camera name in the overview. You can still rename a meter on its page.
- Later updates that only change the app should download far less. This update is still a large download, and so are later ones that renew system or compiler packages.
- Version numbers no longer carry the "alpha" suffix. This version follows 0.1.0-alpha.12, and the next ones are 0.1.1, 0.1.2 and so on. The project is still at an early stage, so keep comparing the readings with your meter.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- Known limitation: All dials must be completely visible in the photo. If one is cut off at the edge, the decimal places of the reading can be wrong.

## 0.1.0-alpha.12

- Scheduled photos no longer go missing when the app checks the camera status at the same time. A photo taken by hand no longer replaces the reading of a scheduled photo taken just before it.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- To return to 0.1.0-alpha.10 or older, restore a Home Assistant backup from before the update to 0.1.0-alpha.11.
- Known limitation: All dials must be completely visible in the photo. If one is cut off at the edge, the decimal places of the reading can be wrong.

## 0.1.0-alpha.11

- The app now detects your home network by itself. You no longer need to enter `camera_networks` before using a camera. If you already entered a value, it stays in effect. For a camera in another network, enter that network as before.
- For this, the app now has read access to system information of Home Assistant. It uses this to look up the networks Home Assistant is connected to.
- Photos that are too dark are brightened before they are read.
- If a scheduled photo still cannot be read, the app takes up to two more with different light or exposure. An extra photo is stored only if the meter is readable in it. Light that helps three times in a row is kept. Light you chose yourself is never replaced, and a light you switched off stays off. This was tested with a simulated camera only.
- Consumption between the last reading of one day and the first of the next is no longer missing. This also applies to weeks, months and years. The change counts at the later reading. Past periods are corrected as well.
- **Add meter** shows all photo sources as equal cards, including a camera that has no meter yet. The former option for an existing camera is now called **Network camera** and states what it needs: the address of a single JPEG picture. Video streams are not supported.
- The documentation for installation, setup and reporting problems has been revised.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- The database is updated on the first start, after a safety copy is made. To return to 0.1.0-alpha.10 or older, restore a Home Assistant backup from before this update.
- Known limitation: All dials must be completely visible in the photo. If one is cut off at the edge, the decimal places of the reading can be wrong.

## 0.1.0-alpha.10

- Dark pointers are read reliably, by their color and by their shape. Previously a dial could stay unreadable when its pointer or the shadow touched the printed numbers, and the whole photo gave no reading.
- If a pointer clearly contradicts the finer dial next to it, the photo is reported as unreadable instead of showing a guessed digit.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- To return to 0.1.0-alpha.8 or older, restore a Home Assistant backup from before the update to 0.1.0-alpha.9.
- Known limitation: All dials must be completely visible in the photo. If one is cut off at the edge, the decimal places of the reading can be wrong.

## 0.1.0-alpha.9

- The interface no longer stays on a previous version after an app update. This could leave a blank page when adding a meter. Pages that are still open or stored in the browser load the current interface when they need it. If the page still looks outdated after this update, choose **Add meter** once or open the app in a private browser window.
- If the interface cannot be displayed, a message with a reload button appears instead of a blank page.
- Setting up a new meter now runs by itself. The app takes a photo, turns it upright, finds the digits and dials and shows each detected value in the photo. Compare the values with your meter and save.
- One button saves light, rotation and reading areas together. It is available only while the meter is readable, so settings that cannot be read are no longer saved.
- Changing the light or the picture shows the effect right away in a trial photo. A trial photo creates no reading and is kept only if you save.
- The meter fills the photo view. You can zoom and move the photo, and the meter page shows the same section.
- Whenever the app is working, it shows this in the same way everywhere. Requests that get no answer end with a message.
- On phones, a long meter name no longer covers the connection status.
- Marks beside the meter are no longer suggested as digits. If the photo lies on its side, no wrong value is shown.
- Dials are read correctly even if the meter is slightly tilted or a pointer sits a little off its mark. One decimal place could previously be wrong.
- Digits of a tilted meter are turned upright before they are read.
- Bright red pointers with a wide hub are read. Previously the dial could stay unreadable or show a wrong digit in a clear photo.
- The settings show all digits of a long register, also in a narrow window.
- If the server cannot be reached, for example during an app update, the interface connects again by itself.
- The camera firmware is unchanged at 0.1.0-alpha.7. If a camera still runs an older version, install it as described in the notes for 0.1.0-alpha.5.
- The database is updated on the first start, after a safety copy is made. To return to 0.1.0-alpha.8 or older, restore a Home Assistant backup from before this update.
- Known limitation: All dials must be completely visible in the photo. If one is cut off at the edge, the decimal places of the reading can be wrong.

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
