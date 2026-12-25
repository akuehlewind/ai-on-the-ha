# Recognition and model plan

## Independent implementation boundary

Implement behavior from documented mathematical operations, product contracts and project-owned tests. Do not translate or copy third-party source, UI assets, fixtures or configuration formats. Studying general architecture does not establish permission to redistribute an implementation or model. Keep a provenance inventory for any actual dependencies, datasets and weights. Required attribution for dependencies must never be stripped.

## Pipeline

1. Decode a bounded-size JPEG; reject corrupt content and excessive dimensions before expensive processing.
2. Normalize configured orientation; evaluate sharpness and exposure signals.
3. Align to a reference using configured stable anchors, with bounded transform and explicit failure thresholds.
4. Extract regions in canonical reference coordinates, preserving diagnostic transform metadata.
5. Apply preprocessing specified by each model manifest, including color order, tensor shape, normalization and quantization.
6. Run a backend adapter that returns typed outputs; validate shapes and finite values.
7. Decode digit-wheel, pointer or electronic-display results through distinct implementations.
8. Assemble ordered decimal positions and handle transitions with explicit ambiguity rules.
9. Validate the candidate against temporal state; return a structured decision.

The recognition package has no Home Assistant, database or HTTP dependencies. Given identical input, profile and model version, it must produce reproducible outputs within a declared numeric tolerance.

## Display families

Mechanical wheels need intermediate-position handling; a partially rolled digit is not an ordinary printed character. Pointer dials need direction, zero angle and decimal-place configuration. Mixed meters require cross-position consistency at carries. LCD and LED displays require their own validated preprocessing/models, including incomplete segments and flicker exposure cases. Generic OCR is an experimental baseline, not a guaranteed replacement for all these cases.

## Models are a feasibility dependency

S04 must establish at least one independently redistributable recognition path before the product promises working recognition. Options are appropriately licensed weights with verified provenance, or training project-owned models on permissioned datasets. An adapter with fake predictions does not satisfy this gate. Model development may become a separate substantial workstream if no suitable weights are available.

Each manifest includes model id/version, SHA-256, license/provenance record, supported display family, tensor contracts, preprocessing, decoder version, runtime compatibility and validated metrics. Downloaded files are checked against the manifest. Do not load arbitrary pickle or executable Python as a model format. Changes to weights or preprocessing create a new model version.

## Validation rules

Accept only a complete, unambiguous reading that passes image, alignment, region and temporal checks. Bound permitted increase by elapsed time and configured maximum physical consumption. Do not silently clamp values, replace suspicious digits with the previous reading, or treat a neural score as a calibrated probability.

On initial setup, require a user-confirmed starting value. After prolonged downtime, apply a defined recovery policy rather than an arbitrary fixed jump threshold. Recognize counter wrap only with configured capacity and supporting evidence. Meter replacement creates a new epoch. A manual correction records actor, reason, old/new values and timestamp. Never mutate old observations to make current state look consistent.

## Dataset and metrics

Keep raw user images local by default. Sharing test images requires explicit permission; remove unnecessary identifiers before publication. Store fixture labels, camera/display family, exposure conditions and expected ambiguity. Split train/validation/test data by meter or recording session to prevent near-duplicate leakage.

Required cases: stationary readings, slow digit carries, multiple simultaneous carries, pointer wrap, reflections, darkness, blur, camera displacement, damaged files, missing regions, LCD segments, LED exposure artifacts, downtime and plausible-looking wrong digits.

Report full-reading exact-match rate, accepted-reading precision, rejection rate, per-family results, alignment failure rate, p50/p95 latency and peak memory. Digit accuracy alone is insufficient. Calibrate confidence thresholds on validation data and freeze them before final held-out evaluation. Include replay tests of entire time sequences, not only isolated images.

## Device-independent commissioning and release decision

Use the display mechanism as the recognition target. A single device may have a wheel
register plus several dials. Meter quantity selects the unit and plausibility policy.
The intended commissioning flow is one photo, automatic region proposals overlaid on
the actual meter face, and a single confirmation of the assembled reading, decimal
point and unit. Ask about only unresolved items, such as a dial multiplier, direction
or zero position. Persist these in the profile. Reuse its registration and canonical
coordinates on subsequent photos. A changed camera pose should trigger registration;
repeated registration failure should request repositioning or a new reference.

Measure three stages separately:

1. **Discovery** on an initially unmarked photo. Label regions, types, order, decimal
   places and dial zeros. Count missed and spurious regions and the fraction of devices
   commissioned with one confirmation. Measure corrections and time to first valid
   reading. A manually supplied crop earns no discovery credit.
2. **Reading** on manually calibrated regions. Train a wheel reader on consecutive-digit
   pairs and travel phase. Vary typeface, wheel curvature, alignment, polarity, blur,
   glare and clipping. Add labeled real carry sequences, including simultaneous carries.
   For a dial estimate pivot and oriented tip with uncertainty and combine with the
   calibrated scale. For a segmented display measure local segment evidence, handle
   polarity and reject incomplete patterns. Treat dot-matrix displays as a separate,
   unqualified family. Calibrate abstention per family using real validation meters.
3. **Operation** by replaying timestamped whole-device sequences through the same
   acceptance and storage path as the scheduler. Include withheld meters, real
   consumption, legitimate carries, shifted cameras, missing photos and plausible but
   wrong candidates. Score accepted exact full readings, accepted wrong readings,
   rejected readable photos, rejected unreadable photos and longest gap between valid
   readings. Report timely arrival separately. An unknown reference label is unscored.

Collect labels from two independent readings for the release set and adjudicate
disagreements before evaluating. Split by physical device first, retaining a separate
unseen model evaluation. Keep every session, near-duplicate and augmentation of a
device in one split. Freeze weights, preprocessing, confidence thresholds and
plausibility settings before opening the release set. Label outcomes by mechanism,
lighting, carry and installation. Report denominators per family and uncertainty by
device. Repeated photos of a single static dial cannot establish fleet reliability.

Proposed starting targets, subject to operational review: at least 95% of readable
scheduled photos yield the exact full reading, and the one-sided 95% upper confidence
bound on the wrong fraction among accepted readings is below 0.1%, per supported
family. Also require no false acceptance in the deliberately unreadable challenge
set. In pilot deployments run a candidate in shadow, record disagreements locally
and review before promotion. Its output must not update the baseline during shadow
evaluation. Insufficient independent data means the target is unproven.

### Reproducing the current development comparison

The manually annotated [manifest](../scripts/recognition_eval/development.json)
records original source pages, original-file digests, EXIF-relative rotation, pixel
boxes and expected labels. Download each original from its source page into a local
directory using the filename in the manifest. The images are not distributed here.
Only boxes within the intended display area are scored. Dial annotation tolerance
is ten degrees for this exploratory comparison. Unknown wheel positions are excluded
from digit metrics and disqualify that group from a complete-group score.

From the repository root with runtime dependencies installed:

```sh
python scripts/wheel_dataset.py /tmp/wheel-training
python -m scripts.recognition_eval.benchmark /path/to/originals /tmp/wheel-training/templates.npz
```

The [recorded results](../scripts/recognition_eval/development-results.json) compare
individual readers before temporal checks. These are development photos used while
designing the candidates. They cannot serve as held-out release evidence. The
candidates are confined to the evaluation tools and do not write meter data.
