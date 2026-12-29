# Test a local Home Assistant app

This guide is for testing a build from a checkout. To use the released app, follow [Install in Home Assistant](../../README.md#install-in-home-assistant). The local package uses its own slug and storage and does not receive updates from the repository. Keep the local installation until any migration has been verified.

1. Run the following command at the project root or use the local test package from a successful checks workflow.
2. Extract the archive into the Home Assistant local apps directory. Check for a single folder level at `local_apps/ai_on_the_ha_local/config.yaml`. See the [local app guide](https://contributors.home-assistant.io/apps/first-app/).
3. Refresh the app store, find **AI on the HA (Local)** under local apps and install it. Allow time and network access to build the container. Start it and open its web interface.
4. Choose **Add meter** and connect a camera. On its first clear photo, check the detected reading areas and compare the value with the physical register. See [camera setup](camera.md).
5. Verify the readings and settings after restart. Before replacing a local package, back up the installation. Restore a backup if an upgrade fails.

```sh
python3 scripts/package_local.py --output local-build/local-app.tar.gz
```

## Optional USB on the Home Assistant host

The default archive requests no host serial devices. To test a dedicated port, append `--serial-device /dev/ttyUSB0` to the packaging command, substituting the actual port. Only numbered ttyUSB and ttyACM paths are supported. The generated manifest maps one [host device](https://contributors.home-assistant.io/apps/reference/configuration/). This option applies only to ingress deployments.

After the build choose **Install via Home Assistant**. Verify the physical adapter on the indicated port each time. Port numbers may change after reconnection. Confirming erases the attached ESP32, including its previous firmware. An interrupted or failed write may require USB recovery. Rebuild before retrying. The write consumes the temporary factory image. A separate encrypted camera check verifies identity and a usable photo.

## Offline data migration

Stop the source app and use a trusted machine with access to its workbench directory (normally `/data/workbench` inside the container). From the source checkout run the following commands with new destination directories.

```sh
python3 -m scripts.recovery backup /path/to/workbench /private/snapshot
python3 -m scripts.recovery restore /private/snapshot /private/restored-workbench
```

Snapshots include the database, referenced photos and camera keys in unencrypted form. Protect them like passwords. Preserve app options separately. Verify restored ownership and permissions before starting the destination. Keep the source stopped while testing schedules and publication to prevent duplicate work. A database-only migration backup cannot replace this full copy.
