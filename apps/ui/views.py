"""Web UI: templates, vendored static assets and local-only views."""

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.llm.registry import public_llm_status


@require_GET
def home(request):
    """Landing page placeholder for Milestone 1; chat arrives in Milestone 10."""

    return render(request, "ui/home.html")


@require_GET
def health(request):
    """Liveness + local model readiness; never loads the model."""

    return JsonResponse(
        {
            "status": "ok",
            "offline": True,
            "service": "offline-rag",
            "version": "0.1.0",
            "llm": public_llm_status(),
        }
    )
