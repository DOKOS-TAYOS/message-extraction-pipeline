# Verification

The initial source snapshot was verified on Windows with a clean Python
3.12 virtual environment. A fresh install from the current development
requirements, the dependency checks and all 63 tests passed.

Reproduce the checks in an activated virtual environment. Windows may
need the IANA time-zone data described in the [installation guide](INSTALLATION.md).

~~~sh
python -m pip install -r requirements-dev.txt
python -m pip check
python -m scripts.dependency_licenses
python -m pytest -q
~~~

The tests cover grouping and deduplication, order changes and cancellations,
product and quantity validation, evidence matching, pseudonymization and
restoration, provider fallback, signed webhooks, authentication, retries,
Excel and JSON export, and SQLite backup and retention. They use synthetic
data and mocked API responses.

Production validation still requires live provider and WhatsApp test-number
integration, a representative workbook and catalog, restore testing and
a supervised pilot. See [security findings](SECURITY.md),
[dependency licensing](DEPENDENCIES.md) and the [publication checklist](PUBLICATION.md).
