# Virtual camera

A virtual camera needs no hardware. The app draws a meter or a gauge and takes photos of it. You can try the whole app this way: setting up a meter, automatic readings, the history and what happens when a photo is bad. Developers and the automatic tests use the same drawings.

## Try the app without hardware

1. Choose **Add meter**, then the type of the meter.
2. As the source of the photo, choose **Virtual camera for trying out**.
3. Choose what the camera looks at. There are water meters with and without dials, a gas meter, an electricity meter, an operating hours counter and several gauges with a needle.
4. Continue as with a real camera: compare the detected value and choose **Looks right, start reading**.

You can also add a virtual camera first, under **Cameras → Add camera**, and assign it to a meter later.

Everything that belongs to a virtual camera is marked with **Test**. A meter stays with its kind of camera: it cannot switch from a virtual to a real camera or back, because made-up consumption would end up in a real history. Delete the test meter and its camera when you no longer need them.

## Change the value and the picture

Under **Cameras**, open the menu of the virtual camera and choose **Adjust virtual camera**. This is what the camera has in front of it. The photo at the top shows every change right away. The changes apply after **Save settings**, from the next photo on.

<img src="../screenshots/virtual-camera.png" width="360" alt="Dialog with the drawn water meter, its value, the consumption per hour and the picture quality">

- **Shown value** and **Consumption per hour**: a counter runs on by itself, also while the app is stopped. With a natural course, the consumption per hour is the average. If you set another value, the app takes it over as the current reading. It starts a new series, as after replacing a meter, so the jump is not counted as consumption.
- **Natural course**: the values change as in everyday use, so you get real charts after a while. Water is used for short times with pauses. Gas and electricity go up and down over the day. The needle of a gauge moves slowly around its value. New virtual cameras have this turned on. Without it, a counter runs evenly and a needle stands still.
- **Picture quality**: choose a typical fault, such as a dark, blurred or partly covered photo. **Adjust it yourself** shows the single controls.

The meter settings look the same as with a real camera. **Light and picture** has the same controls for flash, brightness, contrast, sharpness and exposure, and they have an effect on the drawn photo. So you can make the place dark under **Cameras** and then find settings that make the meter readable again. Only **Wait before taking photo** changes nothing.

An unreadable photo gives no reading. That is intended: the app keeps the last valid value and tries again with the next photo.

## Home Assistant

A virtual camera sends nothing to Home Assistant until you turn on **Send to Home Assistant**. The sensors then have no state class, so Home Assistant offers them neither for the Energy dashboard nor for long-term statistics. When you turn the setting off, or delete the meter or the camera, the app removes the sensors. If the MQTT broker is not reachable at that moment, the app does it later. Turn the setting off before you change to another MQTT broker, because the app can only remove sensors from the broker it uses.

## Limits

- The drawings are clean and simple. They show how the app works, not how well it reads your own meter. Only real photos can tell that.
- There are no seven-segment displays yet.
- The effect of the flash and the exposure is only similar to a real camera. Installing firmware and Wi-Fi need a real one.

## For developers

| Part                               | Task                                                 |
| ---------------------------------- | ---------------------------------------------------- |
| `backend/simulator/photo.py`       | The camera: view, light, blur, reflection, noise     |
| `backend/simulator/meters.py`      | Meters with wheels and dials                         |
| `backend/simulator/gauges.py`      | Round instruments with a scale and a needle          |
| `backend/simulator/instruments.py` | The instruments offered in the app                   |
| `backend/simulator/course.py`      | The natural course of a value over time              |
| `backend/app/virtual_cameras.py`   | Settings of a virtual camera and its value over time |

Take a photo in Python, without the app:

```python
from decimal import Decimal

from backend.simulator.instruments import INSTRUMENTS
from backend.simulator.photo import CONDITIONS

water = INSTRUMENTS["water-dials"]
water.photograph(Decimal("1234.5678"), CONDITIONS["blurred"]).save("water.jpg")
```

After taking the photo, a virtual camera uses the same code as a network camera: storing the photo, reading it, checking the value and sending it.

### Add an instrument

1. Draw it. Most counters only need another entry in `METERS`, most gauges another entry in `GAUGES`.
2. Add it to `INSTRUMENTS` with a start value. Never rename or remove an ID, because saved cameras refer to it. A counter also needs a course. Keep its highest consumption (`peak`) below the limit that the app accepts for a new meter.
3. A counter also needs a translated name in `frontend/src/InstrumentChoice.tsx`. A gauge is named after its scale.
4. Run the tests. They set up every instrument on a clear photo and read it in all conditions.

```sh
python -m pytest tests/test_simulated_meters.py tests/test_simulated_course.py tests/test_gauge_recognition.py tests/test_virtual_cameras.py
```

The tests require that a bad photo gives no value rather than a wrong one that would be stored. If a new instrument is misread, do not loosen the test. Check first whether the drawing or the recognition is wrong.

Drawings don't replace the recorded results of real meters in `tests/test_existing_meters.py`.
