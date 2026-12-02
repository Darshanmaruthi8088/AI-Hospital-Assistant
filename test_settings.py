"""Focused settings API/storage checks using temporary JSON files."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
import settings_store
import rag_engine


class SettingsStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        config = Path(self.temp_dir.name)
        self.patches = [
            patch.object(settings_store, "CONFIG_DIR", config),
            patch.object(settings_store, "SETTINGS_FILE", config / "settings.json"),
            patch.object(settings_store, "AUDIT_FILE", config / "settings_audit.json"),
            patch.object(settings_store, "NOTIFICATION_STATE_FILE", config / "notification_state.json"),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp_dir.cleanup()

    def test_defaults_are_created_and_updates_survive_store_reload(self):
        defaults = settings_store.initialize_settings()
        self.assertEqual(defaults["appointments"]["slotDurationMinutes"], 30)
        self.assertTrue(settings_store.SETTINGS_FILE.is_file())
        updated = settings_store.save_settings({
            "general": {"hospitalName": "North Star Hospital"},
            "appointments": {"slotDurationMinutes": 45, "bookingLimitDays": 45},
            "ai": {"retrievalChunkCount": 5, "distanceThreshold": 0.4},
        })
        self.assertEqual(updated["general"]["hospitalName"], "North Star Hospital")
        self.assertEqual(settings_store.get_settings()["appointments"]["slotDurationMinutes"], 45)
        fresh_read = json.loads(settings_store.SETTINGS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(fresh_read["ai"]["retrievalChunkCount"], 5)

    def test_invalid_values_are_rejected_without_overwriting_saved_settings(self):
        original = settings_store.initialize_settings()
        with self.assertRaises(ValueError):
            settings_store.save_settings({"ai": {"retrievalChunkCount": 99}})
        self.assertEqual(settings_store.get_settings(), original)
        with self.assertRaises(ValueError):
            settings_store.save_settings({"appearance": {"accentColor": "red"}})

    def test_api_get_save_and_restore_defaults(self):
        data_dir = Path(self.temp_dir.name) / "data"
        with patch.object(main.appointment_store, "EXCEL_FILE", data_dir / "appointments.xlsx"), \
             patch.object(main.lab_store, "EXCEL_FILE", data_dir / "laboratory.xlsx"):
            with TestClient(main.app) as client:
                initial = client.get("/settings")
                self.assertEqual(initial.status_code, 200)
                body = initial.json()["settings"]
                body["general"]["hospitalName"] = "API Test Hospital"
                body["appointments"]["slotDurationMinutes"] = 20
                saved = client.put("/settings", json={"settings": body})
                self.assertEqual(saved.status_code, 200)
            # A fresh FastAPI lifespan reads the persisted JSON settings again.
            with TestClient(main.app) as restarted_client:
                persisted = restarted_client.get("/settings")
                self.assertEqual(persisted.json()["settings"]["general"]["hospitalName"], "API Test Hospital")
                self.assertEqual(persisted.json()["settings"]["appointments"]["slotDurationMinutes"], 20)
                defaults = restarted_client.post("/settings/restore-defaults")
                self.assertEqual(defaults.status_code, 200)
                self.assertEqual(settings_store.get_settings()["appointments"]["slotDurationMinutes"], 30)
                self.assertFalse(defaults.json()["settings"].get("passwords"))

    def test_saved_retrieval_limits_are_used_by_the_live_rag_query(self):
        settings_store.initialize_settings()
        settings_store.save_settings({"ai": {"retrievalChunkCount": 4, "distanceThreshold": 0.4}})

        class FakeModel:
            def encode(self, query, convert_to_numpy=True):
                class FakeVector:
                    def tolist(self):
                        return [0.1, 0.2]
                return FakeVector()

        class FakeCollection:
            requested_count = None

            def count(self):
                return 4

            def query(self, *, query_embeddings, n_results):
                self.requested_count = n_results
                return {
                    "distances": [[0.2, 0.7, 0.3, 1.8]],
                    "metadatas": [[{"filename": "one.txt", "chunk_index": 0}, {"filename": "two.txt", "chunk_index": 0}, {"filename": "three.txt", "chunk_index": 0}, {"filename": "four.txt", "chunk_index": 0}]],
                    "documents": [["one", "two", "three", "four"]],
                    "ids": [["1", "2", "3", "4"]],
                }

        collection = FakeCollection()
        with patch.object(rag_engine, "_get_resources", return_value=(FakeModel(), collection)), \
             patch.object(rag_engine, "_call_ollama", return_value="The local policy says this [S1]."):
            answer = rag_engine.answer_question("What does the local policy say?")
        self.assertEqual(collection.requested_count, 4)
        self.assertEqual(len(answer["sources"]), 2)
        self.assertEqual(answer["validation_status"], "verified")

    def test_knowledge_document_upload_listing_and_delete_api(self):
        temp_root = Path(self.temp_dir.name) / "project-data"
        with patch.object(main.appointment_store, "EXCEL_FILE", temp_root / "appointments.xlsx"), \
             patch.object(main.lab_store, "EXCEL_FILE", temp_root / "laboratory.xlsx"), \
             patch.object(main.rag_engine, "DB_PATH", temp_root / "chroma_db"):
            with TestClient(main.app) as client:
                upload = client.post("/settings/ai/knowledge/documents", files={"file": ("policy.md", b"UTF-8 policy text", "text/markdown")})
                self.assertEqual(upload.status_code, 201, upload.text)
                listed = client.get("/settings/ai/knowledge/documents")
                self.assertEqual([item["filename"] for item in listed.json()["documents"]], ["policy.md"])
                removed = client.delete("/settings/ai/knowledge/documents/policy.md")
                self.assertEqual(removed.status_code, 200)
                self.assertEqual(client.get("/settings/ai/knowledge/documents").json()["documents"], [])


if __name__ == "__main__":
    unittest.main()
