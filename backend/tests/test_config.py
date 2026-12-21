from rpbx.config import Settings


def test_defaults_bind_loopback(monkeypatch):
    for key in ("RPBX_API_HOST", "RPBX_API_PORT"):
        monkeypatch.delenv(key, raising=False)
    s = Settings()
    assert s.api_host == "127.0.0.1"
    assert s.api_port == 8481


def test_env_override(monkeypatch):
    monkeypatch.setenv("RPBX_API_PORT", "9999")
    monkeypatch.setenv("RPBX_LOG_LEVEL", "debug")
    s = Settings()
    assert s.api_port == 9999
    assert s.log_level == "debug"
