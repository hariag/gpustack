from types import SimpleNamespace

import pytest

from tokenflash.utils.grafana import resolve_grafana_base_url


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_local_dashboard_uses_the_authenticated_admin_origin(host):
    url = f"http://{host}:3000"
    cfg = SimpleNamespace(grafana_url=url, get_grafana_url=lambda: url)
    request = SimpleNamespace(base_url="https://console.example.org/")
    assert (
        resolve_grafana_base_url(cfg, request) == "https://console.example.org/grafana"
    )


def test_external_dashboard_keeps_its_path():
    cfg = SimpleNamespace(grafana_url="https://example.org/graphs/")
    assert resolve_grafana_base_url(cfg, None) == "https://example.org/graphs"
