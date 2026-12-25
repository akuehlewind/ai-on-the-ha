# Application and per-device firmware updates

## Required product behavior

Home Assistant must discover application updates through the configured add-on repository and offer its normal update button. A GitHub release alone is insufficient: the served add-on configuration version and the corresponding published image must agree. Keep the add-on slug and repository identity stable so updates preserve the installed application.

Each enrolled camera has its own device card containing name, board profile, online status, installed firmware version, compatible available version and a **Update firmware** action. Do not equate server application version with camera firmware version.

## Device update state machine

`idle -> checking -> building -> uploading -> reconnecting -> succeeded`

A failure records the completed phase and a safe error code. After an interrupted upload, reconcile the device's actual running version before offering a retry. The button is disabled if the device is offline, its board/partition profile is incompatible, another job owns the device or the installation cannot perform firmware updates. Never invent installed firmware versions from the last attempted upload.

The first release may expose a firmware action only after the actual upload/reconnection workflow has passed its hardware acceptance checks. Until then, clearly state that firmware updating is unavailable in that build. Bulk updates are a later convenience and must serialize updates initially.

## Acceptance

- Two enrolled cameras can have different running firmware versions.
- Updating one camera leaves the other operational.
- UI refresh restores the job status without issuing another upload.
- Failure never changes the reported installed version to the requested version.
- A successful job requires the expected version and healthy reconnection from the physical camera.
- Configuration, credentials and calibration survive compatible firmware/application upgrades.
- The HA update path is verified by installing version A, publishing version B to the configured repository and updating through HA while preserving `/data`.

## Development workflow

The app compares the version last reported over the encrypted camera API with the version bundled in the installed app. Updating Home Assistant or the app does not immediately install camera firmware. A newer app may supply a new camera version. No external firmware feed is used. Version 0.1.0-alpha.2 adds adjustable LED intensity.

1. Open **Cameras**. The update action requires an older paired camera, an available compiler and a permitted address. Home Assistant requires the camera network in app settings. Standalone development supports loopback launch with `--local-camera` or `METER_BENCH_OTA=1` with an allowed network.
2. For an immediate update choose **Update firmware**, supply current Wi-Fi details if needed, then confirm **Build and update**. Keep the camera and server powered.
3. For unattended operation, set the shared time, time zone and Wi-Fi under **Settings**. Enable **Automatic updates** for each participating camera. The default is off. Saving the Wi-Fi details alone does not enable automatic updates.
4. The running server checks every five seconds. Each camera can start one scheduled attempt per local date during the hour starting at the selected time, ending by midnight. Saving inside this window can start an update immediately. A repeated daylight-saving hour does not trigger a second attempt. A skipped hour is missed. Busy cameras or a busy compiler wait within the window. Keep the server running. The browser may close.
5. The app probes the same paired device before compiling, again before sending the encrypted OTA image, and after restart. Success requires the expected version and a valid JPEG. Scheduled captures pause during verification and transfer. An interrupted update is recorded on server restart. Verify the camera before retrying. Failed updates can require USB recovery.

Wi-Fi storage is optional during initial USB setup. Saving credentials for updates creates an owner-only plaintext file under `device-keys`. Private migration snapshots and app backups can contain it. Protect them accordingly. **Forget Wi-Fi and disable updates** in global Settings clears shared and previously saved per-camera Wi-Fi and disables future scheduled attempts. It cannot revoke earlier backups, downloads or work already in progress.

The development workflow has simulated coverage. Before public release test two compatible versions on the physical board, confirm the partition layout, exercise interrupted transfers and verify that another camera continues taking photos.
