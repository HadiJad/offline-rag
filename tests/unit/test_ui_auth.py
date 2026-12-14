"""Local login, inactivity timeout and country-based default language."""

from __future__ import annotations

import time

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import reverse

from apps.ui.i18n import missing_translation_keys
from apps.ui.middleware import LAST_ACTIVITY_KEY


def make_user(username="admin", password="admin+123456"):
    return get_user_model().objects.create_user(
        username=username,
        password=password,
        is_staff=True,
        is_superuser=True,
    )


def test_translation_dictionaries_are_in_sync():
    assert missing_translation_keys() == []


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=True)
def test_login_is_required_and_login_page_is_public():
    client = Client()
    response = client.get(reverse("ui:documents"))
    assert response.status_code == 302
    assert response.url.startswith(reverse("ui:login") + "?next=")

    page = client.get(reverse("ui:login"))
    assert page.status_code == 200
    body = page.content.decode()
    assert 'name="username"' in body
    assert 'name="password"' in body
    assert "clock" in body


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=True)
def test_login_logout_round_trip():
    user = make_user()
    client = Client()
    failed = client.post(reverse("ui:login"), {"username": user.username, "password": "wrong"})
    assert failed.status_code == 200
    assert "incorrect" in failed.content.decode().lower()

    ok = client.post(
        reverse("ui:login"),
        {"username": user.username, "password": "admin+123456", "next": reverse("ui:documents")},
    )
    assert ok.status_code == 302
    assert ok.url == reverse("ui:documents")
    assert client.get(reverse("ui:documents")).status_code == 200

    out = client.post(reverse("ui:logout"))
    assert out.status_code == 302
    assert client.get(reverse("ui:documents")).status_code == 302


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=True, IDLE_SESSION_TIMEOUT_SECONDS=900)
def test_idle_session_redirects_to_login_with_expired_flag():
    user = make_user()
    client = Client()
    client.force_login(user)
    session = client.session
    session[LAST_ACTIVITY_KEY] = time.time() - 1000
    session.save()
    response = client.get(reverse("ui:home"))
    assert response.status_code == 302
    assert "expired=1" in response.url
    assert client.get(reverse("ui:home")).status_code == 302


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=True)
def test_api_requires_json_401_instead_of_html_redirect():
    response = Client().get(reverse("ui:api_documents"), HTTP_ACCEPT="application/json")
    assert response.status_code == 401
    assert response.json()["error"] == "authentication_required"


@pytest.mark.django_db
@override_settings(
    LOGIN_REQUIRED=False,
    IP_LANGUAGE_DETECTION=True,
    LANGUAGE_DEFAULT_FOR_LOCAL_IP="fa",
    LANGUAGE_DEFAULT_FOR_UNKNOWN_IP="en",
)
def test_country_language_prefers_iran_and_respects_explicit_choice():
    local = Client().get(reverse("ui:home"), REMOTE_ADDR="127.0.0.1")
    assert '<html lang="fa" dir="rtl">' in local.content.decode()

    outside = Client().get(
        reverse("ui:home"),
        REMOTE_ADDR="203.0.113.9",
        HTTP_CF_IPCOUNTRY="US",
    )
    assert '<html lang="en" dir="ltr">' in outside.content.decode()

    iran_header = Client().get(
        reverse("ui:home"),
        REMOTE_ADDR="203.0.113.9",
        HTTP_CF_IPCOUNTRY="IR",
    )
    assert '<html lang="fa" dir="rtl">' in iran_header.content.decode()

    explicit = Client()
    explicit.cookies["django_language"] = "en"
    chosen = explicit.get(
        reverse("ui:home"),
        REMOTE_ADDR="127.0.0.1",
        HTTP_CF_IPCOUNTRY="IR",
    )
    assert '<html lang="en" dir="ltr">' in chosen.content.decode()


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=False)
def test_base_shell_contains_clock_pickers_and_flag_language_menu():
    body = Client().get(reverse("ui:home")).content.decode()
    assert "data-clock" in body
    assert "data-clock-date" in body
    assert "data-clock-time" in body
    assert "data-lang-toggle" in body
    assert "img/flags/ir.svg" in body
    assert "img/flags/gb.svg" in body
    assert "datetime.js" in body
    assert "pickers.js" in body
    assert "clock.js" in body


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=False)
def test_documents_page_has_table_filters_and_date_picker():
    body = Client().get(reverse("ui:documents")).content.decode()
    assert 'data-filter="q"' in body
    assert 'data-filter="status"' in body
    assert 'data-filter="language"' in body
    assert 'data-filter="created"' in body
    assert "data-picker" in body
    assert "data-clear-filters" in body
    assert "documents-table-wrap" in body


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=False)
def test_login_page_is_translated_in_persian():
    client = Client()
    client.cookies["django_language"] = "fa"
    page = client.get(reverse("ui:login"))
    body = page.content.decode()
    assert "ورود به سامانه" in body
    assert '<html lang="fa" dir="rtl">' in body


@pytest.mark.django_db
@override_settings(LOGIN_REQUIRED=False)
def test_logout_icon_only_for_authenticated_users():
    anonymous = Client().get(reverse("ui:home")).content.decode()
    assert reverse("ui:logout") not in anonymous

    user = make_user()
    client = Client()
    client.force_login(user)
    authenticated = client.get(reverse("ui:home")).content.decode()
    assert reverse("ui:logout") in authenticated
    assert "admin" in authenticated
