import unittest
from unittest.mock import patch

from app.clients.qwen_embeddings_client import EmbeddingProviderError
from app.services import catalog_service


class CatalogQwenSearchTests(unittest.TestCase):
    @patch.object(catalog_service, "search_by_text")
    @patch.object(catalog_service, "search_by_qwen_embedding")
    @patch.object(catalog_service, "create_query_embeddings")
    def test_embeds_catalog_query_with_qwen_and_searches_qwen_vectors(
        self, create_embeddings, search_qwen, search_text
    ):
        create_embeddings.return_value = [[0.1] * 1024]
        search_qwen.return_value = [
            ("sku-1", "Paneer", 95, True, "200g", "Dairy")
        ]

        results = catalog_service.search_catalog("paneer")

        create_embeddings.assert_called_once_with(["Product: paneer"])
        search_qwen.assert_called_once_with([0.1] * 1024)
        search_text.assert_not_called()
        self.assertEqual(results[0].sku_id, "sku-1")

    @patch.object(catalog_service, "search_by_text")
    @patch.object(catalog_service, "search_by_qwen_embedding")
    @patch.object(catalog_service, "create_query_embeddings")
    def test_falls_back_to_text_search_on_qwen_provider_error(
        self, create_embeddings, search_qwen, search_text
    ):
        create_embeddings.side_effect = EmbeddingProviderError("provider unavailable")
        search_text.return_value = [
            ("sku-1", "Paneer", 95, True, "200g", "Dairy")
        ]

        with self.assertLogs(catalog_service.logger, level="ERROR"):
            results = catalog_service.search_catalog("paneer")

        search_qwen.assert_not_called()
        search_text.assert_called_once_with("paneer")
        self.assertEqual(results[0].sku_id, "sku-1")


if __name__ == "__main__":
    unittest.main()
