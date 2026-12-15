import unittest
from unittest.mock import patch

from app.clients import qwen_embeddings_client as client
from app.clients.qwen_embeddings_client import EmbeddingProviderError


class FakeResponse:
    def __init__(self, status_code=200, body=None, json_error=None):
        self.status_code = status_code
        self.body = body
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise self.json_error
        return self.body


def response_for(count):
    return FakeResponse(
        body={
            "result": {
                "data": [[0.25] * client.EMBEDDING_DIMENSION for _ in range(count)],
                "shape": [count, client.EMBEDDING_DIMENSION],
            },
            "success": True,
        }
    )


class QwenEmbeddingClientTests(unittest.TestCase):
    def setUp(self):
        self.account_id = patch.object(
            client.settings, "cloudflare_account_id", "account-test"
        )
        self.api_token = patch.object(
            client.settings, "cloudflare_api_token", "token-test"
        )
        self.account_id.start()
        self.api_token.start()
        self.addCleanup(self.account_id.stop)
        self.addCleanup(self.api_token.stop)

    @patch.object(client.requests, "post")
    def test_sends_cloudflare_url_auth_and_query_instruction(self, post):
        post.return_value = response_for(1)

        vectors = client.create_query_embeddings(["Product: paneer"])

        self.assertEqual(len(vectors), 1)
        post.assert_called_once_with(
            "https://api.cloudflare.com/client/v4/accounts/account-test/ai/run/"
            "@cf/qwen/qwen3-embedding-0.6b",
            headers={"Authorization": "Bearer token-test"},
            json={
                "queries": ["Product: paneer"],
                "instruction": client.QUERY_INSTRUCTION,
            },
            timeout=30,
        )

    @patch.object(client.requests, "post")
    def test_chunks_requests_to_at_most_32_items(self, post):
        post.side_effect = lambda _url, **kwargs: response_for(
            len(kwargs["json"]["documents"])
        )

        vectors = client.create_document_embeddings(
            [f"Category: Dairy | Product: {index}" for index in range(65)]
        )

        self.assertEqual(len(vectors), 65)
        self.assertEqual(
            [len(call.kwargs["json"]["documents"]) for call in post.call_args_list],
            [32, 32, 1],
        )

    @patch.object(client.requests, "post")
    def test_retries_transient_http_failure(self, post):
        post.side_effect = [FakeResponse(status_code=503), response_for(1)]
        with patch.object(client.time, "sleep") as sleep:
            vectors = client.create_document_embeddings(["Category: Dairy | Product: Paneer"])

        self.assertEqual(len(vectors), 1)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(client.BACKOFF_SECONDS)

    @patch.object(client.requests, "post")
    def test_retries_timeout_but_not_permanent_http_failure(self, post):
        post.side_effect = [client.requests.Timeout(), response_for(1)]
        with patch.object(client.time, "sleep"):
            self.assertEqual(
                len(client.create_document_embeddings(["Category: Dairy | Product: Paneer"])),
                1,
            )
        self.assertEqual(post.call_count, 2)

        post.reset_mock()
        post.side_effect = None
        post.return_value = FakeResponse(status_code=401)
        with self.assertRaisesRegex(EmbeddingProviderError, "HTTP 401"):
            client.create_document_embeddings(["Category: Dairy | Product: Paneer"])
        post.assert_called_once()

    @patch.object(client.requests, "post")
    def test_rejects_malformed_or_invalid_response_vectors(self, post):
        invalid_bodies = [
            {"result": {}},
            {"result": {"data": []}},
            {"result": {"data": [[0.0] * 1023]}},
            {"result": {"data": [[0.0] * 1023 + [float("nan")]]}},
            {
                "result": {
                    "data": [[0.0] * client.EMBEDDING_DIMENSION],
                    "shape": [1, 384],
                }
            },
        ]
        for body in invalid_bodies:
            with self.subTest(body=body):
                post.return_value = FakeResponse(body=body)
                with self.assertRaises(EmbeddingProviderError):
                    client.create_document_embeddings(["Category: Dairy | Product: Paneer"])

        post.return_value = FakeResponse(json_error=ValueError("invalid"))
        with self.assertRaisesRegex(EmbeddingProviderError, "malformed JSON"):
            client.create_document_embeddings(["Category: Dairy | Product: Paneer"])

    @patch.object(client.requests, "post")
    def test_requires_cloudflare_configuration_without_sending_request(self, post):
        with patch.object(client.settings, "cloudflare_api_token", None):
            with self.assertRaisesRegex(EmbeddingProviderError, "not configured"):
                client.create_document_embeddings(["Category: Dairy | Product: Paneer"])
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
