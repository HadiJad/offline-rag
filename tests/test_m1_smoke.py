"""Milestone 1 smoke tests: project boots, routes respond, offline defaults hold."""

import os

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse


@pytest.mark.django_db
def test_home_page_renders_bilingual_landing():
    response = Client().get(reverse("ui:home"))
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "Offline Document QA" in body
    assert "فارسی" in body


@pytest.mark.django_db
def test_health_endpoint_reports_offline():
    response = Client().get(reverse("ui:health"))
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["offline"] is True


def test_offline_environment_is_forced():
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["TRANSFORMERS_OFFLINE"] == "1"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert settings.OFFLINE_MODE is True


def test_static_assets_are_local():
    css = (settings.BASE_DIR / "static" / "css" / "app.css").read_text(encoding="utf-8")
    assert "http://" not in css
    assert "https://" not in css


def test_database_connection_works(db):
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        assert cursor.fetchone()[0] == 1
