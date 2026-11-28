# Contributing

Read the [README](README.md) and [developer guide](docs/EXTENDING.md) first.
Use Python 3.12 or 3.13 and an activated virtual environment (see
[installation](docs/INSTALLATION.md)).

```sh
python -m pip install -r requirements-dev.txt -c constraints.txt
python -m pip check
python -m pytest -q
ruff check .
ruff format --check .
```

1. Discuss substantial changes in an issue.
2. Work on a branch; keep changes small, typed where appropriate and readable.
3. Add regression tests with synthetic data and mocked APIs.
4. Update relevant documentation and explain verification and limitations in the PR.

Install Ruff 0.16.0 in a separate tooling virtual environment. Run both Ruff checks before opening a PR. When changing a dependency, refresh the constraints as described in the [dependency guide](docs/DEPENDENCIES.md).

Prefer simple adapters and explicit contracts; preserve local privacy and
deterministic validation. By contributing, you agree to license your contribution
under [MIT](LICENSE); only submit material you have the right to contribute and
disclose third-party provenance and licenses.

Bug reports should include the commit, OS, Python version, reproduction and
expected/actual results. Never attach real customer data, spreadsheets, databases,
credentials or unredacted logs. Report vulnerabilities via [SECURITY.md](SECURITY.md).
