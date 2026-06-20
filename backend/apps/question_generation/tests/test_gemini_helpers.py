from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.question_generation.services import gemini


class DeleteDocumentFromFileSearchStoreTests(SimpleTestCase):
    @patch("apps.question_generation.services.gemini._get_client")
    def test_delete_uses_full_resource_name_when_present(self, get_client_mock: Any) -> None:
        client = SimpleNamespace(
            file_search_stores=SimpleNamespace(documents=SimpleNamespace(delete=lambda **_: None))
        )
        get_client_mock.return_value = client

        with patch.object(client.file_search_stores.documents, "delete") as delete_mock:
            gemini.delete_document_from_file_search_store(
                document_name="fileSearchStores/store-1/documents/doc-1"
            )

        delete_mock.assert_called_once_with(
            name="fileSearchStores/store-1/documents/doc-1",
            config={"force": True},
        )

    @patch("apps.question_generation.services.gemini._get_client")
    def test_delete_reconstructs_full_resource_name_for_legacy_short_name(
        self,
        get_client_mock: Any,
    ) -> None:
        client = SimpleNamespace(
            file_search_stores=SimpleNamespace(documents=SimpleNamespace(delete=lambda **_: None))
        )
        get_client_mock.return_value = client

        with patch.object(client.file_search_stores.documents, "delete") as delete_mock:
            gemini.delete_document_from_file_search_store(
                document_name="doc-1",
                store_name="fileSearchStores/store-1",
            )

        delete_mock.assert_called_once_with(
            name="fileSearchStores/store-1/documents/doc-1",
            config={"force": True},
        )
