# AI on the HA

Set up a camera and meter, take a camera snapshot, mark individual digits or red pointer dials and try an experimental reading. Teach mechanical digits from your own photos or check a seven-segment display directly. The local alpha also supports scheduled snapshots from an explicitly allowed camera and records manual starting values.

**Unreleased alpha.** Experimental USB installation, encrypted camera capture and automatic MQTT publication of valid readings are available for testing. New photos generate estimates once reading areas are saved. Accepted readings are published when MQTT is enabled. Physical hardware qualification is pending. The app supports English and German. The offline concept simulates hardware actions.

- [Set up a camera and publish confirmed readings](docs/implementation/commissioning.md)
- [Install the local Home Assistant test package](docs/implementation/local-package.md)
- [Test USB without Home Assistant](docs/implementation/running.md#usb-test-without-home-assistant)
- [Run locally](docs/implementation/running.md)
- [Try the offline setup concept](docs/mockups/onboarding.html)
- [Prepare Home Assistant releases](docs/implementation/releases.md)
- [Contribute and run tests](CONTRIBUTING.md)
- [Report a security issue](SECURITY.md)
- [Project license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md)
