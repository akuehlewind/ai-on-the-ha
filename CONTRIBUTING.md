# Contributing

Use Python 3.13 and Node.js 24. From a clean checkout, create and activate a Python virtual environment, then run:

```sh
python -m pip install -r requirements-dev.txt
npm ci --prefix frontend
python scripts/check.py
```

Open pull requests with the user-visible change and the checks you ran. Use existing shared controls for UI changes. Include screenshots for intentional changes to visual references. CI runs the browser tests and compares approved screenshots on Linux. Pull requests require 90% coverage of changed executable Python lines in the backend and firmware generator. Node tests measure routing and localized reading conversion. Firefox also exercises saving, retrying and navigating between views. For API changes regenerate the schema with `python scripts/export_openapi.py` and the client types with `npm --prefix frontend run types`.

Use synthetic measurements and redistributable fixtures in issues, tests and screenshots. See the [security policy](SECURITY.md) for private reports.

## Translating the interface

English UI messages serve as the translation keys. New languages use a UTF-8 JSON object in `frontend/src/locales/<language-tag>.json`. Use a canonical language tag such as `fr`. The app discovers these files and lists each language by its native name.

Translate every message in the combined German catalogs (`deSetup.ts`, `deApi.ts`, `deFirmware.ts` and `deApp.ts` under `frontend/src`). Preserve placeholders such as `{value}`, measurement units and the meaning of destructive-action warnings. When adding an English message, update every catalog in the same change.

Run `python scripts/check_catalog_usage.py` to find keys without a source in the app or server, including messages assembled by the API. The browser test suite checks catalog completeness and placeholders. Several alpha translations started as machine-assisted drafts. Native-speaker reviews are especially welcome for meter terminology, camera setup and firmware warnings. To report a wording issue, include the language, screen, current wording and suggested translation. Use English for screenshots illustrating the project README.
