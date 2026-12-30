# Contributing

Use Python 3.13 and Node.js 24. From a clean checkout, create and activate a Python virtual environment, then run:

```sh
python -m pip install -r requirements-dev.txt
npm ci --prefix frontend
python scripts/check.py
```

Open pull requests with the user-visible change and the checks you ran. Use existing shared controls for UI changes. Include screenshots for intentional changes to visual references. CI runs the browser tests and compares approved screenshots on Linux. Pull requests require 90% coverage of changed executable Python lines in the backend and firmware generator. Node tests measure routing and localized reading conversion. Firefox also exercises saving, retrying and navigating between views. For API changes regenerate the schema with `python scripts/export_openapi.py` and the client types with `npm --prefix frontend run types`.

Use synthetic measurements and redistributable fixtures in issues, tests and screenshots. See the [security policy](SECURITY.md) for private reports.

You need no camera and no meter to try a change. The [virtual camera](docs/guides/virtual-camera.md#for-developers) draws meters and gauges, in good and bad photos, for the running app and for the tests.

## Keep installed cameras working

An app update never changes the firmware of a camera, and many people will not update it. **Every app version must therefore work with every camera firmware since 0.1.0-alpha.7, without any action by the user.** This covers photos, light and exposure settings, scheduled photos, the connection status and the wireless update to newer firmware.

- Do not rename or remove anything the app uses on a camera: the actions `configure_capture`, `latest_capture`, `read_capture_chunk` and `capture_with_light`, their parameters and answers, the size of a photo chunk, the project name `local.meter-camera` or the way the device name and keys are created.
- Treat everything newer firmware adds as optional. Check which actions a camera offers, or compare its version with the one that introduced the feature, and keep the previous behaviour for all others.
- A new feature may need newer firmware. The app then says so for that feature, and everything else keeps working.
- Support for a firmware version ends only if it cannot be avoided, for example because of a security problem. That needs its own issue, an announcement at least one release ahead, a clear message in the app and a tested way to update.

`tests/released_firmware` contains the source of each supported firmware version. CI builds each of them as a program for the test computer and connects the app to it. Only the sensor, the lamp and the chip are simulated. The camera's actions, photo cache, encrypted connection and wireless update are the released code. Run the same check on Linux or macOS with a C++ compiler and internet access:

```sh
python scripts/check_camera_compatibility.py
```

After changing the firmware, raise `FIRMWARE_VERSION` and record it with `python scripts/released_firmware.py`. Never edit or delete the record of a version that was part of an app release. CI rejects that.

## Translating the interface

English UI messages serve as the translation keys. New languages use a UTF-8 JSON object in `frontend/src/locales/<language-tag>.json`. Use a canonical language tag such as `fr`. The app discovers these files and lists each language by its native name.

Translate every message in the combined German catalogs (`deSetup.ts`, `deApi.ts`, `deFirmware.ts` and `deApp.ts` under `frontend/src`). Preserve placeholders such as `{value}`, measurement units and the meaning of destructive-action warnings. When adding an English message, update every catalog in the same change.

Run `python scripts/check_catalog_usage.py` to find keys without a source in the app or server, including messages assembled by the API. The browser test suite checks catalog completeness and placeholders. Native-speaker reviews are especially welcome for meter terminology, camera setup and firmware warnings. To report a wording issue, include the language, screen, current wording and suggested translation. Use English for screenshots illustrating the project README.
