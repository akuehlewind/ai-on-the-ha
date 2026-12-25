# Contributing

Use Python 3.13 and Node.js 24. From a clean checkout, create and activate a Python virtual environment, then run:

```sh
python -m pip install -r requirements-dev.txt
npm ci --prefix frontend
python scripts/check.py
```

Open pull requests with the user-visible change and the checks you ran. Use existing shared controls for UI changes. Include screenshots for intentional changes to visual references. CI runs the browser tests and compares approved screenshots on Linux. For API changes regenerate the schema with `python scripts/export_openapi.py` and the client types with `npm --prefix frontend run types`.

Use synthetic measurements and redistributable fixtures in issues, tests and screenshots. See the [security policy](SECURITY.md) for private reports.
