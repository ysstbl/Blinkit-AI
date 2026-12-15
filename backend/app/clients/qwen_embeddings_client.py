import math
import time

import requests

from app.core.config import settings

MODEL_ID = "@cf/qwen/qwen3-embedding-0.6b"
MAX_ITEMS_PER_REQUEST = 32
EMBEDDING_DIMENSION = 1024
QUERY_INSTRUCTION = (
    "Given a grocery ingredient or product search, retrieve matching grocery catalog products."
)
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 0.5


class EmbeddingProviderError(RuntimeError):
    pass


def format_catalog_document(category: str | None, name: str) -> str:
    return f"Category: {category or ''} | Product: {name}"


def create_query_embeddings(queries: list[str]) -> list[list[float]]:
    return _create_embeddings(queries, "queries", include_instruction=True)


def create_document_embeddings(documents: list[str]) -> list[list[float]]:
    return _create_embeddings(documents, "documents")


def _create_embeddings(
    texts: list[str],
    input_field: str,
    include_instruction: bool = False,
) -> list[list[float]]:
    if not isinstance(texts, list) or any(
        not isinstance(text, str) or not text for text in texts
    ):
        raise ValueError("Embedding inputs must be a list of non-empty strings.")
    if not texts:
        return []

    embeddings = []
    for start in range(0, len(texts), MAX_ITEMS_PER_REQUEST):
        batch = texts[start : start + MAX_ITEMS_PER_REQUEST]
        payload = {input_field: batch}
        if include_instruction:
            payload["instruction"] = QUERY_INSTRUCTION
        embeddings.extend(_request_embeddings(payload, len(batch)))
    return embeddings


def _request_embeddings(payload: dict, expected_count: int) -> list[list[float]]:
    account_id = settings.cloudflare_account_id
    api_token = settings.cloudflare_api_token
    if not account_id or not api_token:
        raise EmbeddingProviderError(
            "Cloudflare Qwen embeddings are not configured; set "
            "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN."
        )

    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{account_id}/ai/run/{MODEL_ID}"
    )
    headers = {"Authorization": f"Bearer {api_token}"}

    for attempt in range(MAX_ATTEMPTS):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=30)
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt + 1 < MAX_ATTEMPTS:
                time.sleep(BACKOFF_SECONDS * (2**attempt))
                continue
            raise EmbeddingProviderError(
                "Cloudflare Qwen embeddings request timed out or failed to connect."
            ) from exc
        except requests.RequestException as exc:
            raise EmbeddingProviderError(
                "Cloudflare Qwen embeddings request failed."
            ) from exc

        status_code = response.status_code
        transient_status = status_code in (408, 425, 429) or status_code >= 500
        if transient_status and attempt + 1 < MAX_ATTEMPTS:
            time.sleep(BACKOFF_SECONDS * (2**attempt))
            continue
        if not 200 <= status_code < 300:
            raise EmbeddingProviderError(
                f"Cloudflare Qwen embeddings returned HTTP {status_code}."
            )

        try:
            response_body = response.json()
        except ValueError as exc:
            raise EmbeddingProviderError(
                "Cloudflare Qwen embeddings returned malformed JSON."
            ) from exc
        return _validate_response(response_body, expected_count)

    raise EmbeddingProviderError("Cloudflare Qwen embeddings request failed.")


def _validate_response(response_body, expected_count: int) -> list[list[float]]:
    if not isinstance(response_body, dict):
        raise EmbeddingProviderError(
            "Cloudflare Qwen embeddings response must be a JSON object."
        )
    if response_body.get("success") is False:
        raise EmbeddingProviderError("Cloudflare Qwen embeddings request was rejected.")

    result = response_body.get("result", response_body)
    if not isinstance(result, dict):
        raise EmbeddingProviderError(
            "Cloudflare Qwen embeddings response is missing its result object."
        )
    vectors = result.get("data")
    if not isinstance(vectors, list) or len(vectors) != expected_count:
        raise EmbeddingProviderError(
            "Cloudflare Qwen embeddings returned an unexpected number of vectors."
        )

    shape = result.get("shape")
    if shape is not None and shape != [expected_count, EMBEDDING_DIMENSION]:
        raise EmbeddingProviderError(
            "Cloudflare Qwen embeddings returned an unexpected vector shape."
        )

    validated = []
    for vector in vectors:
        if not isinstance(vector, list) or len(vector) != EMBEDDING_DIMENSION:
            raise EmbeddingProviderError(
                "Cloudflare Qwen embeddings must contain exactly 1024 values per vector."
            )
        converted = []
        for value in vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise EmbeddingProviderError(
                    "Cloudflare Qwen embeddings contain a non-finite or non-numeric value."
                )
            try:
                converted_value = float(value)
            except OverflowError as exc:
                raise EmbeddingProviderError(
                    "Cloudflare Qwen embeddings contain a non-finite or non-numeric value."
                ) from exc
            if not math.isfinite(converted_value):
                raise EmbeddingProviderError(
                    "Cloudflare Qwen embeddings contain a non-finite or non-numeric value."
                )
            converted.append(converted_value)
        validated.append(converted)
    return validated
