from app.clients.postgres_client import fetch_all, fetch_one


def search_by_qwen_embedding(vector: list[float], limit: int = 100):
    return fetch_all(
        """
        SELECT sku_id, name, price, in_stock, pack_size, category
        FROM grocery_catalog
        WHERE embedding_qwen IS NOT NULL
        ORDER BY embedding_qwen <=> %s::vector
        LIMIT %s;
        """,
        (str(vector), limit),
    )


def search_by_text(query: str, limit: int = 100):
    terms = query.split()
    if not terms:
        return []

    conditions = " OR ".join(
        ["(name ILIKE %s OR category ILIKE %s)" for _ in terms]
    )
    parameters = []
    for term in terms:
        wildcard = f"%{term}%"
        parameters.extend([wildcard, wildcard])
    parameters.append(limit)
    return fetch_all(
        f"""
        SELECT sku_id, name, price, in_stock, pack_size, category
        FROM grocery_catalog
        WHERE {conditions}
        LIMIT %s;
        """,
        parameters,
    )


def find_price_extreme(order: str, filter_terms: list[str]):
    conditions = ["in_stock = TRUE", "price IS NOT NULL"]
    parameters = []
    for term in filter_terms:
        conditions.append("(name ILIKE %s OR category ILIKE %s)")
        wildcard = f"%{term}%"
        parameters.extend([wildcard, wildcard])

    statement = f"""
        SELECT name, price, pack_size
        FROM grocery_catalog
        WHERE {' AND '.join(conditions)}
        ORDER BY price {order}
        LIMIT 1;
    """
    return fetch_one(statement, parameters)
