"""Create the SQLite FTS5 lexical index.

The virtual table is intentionally not a Django model: FTS5 is an index, not a
source of truth, and its ``rowid`` must remain exactly ``documents_documentchunk.id``.
A future non-SQLite deployment can replace this migration with a database-native
search table without touching chunk persistence.
"""

from django.db import migrations

CREATE_FTS = """
CREATE VIRTUAL TABLE retrieval_fts USING fts5(
    document_id UNINDEXED,
    words,
    stems,
    ngrams,
    tokenize = 'unicode61 remove_diacritics 2'
)
"""

DROP_FTS = "DROP TABLE IF EXISTS retrieval_fts"


class Migration(migrations.Migration):
    initial = True

    dependencies = [("documents", "0001_initial")]

    operations = [
        migrations.RunSQL(sql=CREATE_FTS, reverse_sql=DROP_FTS),
    ]
