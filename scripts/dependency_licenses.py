"""Print installed package versions and declared licenses in a clean venv.

Metadata is not a legal or vulnerability assessment.
"""

from importlib.metadata import distributions


def main() -> None:
    """Report installed distributions, including development and install tools."""
    rows: list[tuple[str, str, str]] = []
    for dist in distributions():
        meta = dist.metadata
        name = meta.get("Name", "UNKNOWN")
        declared = meta.get("License-Expression") or meta.get("License")
        if not declared or len(declared) > 120 or "\n" in declared:
            declared = (
                "; ".join(
                    item
                    for item in meta.get_all("Classifier", [])
                    if item.startswith("License ::")
                )
                or "REVIEW LICENSE FILE"
            )
        rows.append((name, dist.version, declared))
    for name, version, license_name in sorted(rows, key=lambda row: row[0].lower()):
        print(f"{name}\t{version}\t{license_name}")


if __name__ == "__main__":
    main()
