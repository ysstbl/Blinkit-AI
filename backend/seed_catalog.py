import glob
import os
import random
import uuid

import kagglehub
import pandas as pd
import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import execute_values

load_dotenv()

from app.clients.qwen_embeddings_client import (
    create_document_embeddings,
    format_catalog_document,
)
from app.core.config import settings

SEED_BATCH_SIZE = 128


def seed_catalog():
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured.")

    print(
        "WARNING: This development seeder truncates grocery_catalog. "
        "Use only with a disposable database."
    )
    print("Downloading catalog dataset...")
    dataset_path = kagglehub.dataset_download(
        "surajjha101/bigbasket-entire-product-list-28k-datapoints"
    )
    csv_files = glob.glob(os.path.join(dataset_path, "*.csv"))
    if not csv_files:
        raise RuntimeError("The downloaded catalog dataset contains no CSV file.")

    dataframe = pd.read_csv(csv_files[0])
    dataframe = dataframe.dropna(subset=["product", "sale_price"]).reset_index(drop=True)
    dataframe["product"] = dataframe["product"].astype(str)
    dataframe["category"] = dataframe["category"].fillna("").astype(str)

    connection = psycopg2.connect(settings.database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute("TRUNCATE TABLE grocery_catalog;")

            for start in range(0, len(dataframe), SEED_BATCH_SIZE):
                page = dataframe.iloc[start : start + SEED_BATCH_SIZE]
                documents = [
                    format_catalog_document(row.category, row.product)
                    for row in page.itertuples()
                ]
                embeddings = create_document_embeddings(documents)
                records = []
                for row, embedding in zip(page.itertuples(), embeddings):
                    records.append(
                        (
                            str(uuid.uuid4()),
                            row.product,
                            float(row.sale_price),
                            random.choice([True, True, False]),
                            str(getattr(row, "quantity", "1 pc")),
                            str(embedding),
                            row.category,
                        )
                    )

                execute_values(
                    cursor,
                    """
                    INSERT INTO grocery_catalog
                        (sku_id, name, price, in_stock, pack_size,
                         embedding_qwen, category)
                    VALUES %s
                    """,
                    records,
                    template="(%s, %s, %s, %s, %s, %s::vector, %s)",
                    page_size=SEED_BATCH_SIZE,
                )
                print(
                    f"Generated Qwen embeddings for "
                    f"{min(start + len(page), len(dataframe))}/{len(dataframe)} products."
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    print(f"Catalog seeded with Qwen embeddings for {len(dataframe)} products.")


if __name__ == "__main__":
    seed_catalog()
