# Maintainer guide to releases

Run **Actions → Candidate release → Run workflow** on the candidate branch to build and smoke-test both supported architectures. Each image compiles factory and OTA firmware for both supported boards using disposable credentials. A manual rehearsal does not push images. The checks workflow also produces a local installation archive.

Require the `checks` status check on the default branch when repository settings support it. Verify the run for the release commit before tagging.

1. Update `VERSION` and the user-facing changes in `addon/CHANGELOG.md.template`. Camera firmware and application versions are independent. Verify tests on the candidate commit.
2. Check dependency licenses, upstream notices and the source of each shipped asset. Inspect release attachments and build logs for credentials, individual camera binaries and household data.
3. Tag the candidate commit with `v` followed by the exact contents of `VERSION`. The tag workflow tests the app and builds versioned images for amd64 and aarch64. The distribution workflow checks that each image can be pulled anonymously and prepares a draft GitHub Release with per-architecture SPDX inventories and checksums. Review its notes and artifacts before publishing.
4. Review the generated repository manifest, add-on configuration and changelog in the metadata artifact. The optional repository variable `CREATE_HA_UPDATE_PR=true` enables a metadata pull request. Merge the reviewed metadata to the default branch to advertise the update to Home Assistant.
5. On each supported HA OS architecture, test installing through the README button, opening ingress, enabling capture, MQTT discovery, upgrading from the previous release, and restoring a backup. Compare readings, settings and camera identity after update and restore.
6. Before marking a release stable, qualify a physical meter through day and night, rollovers, communication outages and restarts. Record the test duration, successful captures, incorrect acceptances, latency and limitations. Release notes should identify the tested boards and versions.

The registry images and add-on repository metadata must be available to the user's Home Assistant instance. A local installation package uses separate storage and a separate slug. See [local installation and recovery](home-assistant.md).

## First public alpha update trial

Use the same repository URL and app slug throughout the trial. A Home Assistant OS test instance on a private network is sufficient. A JPEG fixture and a meter with a saved reading are enough to check installation and data retention before moving a camera to a physical meter.

| Release | Test on Home Assistant OS | Evidence to record |
| --- | --- | --- |
| `0.1.0-alpha.1` | Install the first public alpha through the README button. Open the app and save a meter, a reading and a reference photo. Make a backup. | Host architecture, installed version, meter name and reading, and whether the reference photo opens. |
| `0.1.0-alpha.2` | With automatic updates off, publish the next image and manifest. Check that Home Assistant offers the update, then install it from the app page. | Offered and installed versions, successful restart, and whether the same reading, photo and settings are present. |
| `0.1.0-alpha.3` | Enable **Auto update** on the installed app before releasing this compatible version. Leave it available for at least one full day and allow time for the Supervisor's update check. | Whether the installed version advances without intervention, when it happens, and whether the saved data can still be opened. |

Publish the next test release after recording the result of the preceding step. The app version in the repository manifest and the image tag must match. These releases exercise the Home Assistant app update path. Camera firmware has its own update controls. [Home Assistant update behaviour](https://www.home-assistant.io/common-tasks/general/updating/)
