# Release qualification

Use this checklist to decide what a release can claim. Attach the candidate tag, source commit, per-architecture image digests, firmware version, hardware model, Home Assistant OS and Supervisor versions, test dates and results to each qualification report. Keep household measurements, unredacted logs and device identifiers in private test storage. Publish aggregate results and limitations.

## 1. Qualify the meter at its installation site

| Check | Proposed acceptance evidence |
| --- | --- |
| Scheduled capture | Run for seven consecutive days at a five-minute interval. Expect 2,016 slots. Report scheduled slots, unique fresh captures, accepted readings, retries, timeouts, longest gap and planned downtime separately. Initial target is at least 99% of slots delivering a fresh photo within the interval. |
| Correct readings | Compare the entire register, including all decimal places, against independently read photos. Include daytime, darkness, changes in consumption, wheel transitions and periods of zero use. Review all anomalies and a preselected sample of successes. One confirmed incorrect acceptance blocks promotion until fixed and replayed. Publish the number of labeled observations. |
| Capture latency | Time manual request to newly visible photo. Report sample size, median, p95 and timeout rate. Also record request to first image byte, first byte to complete image, and complete image to display. The proposed p95 target is five seconds at the stated resolution, board and network conditions. Include cold and warm runs. |
| Recovery | In a separate fault-test window interrupt Wi-Fi, camera power, the app and the MQTT broker individually. Verify eventual fresh capture, correct timestamps and recovery of publication. Check duplicate and stale readings after reconnection. |
| Resource use | Record image retention, free disk, peak RSS and queue length throughout the run. Confirm bounded retained images, a draining queue and preserved history after restart. Measure firmware compilation separately from idle and normal capture. |

Fix mounting, orientation and illumination before collecting the baseline. Record the starting register and time independently. Preserve labeled evidence locally before photo retention removes it. Mark hardware or software changes during the run and repeat affected measurements. Check additional supported meter families on held-out physical meters using the [recognition qualification criteria](../recognition.md). Report unsupported or untested combinations in the release notes.

## 2. Review the public distribution

- Assemble a clean candidate tree using an explicit inventory. Include source, build inputs, tests, redistributable fixtures, user and contributor documentation, workflows and license files. Review each remaining path. Inspect the final source archive, local installation package, browser bundle, OCI layers and release attachments.
- Review text, filenames, file metadata, screenshots, browser source maps, logs and sample configurations for private content. Check Git branches, tags, commits and large-file objects if publishing existing history. Review public CI logs and artifacts with the same standard. Rotate any credentials previously disclosed.
- Separate current user documentation from prototypes, internal planning and superseded instructions. Reproduce the quick start from a clean machine using public resources. Document supported hardware, privacy, backup and recovery, uninstall, update behavior and known limitations.
- Confirm ownership and choose the project license. Create a versioned inventory by shipped artifact covering direct and transitive packages, native libraries inside wheels, OS packages, compiler, flashing stubs, generated firmware, icons, board illustrations, fonts, models and fixtures. Record source, version or digest, SPDX expression, applicable terms, required notices and disposition. Require evidence for every redistributed asset. Replace unresolved assets before release.
- Deliver license texts, notices, SBOMs and applicable corresponding source with a tested retrieval path for each release. Keep private provisioning parameters separate from redistributable build inputs. Have the rights holder resolve ambiguous combined-work or redistribution questions before publishing binaries. See the [distribution review](distribution-review.md).
- Provide contributor setup, support and private security-reporting instructions, supported versions and a changelog. Assign ownership for releases, dependency updates and incident response.

## 3. Verify changes continuously

| Trigger | Required checks |
| --- | --- |
| Pull request | Existing format, type, OpenAPI drift, Python coverage, browser behavior and visual checks. Add frontend lint and focused unit tests for period boundaries, state transitions and async navigation; test keyboard access and automated accessibility checks on setup and reading correction. Check public content, secret scanning, dependency and license changes. |
| Scheduled run | Audit production dependencies and built images against current advisories. Build both advertised board profiles from a clean toolchain, exercise broker outage and recovery, and replay frozen labeled reading sequences. Assign an owner and deadline to actionable findings. |
| Release tag | Build once for amd64 and aarch64. Smoke-test, generate SBOMs, record provenance, verify signatures or attestations and anonymous pulls by digest. Confirm the tested digests match the distributed images. Publish checksums, release notes, compatibility and recovery instructions. |
| Release candidate on HA OS | Test the exact images and repository metadata on both supported architectures. Exercise install, ingress, persistence, real capture, MQTT discovery and units, restart, backup and restore, and update from the previous release. Run the advertised USB and OTA paths on real boards, including interruption and recovery. |

Retain the existing coverage floors in [engineering quality](../quality.md). Add regression cases for every incident involving a wrong accepted reading, lost configuration, duplicate publication or failed migration. Require passing checks and review on the release branch. Pin third-party actions to reviewed commit hashes and base images to digests, automate update proposals, restrict write permissions to publishing jobs and separate untrusted pull requests from release credentials. Block untriaged critical or high findings in shipped artifacts and document any justified, time-limited exceptions.

## 4. Prove the Home Assistant update path

1. Install candidate A through the repository link in the README on a clean HA OS instance. Follow the confirmation and installation steps as a new user. Verify ingress, camera setup, initial reading and MQTT delivery to a real HA entity.
2. Build candidate B and publish its images. After anonymous pull verification, merge the matching generated repository manifest. Verify HA detects B, displays the changelog and updates the app. Exercise manual update and the user's enabled automatic-update setting separately.
3. Compare meter identity, history, calibration, camera pairing, credentials, capture interval and MQTT entity identity before and after the update. Verify the next scheduled reading. Verify camera firmware stays on its independently selected version.
4. Restore the pre-update backup to a clean instance and compare the same state. Test rollback using the documented restore path, including an incompatible schema migration. Record recovery time.
5. Have a second person reproduce installation and their first confirmed reading from the public README. Fix every undocumented step before calling the release stable.

A local package has a separate slug and storage. Use it for early HA OS testing; use repository candidates A and B for distribution and update qualification. See the [release procedure](releases.md) and [Home Assistant repository guide](https://contributors.home-assistant.io/apps/guides/repository/).
