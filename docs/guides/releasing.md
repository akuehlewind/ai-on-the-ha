# Maintainer guide to releases

Run **Actions → Candidate release → Run workflow** on the candidate branch to build and smoke-test both supported architectures. A manual rehearsal does not push images. The checks workflow also produces a local installation archive.

1. Update `VERSION` and the user-facing changes in `addon/CHANGELOG.md.template`. Camera firmware and application versions are independent. Verify tests on the candidate commit.
2. Check dependency licenses, upstream notices and the source of each shipped asset. Inspect release attachments and build logs for credentials, individual camera binaries and household data.
3. Tag the candidate commit with `v` followed by the exact contents of `VERSION`. The tag workflow tests the app and builds versioned images for amd64 and aarch64. The distribution workflow checks that each image can be pulled anonymously and prepares a draft GitHub Release with per-architecture SPDX inventories and checksums. Review its notes and artifacts before publishing.
4. Review the generated repository manifest, add-on configuration and changelog in the metadata artifact. The optional repository variable `CREATE_HA_UPDATE_PR=true` enables a metadata pull request. Merge the reviewed metadata to the default branch to advertise the update to Home Assistant.
5. On each supported HA OS architecture, test installing through the README button, opening ingress, enabling capture, MQTT discovery, upgrading from the previous release, and restoring a backup. Compare readings, settings and camera identity after update and restore.
6. Before marking a release stable, qualify a physical meter through day and night, rollovers, communication outages and restarts. Record the test duration, successful captures, incorrect acceptances, latency and limitations. Release notes should identify the tested boards and versions.

The registry images and add-on repository metadata must be available to the user's Home Assistant instance. A local installation package uses separate storage and a separate slug. See [local installation and recovery](home-assistant.md).
