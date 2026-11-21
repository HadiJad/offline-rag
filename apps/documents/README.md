# `apps/documents` — upload, identity and lifecycle

See [`docs/en/documents.md`](../../docs/en/documents.md) and
[`docs/fa/documents.md`](../../docs/fa/documents.md).

```python
from apps.documents.services import register_upload, delete_document

result = register_upload(request.FILES["file"])
if result.identical:
    ...          # same name + same bytes: nothing changed
elif result.duplicate_content:
    ...          # same bytes under a different name: offer rename
elif result.replaced:
    ...          # same name + new bytes: old version replaced atomically
```

The service streams to disk, sniffs content from bytes, sanitizes Unicode
filenames, enforces size/type limits, deduplicates by normalized filename +
SHA-256, and removes files/chunks on delete.
