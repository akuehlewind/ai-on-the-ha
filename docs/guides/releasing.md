# Maintainer guide to releases

Run **Actions → Candidate release → Run workflow** on the candidate branch to build and smoke-test both supported architectures. Each image compiles factory and OTA firmware for both supported boards using disposable credentials. A manual rehearsal does not push images. The checks workflow also produces a local installation archive. The firmware check builds a second camera per board with a fresh set of credentials, verifies both binaries, and reports elapsed time, compiler CPU time and the number of SDK objects reused per board.

For a private standalone deployment, `docker build --target with-firmware-seed -t ai-on-the-ha:seeded .` prepares the reusable SDK objects on the image builder. Build on the same host architecture as the deployment. This increases the image size and the time it takes to build the image. Camera-specific code still compiles locally. Published images populate the local cache during normal use.

The `checks` workflow also runs the app against every released camera firmware version, as described in [Keep installed cameras working](../../CONTRIBUTING.md#keep-installed-cameras-working). The tag workflow repeats it and builds no images if it fails. This uses a simulated sensor and does not replace a test with a physical camera.

Require the `checks` status check on the default branch when repository settings support it. Verify the run for the release commit before tagging.

1. Choose the next version as described in [Choose the version number](#choose-the-version-number). Update `VERSION` and the user-facing changes in `addon/CHANGELOG.md.template`. Regenerate `frontend/openapi.json` with `python scripts/export_openapi.py`, because it contains the version. If the camera firmware changed, follow [Release a camera firmware change](#release-a-camera-firmware-change). Merge the candidate to the default branch and verify its checks.
2. Check dependency licenses, upstream notices and the source of each shipped asset. Inspect release attachments and build logs for credentials, individual camera binaries and household data.
3. Tag the merged candidate commit with `v` followed by the exact contents of `VERSION`. The tag workflow tests the app and builds versioned images for amd64 and aarch64. The distribution workflow checks that each image can be pulled anonymously and prepares a draft GitHub Release with per-architecture SPDX inventories and checksums. Review its notes and artifacts and keep it as a draft until the catalog is merged.
4. Review the generated repository manifest, add-on configuration and changelog in the metadata artifact. The optional repository variable `CREATE_HA_UPDATE_PR=true` enables a metadata pull request. Otherwise, open that pull request yourself from the artifact's `ai_on_the_ha/` directory and `repository.yaml`. In both cases, update the image tag in `compose.yaml` in the same pull request, since the generator leaves that file alone. Merge it to the default branch to advertise the update to Home Assistant, then publish the draft release. Publish versions such as `0.1.1` as a normal release. Mark a version with an `-alpha.N` or `-beta.N` suffix as a pre-release. A tag or GitHub Release alone does not offer an update in Home Assistant.
5. On each supported HA OS architecture, test installing through the README button, opening ingress, enabling capture, MQTT discovery, upgrading from the previous release, and restoring a backup. Compare readings, settings and camera identity after update and restore. Update the app without updating the camera firmware and check that a new photo, a scheduled photo and the light still work. Note the camera firmware version you tested.
6. Before releasing version 1.0.0, qualify a physical meter through day and night, rollovers, communication outages and restarts. Record the test duration, successful captures, incorrect acceptances, latency and limitations. Release notes should identify the tested boards and versions.

The registry images and add-on repository metadata must be available to the user's Home Assistant instance. A local installation package uses separate storage and a separate slug. See [local installation and recovery](home-assistant.md).

## Choose the version number

App versions have the form `0.1.0`. Raise the last number for fixes and small improvements (`0.1.1`, `0.1.2`) and the middle number for larger new features (`0.2.0`). A leading `0` means that the project is at an early stage. Version 1.0.0 follows once the criteria in step 6 above are met. Versions up to `0.1.0-alpha.12` used an alpha suffix. Home Assistant treats `0.1.0` as newer than all of them.

The camera firmware has its own version number, which changes only when the firmware changes. The last version with a suffix is `0.1.0-alpha.7`. The next firmware change is released as `0.1.0`.

## Keep updates small

Home Assistant downloads only the image layers that changed. The candidate workflow therefore reuses the layers of the version currently named in `ai_on_the_ha/config.yaml`. An update that only changes the app downloads a few megabytes instead of the whole image.

Reused layers still receive package updates:

| Part | Rebuilt when |
| --- | --- |
| Python base image | its digest in `Dockerfile` changes, for example through Dependabot |
| Debian packages | Debian offers a newer version of any package the image adds, checked in every run. A new version of the kernel headers (`linux-libc-dev`) alone does not count, because they are only used for compiling and change often |
| ESPHome and its dependencies | the ESPHome version changes, or in the first release of a month |
| Python packages of the app | `requirements.txt` changes |

A rebuilt part also rebuilds the parts below it, so these updates are larger. In `Dockerfile`, keep steps that change often at the end. The job that checks the anonymous pull reports the download size in the run summary. If a small change reports several hundred megabytes, check the build log for steps that were not reused. To rebuild everything, run a release without the `cache-from` line.

## Release a camera firmware change

Published app images contain the firmware generator and the compiler. They contain no finished camera binaries, because each binary includes the Wi-Fi credentials and keys of one camera. The user's server compiles the firmware when a camera is set up or updated. It reuses compiled SDK components from its local cache when the board, SDK version and build options are unchanged.

1. Raise `FIRMWARE_VERSION` in `firmware/generator.py` whenever the generated firmware changes. The app offers an update only when this version is higher than the version a camera last reported. Without the change, existing cameras keep the old firmware and the app shows them as up to date.
2. Run `python scripts/released_firmware.py` and commit the new folder in `tests/released_firmware`. From this release on, the app is checked against this version permanently.
3. Leave `SETTLED_CAPTURE_VERSION` and `AUTONOMOUS_CAPTURE_VERSION` at the versions that introduced those features. The server uses them to decide what an installed camera supports. If `FIRMWARE_VERSION` is an alias of one of them, give it its own value.
4. Run `python scripts/check_firmware.py` in an environment with ESPHome and ccache, or rely on the candidate workflow, which runs it in both images. This confirms that the firmware compiles. It does not test a camera.
5. On a physical board, install the previously released firmware and update it over Wi-Fi from the app. The upload has a limit of 180 seconds. Check that the camera reconnects, reports the new version and returns a photo, and that its pairing, readings and settings are unchanged. Verify USB recovery as well.
6. State in the update notes what the new firmware improves, that cameras keep working without it and whether USB may be required.

After installing the app update, users see **Firmware update available** for each eligible paired camera and start the update there. With MQTT, Home Assistant lists the same updates under **Settings → Updates**. Cameras with **Automatic updates** enabled update at their scheduled time. Installing the app update alone does not change a camera.

## Write the update notes

Write the current version’s notes in English in `addon/CHANGELOG.md.template` before tagging. Keep the `## {{ version }}` heading. The catalog generator puts this entry first in `ai_on_the_ha/CHANGELOG.md` and preserves earlier entries. Use the same entry for the GitHub release.

- Lead with an action users can now take or a symptom the update fixes. Name affected hardware or setups when that helps someone decide whether to update.
- Put required actions or breaking changes first. Explain when to act, how to migrate and what happens to existing readings, settings or camera firmware when these are affected.
- Describe only what this version changes. Leave out parts that stay the same, such as unchanged camera firmware, and general advice or limitations that already existed. These belong in the documentation. Mention a limitation only when this version introduces, changes or removes it.
- Keep each bullet to one user-visible change. Include dependency updates when they explain a benefit, fix or compatibility change.

Before publishing, compare the entry with the changes since the previous tag. Check that the generated heading matches the version offered by the catalog and that the previous entry is still present. During the HA upgrade test, open the update dialog and verify the notes before selecting **Update**.

## Verify Home Assistant updates

Use one repository URL and app slug across three consecutive versions. A private Home Assistant OS test instance and a local web server that delivers a sample JPEG as a network camera are sufficient for this check.

| Stage | Procedure | Passing result |
| --- | --- | --- |
| Initial installation | Install through the README button, save a sample reading and reference photo, then create a backup. | The installed version matches the manifest. The reading and photo are available after restart. |
| Manual update | Turn off automatic updates. Publish the next compatible version and install the update offered by Home Assistant. | Home Assistant offers the expected version. The reading, photo and settings survive the update. |
| Automatic update | Enable **Auto update**, publish a subsequent compatible version and allow for the Supervisor update schedule. | The installed version advances without intervention. The saved reading, photo and settings are still available. |

Record the host architecture, versions and result at each stage. The app version in the repository manifest must match the published image tag. Camera firmware has a separate update mechanism. [Home Assistant update behaviour](https://www.home-assistant.io/common-tasks/general/updating/)
