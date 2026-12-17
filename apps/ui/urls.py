"""UI pages and JSON/SSE endpoints."""

from django.urls import path

from apps.ui import auth, views

app_name = "ui"

urlpatterns = [
    path("login/", auth.login_view, name="login"),
    path("logout/", auth.logout_view, name="logout"),
    path("", views.home, name="home"),
    path("documents/", views.documents, name="documents"),
    path("chat/", views.chat, name="chat"),
    path("chat/<int:conversation_id>/", views.chat, name="chat_conversation"),
    path("settings/", views.settings_page, name="settings"),
    path("settings/save/", views.settings_update, name="settings_save"),
    path("settings/reset/", views.settings_reset, name="settings_reset"),
    path(
        "api/online-llm/test/",
        views.api_online_llm_test,
        name="api_online_llm_test",
    ),
    path(
        "api/online-llm/models/",
        views.api_online_llm_models,
        name="api_online_llm_models",
    ),
    path(
        "api/online-llm/status/",
        views.api_online_llm_status,
        name="api_online_llm_status",
    ),
    path("stopped/", views.stopped, name="stopped"),
    path("language/", views.set_language, name="set_language"),
    path("exit/", views.exit_app, name="exit"),
    path("health/", views.health, name="health"),
    # Documents API
    path("api/documents/", views.api_documents, name="api_documents"),
    path(
        "api/documents/upload/",
        views.api_document_upload,
        name="api_document_upload",
    ),
    path(
        "api/documents/<int:document_id>/",
        views.api_document_detail,
        name="api_document_detail",
    ),
    path(
        "api/documents/<int:document_id>/report/",
        views.api_document_report,
        name="api_document_report",
    ),
    path(
        "api/documents/<int:document_id>/delete/",
        views.api_document_delete,
        name="api_document_delete",
    ),
    path(
        "api/documents/<int:document_id>/reindex/",
        views.api_document_reindex,
        name="api_document_reindex",
    ),
    path(
        "api/documents/<int:document_id>/retry/",
        views.api_document_retry,
        name="api_document_retry",
    ),
    path(
        "api/documents/<int:document_id>/chunks/<int:chunk_id>/",
        views.api_document_chunk,
        name="api_document_chunk",
    ),
    path("api/jobs/<int:job_id>/", views.api_job, name="api_job"),
    # Chat API
    path("api/chat/ask/", views.api_chat_ask, name="api_chat_ask"),
    path("api/chat/stream/", views.api_chat_stream, name="api_chat_stream"),
    path("api/chat/stop/", views.api_chat_stop, name="api_chat_stop"),
    path("api/chat/model/", views.api_chat_model, name="api_chat_model"),
    path(
        "api/conversations/",
        views.api_conversations,
        name="api_conversations",
    ),
    path(
        "api/conversations/<int:conversation_id>/delete/",
        views.api_conversation_delete,
        name="api_conversation_delete",
    ),
]
