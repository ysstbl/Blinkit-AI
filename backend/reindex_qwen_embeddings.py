import argparse
import sys

import psycopg2

from app.clients.qwen_embeddings_client import (
    EmbeddingProviderError,
    create_document_embeddings,
    format_catalog_document,
)
from app.core.config import settings

DEFAULT_BATCH_SIZE = 128
EMBEDDING_DIMENSION = 1024


def reindex_catalog(connection, batch_size: int = DEFAULT_BATCH_SIZE) -> dict[str, int]:
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than zero.")

    cursor = connection.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FROM grocery_catalog;")
        total_rows = cursor.fetchone()[0]
        processed = 0
        print(f"Starting Qwen reindex: {total_rows} catalog rows.")

        while True:
            cursor.execute(
                """
                SELECT sku_id, name, category
                FROM grocery_catalog
                WHERE embedding_qwen IS NULL
                ORDER BY sku_id
                LIMIT %s;
                """,
                (batch_size,),
            )
            rows = cursor.fetchall()
            if not rows:
                break

            documents = [
                format_catalog_document(category, name)
                for _sku_id, name, category in rows
            ]
            embeddings = create_document_embeddings(documents)
            if len(embeddings) != len(rows):
                raise EmbeddingProviderError(
                    "Cloudflare Qwen returned a vector count that does not match "
                    "the selected catalog rows."
                )

            for (sku_id, _name, _category), embedding in zip(rows, embeddings):
                cursor.execute(
                    """
                    UPDATE grocery_catalog
                    SET embedding_qwen = %s::vector
                    WHERE sku_id = %s AND embedding_qwen IS NULL;
                    """,
                    (str(embedding), sku_id),
                )

            connection.commit()
            processed += len(rows)
            print(f"Reindexed {processed}/{total_rows} rows.")

        cursor.execute(
            """
            SELECT
                COUNT(*) AS total_rows,
                COUNT(*) FILTER (WHERE embedding_qwen IS NULL) AS missing_vectors,
                COUNT(*) FILTER (
                    WHERE embedding_qwen IS NOT NULL
                      AND vector_dims(embedding_qwen) <> %s
                ) AS invalid_dimensions
            FROM grocery_catalog;
            """,
            (EMBEDDING_DIMENSION,),
        )
        total_rows, missing_vectors, invalid_dimensions = cursor.fetchone()
        summary = {
            "total_rows": total_rows,
            "processed_this_run": processed,
            "missing_vectors": missing_vectors,
            "invalid_dimensions": invalid_dimensions,
        }
        print(
            "Qwen reindex summary: "
            f"total={total_rows}, processed_this_run={processed}, "
            f"missing={missing_vectors}, invalid_dimensions={invalid_dimensions}."
        )
        if missing_vectors or invalid_dimensions:
            raise RuntimeError(
                "Qwen reindex validation failed: catalog vectors are missing "
                "or have invalid dimensions."
            )
        return summary
    finally:
        cursor.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Incrementally generate missing Cloudflare Qwen catalog embeddings."
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help="Rows updated per database commit (default: 128; API requests remain capped at 32).",
    )
    args = parser.parse_args()

    if not settings.database_url:
        print("Reindex failed: DATABASE_URL is not configured.", file=sys.stderr)
        return 1

    try:
        connection = psycopg2.connect(settings.database_url)
        try:
            reindex_catalog(connection, args.batch_size)
        finally:
            connection.close()
    except EmbeddingProviderError as exc:
        print(f"Reindex failed: {exc}", file=sys.stderr)
        return 1
    except psycopg2.Error as exc:
        print(
            f"Reindex failed: database operation raised {type(exc).__name__}.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
