"""A mistyped numeric config value must not make the gateway unbootable."""

from __future__ import annotations

from deerflow.config.public_api_config import PublicApiConfig
from deerflow.config.sandbox_config import SandboxConfig


def test_sandbox_config_falls_back_on_an_invalid_limit():
    config = SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider", max_sandboxes_per_user=-1)

    assert config.max_sandboxes_per_user is None


def test_sandbox_config_falls_back_on_a_non_numeric_size():
    config = SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider", disk_usage_warn_bytes="abc")

    assert config.disk_usage_warn_bytes == 0


def test_sandbox_config_keeps_a_valid_value():
    config = SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider", max_sandboxes_per_user=5)

    assert config.max_sandboxes_per_user == 5


def test_public_api_config_falls_back_on_an_invalid_budget():
    config = PublicApiConfig(image_bytes="oops")

    assert config.image_bytes == PublicApiConfig.model_fields["image_bytes"].get_default()


def test_public_api_config_keeps_a_valid_budget():
    config = PublicApiConfig(image_bytes=1234)

    assert config.image_bytes == 1234
