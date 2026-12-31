"""The Promtail container memory limit is 128m by default and can be set per host."""

from pathlib import Path

import pytest
import yaml
from jinja2 import Environment

ROLE = Path(__file__).resolve().parents[1]
DEFAULTS = yaml.safe_load((ROLE / "defaults/main.yml").read_text(encoding="utf-8"))
COMPOSE_TEMPLATE = ROLE / "templates/docker-compose.yml.j2"


def _render_service(**overrides):
    env = Environment()
    # Stand-ins for Ansible's `lookup` and `hash`; the checksum label is not under test here.
    env.globals["lookup"] = lambda _plugin, _name: ""
    env.filters["hash"] = lambda _value, _algorithm: ""
    rendered = env.from_string(COMPOSE_TEMPLATE.read_text(encoding="utf-8")).render(
        **{**DEFAULTS, **overrides}
    )
    return yaml.safe_load(rendered)["services"]["promtail"]


def test_default_memory_limit_is_128m():
    assert DEFAULTS["promtail_mem_limit"] == "128m"
    assert _render_service()["mem_limit"] == "128m"


@pytest.mark.parametrize("limit", ["256m", "1g"])
def test_host_memory_limit_is_rendered(limit):
    assert _render_service(promtail_mem_limit=limit)["mem_limit"] == limit
