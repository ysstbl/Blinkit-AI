import random

import psycopg2
from dotenv import load_dotenv

load_dotenv()

from app.clients.qwen_embeddings_client import (
    create_document_embeddings,
    format_catalog_document,
)
from app.core.config import settings

CATEGORIES = {
    "Dairy": [
        ("Amul Fresh Paneer 200g", 95, "200g"),
        ("Milky Mist Paneer 200g", 110, "200g"),
        ("Amul Taaza Toned Milk 1L", 56, "1L"),
        ("Dairy Best Cooking Cream 200ml", 85, "200ml"),
        ("Amul Fresh Cream 250ml", 70, "250ml"),
    ],
    "Produce": [
        ("Hybrid Tomato 500g", 24, "500g"),
        ("Red Onion 1kg", 38, "1kg"),
        ("Fresh Coriander Leaves 100g", 15, "100g"),
    ],
    "Spices & Staples": [
        ("Catch Kasuri Methi 50g", 42, "50g"),
        ("Everest Kasoori Methi 25g", 28, "25g"),
        ("MDH Garam Masala 100g", 92, "100g"),
    ],
}


def initialize_catalog():
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured.")

    products = [
        (category, name, price, pack_size)
        for category, items in CATEGORIES.items()
        for name, price, pack_size in items
    ]
    documents = [
        format_catalog_document(category, name)
        for category, name, _price, _pack_size in products
    ]
    embeddings = create_document_embeddings(documents)

    connection = psycopg2.connect(settings.database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE EXTENSION IF NOT EXISTS vector;

                CREATE TABLE IF NOT EXISTS grocery_catalog (
                    sku_id VARCHAR(50) PRIMARY KEY,
                    name VARCHAR(255) NOT NULL,
                    category VARCHAR(100),
                    pack_size VARCHAR(50),
                    price NUMERIC(10, 2),
                    in_stock BOOLEAN,
                    stock_qty INTEGER,
                    dark_store_id VARCHAR(50),
                    embedding VECTOR(384),
                    embedding_qwen VECTOR(1024)
                );

                ALTER TABLE grocery_catalog
                    ADD COLUMN IF NOT EXISTS embedding_qwen VECTOR(1024);
                """
            )
            for index, (category, name, price, pack_size) in enumerate(products):
                sku_id = f"SKU_{1001 + index}"
                in_stock = "Dairy Best" not in name and "Catch" not in name
                stock_qty = random.randint(10, 50) if in_stock else 0
                cursor.execute(
                    """
                    INSERT INTO grocery_catalog
                        (sku_id, name, category, pack_size, price, in_stock,
                         stock_qty, dark_store_id, embedding_qwen)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
                    ON CONFLICT (sku_id) DO NOTHING;
                    """,
                    (
                        sku_id,
                        name,
                        category,
                        pack_size,
                        price,
                        in_stock,
                        stock_qty,
                        "DS_BLR_01",
                        str(embeddings[index]),
                    ),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    print(f"Catalog initialized with Qwen embeddings for {len(products)} products.")


if __name__ == "__main__":
    initialize_catalog()
