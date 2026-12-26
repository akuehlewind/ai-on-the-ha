# Maintainer guide to releases

Run **Actions → Candidate release → Run workflow** on the candidate branch to build and smoke-test both supported architectures. Each image compiles factory and OTA firmware for both supported boards using disposable credentials. A manual rehearsal does not push images. The checks workflow also produces a local installation archive. The firmware check builds a second camera per board with a fresh set of credentials, verifies both binaries, and reports elapsed time, compiler CPU time and the number of SDK objects reused per board.

For a private standalone deployment, `docker build --target with-firmware-seed -t ai-on-the-ha:seeded .` prepares the reusable SDK objects on the image builder. Build on the same host architecture as the deployment. This increases the image size and the time it takes to build the image. Camera-specific code still compiles locally. Published images populate the local cache during normal use.

Require the `checks` status check on the default branch when repository settings support it. Verify the run for the release commit before tagging.

1. Update `VERSION` and the user-facing changes in `addon/CHANGELOG.md.template`. Camera firmware and application versions are independent. Verify tests on the candidate commit.
2. Check dependency licenses, upstream notices and the source of each shipped asset. Inspect release attachments and build logs for credentials, individual camera binaries and household data.
3. Tag the candidate commit with `v` followed by the exact contents of `VERSION`. The tag workflow tests the app and builds versioned images for amd64 and aarch64. The distribution workflow checks that each image can be pulled anonymously and prepares a draft GitHub Release with per-architecture SPDX inventories and checksums. Review its notes and artifacts before publishing.
4. Review the generated repository manifest, add-on configuration and changelog in the metadata artifact. The optional repository variable `CREATE_HA_UPDATE_PR=true` enables a metadata pull request. Merge the reviewed metadata to the default branch to advertise the update to Home Assistant.
5. On each supported HA OS architecture, test installing through the README button, opening ingress, enabling capture, MQTT discovery, upgrading from the previous release, and restoring a backup. Compare readings, settings and camera identity after update and restore.
6. Before marking a release stable, qualify a physical meter through day and night, rollovers, communication outages and restarts. Record the test duration, successful captures, incorrect acceptances, latency and limitations. Release notes should identify the tested boards and versions.

The registry images and add-on repository metadata must be available to the user's Home Assistant instance. A local installation package uses separate storage and a separate slug. See [local installation and recovery](home-assistant.md).

## Write the update notes

Write the current version’s notes in English in `addon/CHANGELOG.md.template` before tagging. Keep the `## {{ version }}` heading. The catalog generator puts this entry first in `ai_on_the_ha/CHANGELOG.md` and preserves earlier entries. Use the same entry for the GitHub release.

- Lead with an action users can now take or a symptom the update fixes. Name affected hardware or setups when that helps someone decide whether to update.
- Put required actions or breaking changes first. Explain when to act, how to migrate and what happens to existing readings, settings or camera firmware when these are affected.
- Include known limitations that affect use of this version. Distinguish tests on physical hardware from automated checks.
- Keep each bullet to one user-visible change. Include dependency updates when they explain a benefit, fix or compatibility change.

Before publishing, compare the entry with the changes since the previous tag. Check that the generated heading matches the version offered by the catalog and that the previous entry is still present. During the HA upgrade test, open the update dialog and verify the notes before selecting **Update**.

## Verify Home Assistant updates

Use one repository URL and app slug across three consecutive versions. A private Home Assistant OS test instance, a sample JPEG and a synthetic meter reading are sufficient for this check.

| Stage | Procedure | Passing result |
| --- | --- | --- |
| Initial installation | Install through the README button, save a sample reading and reference photo, then create a backup. | The installed version matches the manifest. The reading and photo are available after restart. |
| Manual update | Turn off automatic updates. Publish the next compatible version and install the update offered by Home Assistant. | Home Assistant offers the expected version. The reading, photo and settings survive the update. |
| Automatic update | Enable **Auto update**, publish a subsequent compatible version and allow for the Supervisor update schedule. | The installed version advances without intervention. The saved reading, photo and settings are still available. |

Record the host architecture, versions and result at each stage. The app version in the repository manifest must match the published image tag. Camera firmware has a separate update mechanism. [Home Assistant update behaviour](https://www.home-assistant.io/common-tasks/general/updating/)
