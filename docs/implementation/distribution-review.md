# Distribution review

Review the published source, frontend bundle, add-on image, camera firmware and optional model files as separate artifacts. Record the version, upstream source, license and required notices for each dependency used in a shipped artifact, including transitive dependencies. Include the platform base image, installed Debian packages, firmware toolchain components, browser flashing stubs and bundled assets. A package manifest or software bill of materials is the starting inventory. Verify license texts and any source-distribution requirements against the versions actually shipped.

## Initial inventory

| Component | License reported by the pinned package or upstream | Distribution notes |
| --- | --- | --- |
| React and React DOM 18.3.1 | MIT | Browser bundle |
| React Aria Components 1.23.0 | Apache-2.0 | Browser bundle |
| Lucide React 0.468.0 | ISC | Browser icons |
| esptool-js 0.5.4 | Apache-2.0 | Check notices and provenance of bundled flashing stubs as well |
| FastAPI 0.168.0 | MIT | Add-on Python environment |
| Pillow 13.0.0 | MIT-CMU | Check native libraries bundled in the platform-specific wheels |
| aioesphomeapi 46.34.0 | MIT | Add-on Python environment |
| Paho MQTT 2.1.0 | EPL-2.0 OR BSD-3-Clause | Record the selected license and ship its terms |
| ESPHome 2026.11.3 | MIT for Python and GPLv3 for the C++ runtime | Check the package contents and the generated firmware independently |
| RapidOCR and candidate PP-OCR weights | Apache-2.0 according to upstream | Candidate only. Select the exact model and verify its upstream terms and any notices |
| ONNX Runtime | MIT | Candidate only. Review third-party notices for the chosen CPU build |

Sources for the candidates and firmware are the [pinned ESPHome license](https://github.com/esphome/esphome/blob/2026.11.3/LICENSE), [RapidOCR model license inventory](https://github.com/RapidAI/RapidOCR/blob/main/python/MODEL_LICENSES.md), and [ONNX Runtime license](https://github.com/microsoft/onnxruntime/blob/main/LICENSE).

The project code uses the [MIT License](../../LICENSE). See [third-party notices](../../THIRD_PARTY_NOTICES.md) for asset attribution. This inventory covers selected components and is not the final notices file. Build the full inventory from the actual release artifacts, retain required copyright and license texts, and prepare the corresponding-source delivery method for redistributed GPL-covered code and binaries. Review the compiler image and any separately distributed factory and OTA binaries. Keep Wi-Fi credentials and per-camera keys out of published artifacts and source archives.

Before shipping a model, record the exact upstream model card, version, SHA-256, license and any separately licensed preprocessing code, dictionaries or fixtures. Confirm redistribution, modification and commercial use terms as applicable. Include the model's required license text and notices. No model is currently bundled.

## Home Assistant compatibility

The Home Assistant manifest targets `aarch64` and `amd64`, corresponding to OCI `linux/arm64` and `linux/amd64`. Each release job starts the built image offline and checks application startup, the compiled frontend, the authenticated API and the ESPHome CLI before it pushes that image. The test runs in standalone mode inside the image. Home Assistant uses the [Supervisor app configuration and ingress](https://contributors.home-assistant.io/apps/reference/configuration/).

For the first public release, validate the actual tagged images under Home Assistant OS on the supported architectures. Exercise ingress, installation and update with preserved `/data`, recovery from backup, capture from an authorized camera, and the USB or OTA paths advertised for the release. Ingress authorization and host hardware access are outside the container start test.

OCR remains optional and CPU-based. Before bundling it, test model loading and inference with the same fixture in each release image with network access disabled. Measure peak memory and latency on representative ARM64 and AMD64 hosts while normal capture runs. Use the existing manual setup and reading path when the OCR adapter is unavailable.
