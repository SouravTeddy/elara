import os
from unittest.mock import patch, MagicMock
from db.supabase_client import get_supabase_client


def test_get_supabase_client_returns_none_without_env_vars(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)

    assert get_supabase_client() is None


@patch("db.supabase_client.create_client")
def test_get_supabase_client_returns_client_with_env_vars(mock_create, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake-service-key")
    mock_create.return_value = MagicMock()

    client = get_supabase_client()

    assert client is not None
    mock_create.assert_called_once_with("https://fake.supabase.co", "fake-service-key")
