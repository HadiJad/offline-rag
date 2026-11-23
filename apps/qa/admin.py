from django.contrib import admin

from apps.qa.models import Conversation, QATurn


class QATurnInline(admin.TabularInline):
    model = QATurn
    extra = 0
    fields = ("sequence", "question", "mode", "status", "grounded", "created_at")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "language", "turn_count", "updated_at")
    list_filter = ("language",)
    search_fields = ("title", "turns__question", "turns__answer")
    inlines = [QATurnInline]


@admin.register(QATurn)
class QATurnAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "conversation",
        "sequence",
        "mode",
        "status",
        "grounded",
        "verified",
        "latency_ms",
        "created_at",
    )
    list_filter = ("mode", "status", "grounded", "verified", "refusal_reason")
    search_fields = ("question", "standalone_question", "answer")
    readonly_fields = ("created_at",)
