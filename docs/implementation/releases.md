# Alpha release and Home Assistant update path

Use the [release qualification checklist](release-qualification.md) to record field, distribution and HA OS acceptance evidence.

## Version ownership

`VERSION` is the authoritative application/add-on candidate version. The first
candidate is `0.1.0-alpha.1`; it has not been published. Firmware and protocol
versions remain independent, and database schema migrations keep their own
version sequence. Update documentation and compatibility notes when any of
these change; do not infer firmware or schema compatibility from the app tag.

## Candidate release workflow

Review [distribution and platform compatibility](distribution-review.md) before publishing the artifacts.

The release workflow publishes images only when a manually pushed `v*` Git tag matches
`VERSION` exactly. It calls the reusable check workflow before building the root
`Dockerfile` for `amd64` and `aarch64`; review metadata is emitted only after
both images build, pass an offline startup check and push successfully. It pushes
`ghcr.io/<owner>/ai-on-the-ha-{amd64,aarch64}:<version>`. It also uploads
a generated `home-assistant-addon-repository-<version>` artifact containing a
reviewable add-on repository skeleton. It verifies anonymous access to both published images. By default the workflow stops at the review artifact. Set the repository variable CREATE_HA_UPDATE_PR to true and allow workflow pull requests to propose the metadata on a separate branch of the same repository. The default branch must still target the candidate version. Review the changelog and manifest before merging. The workflow never creates tags, merges the proposal or publishes a GitHub Release.

The GitHub repository owner/name is intentionally not hard-coded here.
`prepare_release.py --repository owner/name --output PATH` requires that input
and writes `repository.yaml`, `ai_on_the_ha/config.yaml`, `CHANGELOG.md`,
`DOCS.md`, and the original 128 × 128 `icon.png`. It creates a review README
only when the output directory does not already contain one. The optional
`--version` must match `VERSION` exactly, and the generated changelog heading
must match it. When regenerating into an existing output, the generator adds
the new versioned notes while retaining earlier changelog entries.
The generated manifest uses the normalized lowercase owner for GHCR image paths.
Review these files before committing them to the default branch of the intended
Home Assistant add-on repository. The generated repository config refers to
the versioned GHCR image. This repository's root `Dockerfile` must exist before
the release workflow can build images.

## How Home Assistant sees updates

Home Assistant checks the add-on repository's `config.yaml` on its default
branch for the add-on version. A GitHub Release or container tag alone does not
make an update appear in Home Assistant. For each accepted release, publish the
matching generated `config.yaml` update to the configured distribution
repository's default branch, after reviewing the workflow artifact. Until a
real owner/repository is selected, metadata is reviewed and placed in a
reachable repository, and an image is published, there is no installable
repository URL or update claim.

The manifest enables ingress on port 8099 and stores application data under
the persistent `/data` volume provided automatically to each Home Assistant
app. No extra directory mapping is needed. The official [app configuration
reference](https://developers.home-assistant.io/docs/apps/configuration/) states
that `/data` is always mounted and writable. Home Assistant authenticates the ingress session. The app accepts only
the Supervisor socket peer in add-on mode and rejects forwarded identity claims
from other clients. Standalone mode requires a separate token.
See the [ingress guide](https://contributors.home-assistant.io/apps/guides/ingress/).

## Update dialog

Check that Settings lists the app with its icon. Open the update and compare
installed and available versions, human-readable changes and the camera firmware
impact. Check the backup and skip controls provided by Home Assistant. Install
the update and verify that images, reading areas and manual values survive.
No camera should be flashed by this action.

## Release acceptance and rollback

Before a candidate is promoted, review changelog entries, test database upgrade
and restore behavior, verify both architecture images and their digests, inspect
the generated config, and verify a clean Home Assistant install/update on each
supported architecture. Keep prior versioned image tags available. A rollback
may require restoring a matching `/data` backup if the schema migration is not
backward compatible. Do not label an update as safe until its migration and
restore path are tested.

## Private build rehearsal

Use **Actions → Candidate release → Run workflow** on the candidate branch to run checks, build both architectures and exercise their startup without pushing images or changing Home Assistant metadata. The tag-triggered path additionally publishes the tested images and verifies anonymous pulls.
