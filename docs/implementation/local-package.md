# Test a local Home Assistant app

The local alpha uses its own slug and storage. It can be installed before a distribution repository is published. It does not subscribe to repository updates. Keep the local installation until any migration has been verified.

1. Run the following command at the project root or use the local test package from a successful checks workflow.
2. Extract the archive into the Home Assistant local apps directory. Check for a single folder level at `local_apps/ai_on_the_ha_local/config.yaml`. See the [local app guide](https://contributors.home-assistant.io/apps/first-app/).
3. Refresh the app store, find **AI on the HA (Local)** under local apps and install it. Allow time and network access to build the container. Start it and open its web interface.
4. Choose **Add camera** and begin with a JPEG. Mark reading areas and check the estimate before configuring a physical camera. See [commissioning](commissioning.md).
5. Verify the readings and settings after restart. Before replacing a local package, back up the installation. Use the [release checklist](releases.md) for a repository-based upgrade test.

```sh
python3 scripts/package_local.py --output local-build/local-app.tar.gz
```

## Development and test cadence

Run the application on the development machine for daily UI, recognition and camera work. Vite reloads frontend changes immediately. Run the local [project checks](running.md) and browser tests before preparing a Home Assistant test build.

Use a local app on Home Assistant OS for the first integration test and for changes to ingress, add-on options, MQTT entities, persistent data or USB access on the Home Assistant host. For another iteration, update the source folder using the same slug and rebuild the installed app. Keep the existing installation and its persistent data.

The repository check workflow creates a local app archive after tests pass. Once the source repository and image registry are configured, use deliberately versioned candidates to exercise the [repository update path](releases.md). A candidate can be tested before a public launch. The test target must be able to access the repository metadata and pull the matching image.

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
