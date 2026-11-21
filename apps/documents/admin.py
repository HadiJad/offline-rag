from django.contrib import admin

from apps.documents.models import Document, DocumentChunk


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = (
        "filename",
        "status",
        "language",
        "page_count",
        "chunk_count",
        "version",
        "created_at",
    )
    list_filter = ("status", "language", "mime_type")
    search_fields = ("filename", "content_hash")
    readonly_fields = ("content_hash", "normalized_filename", "created_at", "updated_at")
    ordering = ("-created_at",)


@admin.register(DocumentChunk)
class DocumentChunkAdmin(admin.ModelAdmin):
    list_display = ("document", "ordinal", "chunk_type", "language", "page_start", "token_count")
    list_filter = ("chunk_type", "language", "ocr")
    search_fields = ("document__filename", "text")
    raw_id_fields = ("document", "parent")
