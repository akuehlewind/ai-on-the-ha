# Engineering quality and definition of done

## Code standards

Python uses typed public interfaces, strict checking for domain modules, Ruff formatting/linting and pytest. TypeScript uses strict mode, ESLint, a consistent formatter and generated API types. Exact tool versions/configuration are fixed in S02. No blanket type-check suppression, untracked TODO stubs or catch-all exceptions that hide failure.

Keep domain logic independent of frameworks. Prefer small explicit modules over premature abstraction. Validate all boundary input. Use dependency injection where it enables deterministic tests, not as a framework of its own. Comments explain constraints and non-obvious decisions; they do not narrate syntax.

Use structured, redacted logs with correlation, device, capture and job identifiers. Never log credentials, full personalized firmware configuration or unbounded model outputs. Errors are typed and mapped to stable user-visible codes.

## Required verification

- Unit tests for decimal assembly, carry behavior, validation, state transitions and migration invariants.
- Contract tests for API schemas, firmware/capture protocol and MQTT payloads.
- Integration tests for SQLite transactions, outbox recovery, worker cancellation and broker reconnect.
- Image/sequence regression tests with labeled fixtures and frozen model manifests.
- Browser tests for setup recovery, calibration, accessibility and asynchronous job progress.
- Real-hardware qualification for capture, USB, OTA, power/reset behavior and prolonged operation.
- Build/install smoke tests on amd64 and aarch64.

Do not create tests that merely assert implementation details or snapshot every screen. Test observable requirements and failure modes. Formatting-only documentation changes need link/structure verification, not fabricated runtime tests.

## Per-slice definition of done

Acceptance checks pass, relevant requirements are mapped, interfaces match contracts, failure paths are handled, appropriate tests exist, docs reflect actual behavior and evidence is recorded. No unrelated refactor is included. No secrets or undocumented dependency/model licenses are added. A physical acceptance criterion cannot be marked done by a mock or successful compilation.

Review diffs for unintended dependency changes, race conditions, retry behavior, sensitive output, numeric precision and user-facing errors. Use a stronger reviewer for recognition assembly, counter semantics, authentication, migrations, firmware recovery and release changes.

## Continuous integration

Fast checks run on each change: formatting, lint, typing, schema drift and relevant unit/contract tests. Integration and UI tests run before merge. Native images and firmware profiles build on controlled release workflows. Hardware qualification is separately recorded with exact versions; CI success is not a claim of hardware support.

Release checks include dependency inventory, required notices, image/model checksums, migration/backup restoration, supported-architecture startup, offline runtime, retention limits, recovery instructions and known limitations.

## Enforced Python coverage

Run `python scripts/check.py` from the project root using the development dependencies and an installed frontend workspace. Run `npm --prefix frontend test` separately after building. The checks workflow runs both. [The coverage gate](../scripts/coverage_gate.py) reads a fresh branch-enabled coverage.py JSON report from pytest.

| Scope | Executable lines | Functions | Branches |
| --- | ---: | ---: | ---: |
| backend and firmware generator together | 90% | 88% | 78% |
| backend/recognition | 97% | 98% | 93% |

A function counts as exercised when coverage.py assigns it executable statements and records at least one covered line in its region. This is a Python-specific approximation. Empty scopes and unrounded values below a floor fail the check. Raise floors as stable evidence permits. Never lower them to accommodate a change. The [gate regression test](../tests/test_quality.py) checks an 89.99% result and an absent scope.

These figures exclude browser code, scripts, generated firmware binaries and physical devices. Report Playwright cases separately. A passing simulated install cannot qualify real USB hardware. A passing image fixture cannot establish accuracy on a household meter. Check job logs for actual execution, and verify that an intentional failure reaches the relevant gate.

## Review standard

- Write the contract and failure cases before implementing endpoint changes. Check naming, status codes, response shape and compatibility. Review generated OpenAPI diffs and generated client types.
- Keep acceptance decisions on the server. Inject storage and transport dependencies at application boundaries. Require a regression test for new behavior and a negative case for critical guards.
- Exercise persistence and restart against real SQLite. Keep simulated device and broker results explicitly labeled. Check upgrade and recovery with a packaged image before distribution.
- Record durable architecture choices as decisions and link evidence from the relevant guide. Track unresolved release risks in the [qualification checklist](implementation/release-qualification.md). Avoid importing project-specific cloud or identity requirements without a deployment need.
