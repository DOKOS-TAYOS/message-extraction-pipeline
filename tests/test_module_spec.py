"""Static module selection preserves legacy order installations."""

from pathlib import Path

import pytest

from app.main import create_app
from app.module_spec import ORDERS, select_module
from app.pipeline_config import load_pipeline_config
from app.settings import Settings


def test_default_orders_contract() -> None:
    assert Settings().module == "orders"
    assert select_module(Settings().module) is ORDERS
    assert ORDERS.database_filename == "orders.sqlite3"
    assert ORDERS.output_formats == ("xlsx", "json")


@pytest.mark.parametrize("module", ["", "time_tracking", "reports", "app.orders"])
def test_unknown_module_fails_before_business_files(
    tmp_path: Path, module: str
) -> None:
    data = tmp_path / "not-created"
    with pytest.raises(ValueError, match="Unsupported module"):
        create_app(Settings(data=data, module=module), start_worker=False)
    assert not data.exists()


def test_explicit_toml_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "pipeline.toml"
    env = tmp_path / "empty.env"
    env.write_text("", encoding="utf-8")
    env.chmod(0o600)
    monkeypatch.setenv("MEP_ENV_FILE", str(env))
    monkeypatch.setenv("MEP_PIPELINE_FILE", str(config))
    monkeypatch.setenv("MEP_MODULE", "unsupported")
    config.write_text('[task]\nmodule = "orders"\n', encoding="utf-8")
    assert load_pipeline_config(config) == {"MEP_MODULE": "orders"}
    assert Settings.from_env().module == "orders"
    config.write_text("[task]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported module"):
        Settings.from_env()
