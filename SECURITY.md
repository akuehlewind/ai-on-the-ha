# Reporting a security issue

Use **Security → Report a vulnerability** on GitHub when private reporting is available. If the option is unavailable, open an issue asking the maintainer for a private contact channel. Share reproduction details privately. Include the affected app and firmware versions and the installation method. Remove credentials, network addresses, meter photos and household readings from attachments.

Security fixes currently target the latest development version. Stable releases and a long-term support policy are pending.

## Dependency monitoring

The camera input pipeline accepts JPEGs and opens them with Pillow’s JPEG decoder. The application does not evaluate expressions with Pillow ImageMath. The December 2026 ImageMath advisory affects the pinned Pillow release. Track the upstream fix and retest image handling when a patched package is available. [Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
