"""API tests for the local FastAPI service (Phase 3)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from autocomplete import TrieIndex
from continuation import ProfileRegistry, WritingAssistant
from scripts.data_utils import write_gz_tsv
from server import create_app, run_server


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data_dir = root / "generated"
        self.settings_path = root / "settings.json"

        write_gz_tsv(self.data_dir / "ngrams_formal.tsv.gz", ["2\tthe cat\t100"])
        write_gz_tsv(self.data_dir / "ngrams_informal.tsv.gz", ["2\tthe buddy\t80"])
        write_gz_tsv(self.data_dir / "phrases.tsv.gz", ["the cat sat\t100\t3"])
        write_gz_tsv(self.data_dir / "technology_terms.tsv.gz", ["api\t1.0\tmdn"])
        write_gz_tsv(self.data_dir / "food_terms.tsv.gz", ["pizza\t1.0\twikipedia"])

        trie = TrieIndex([("apple", 0.9), ("apply", 0.5), ("banana", 0.4)], k=5)
        assistant = WritingAssistant(trie, ProfileRegistry(self.data_dir))
        self.client = TestClient(
            create_app(
                assistant=assistant,
                settings_path=self.settings_path,
                data_dir=self.data_dir,
            )
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_health(self) -> None:
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["host"], "127.0.0.1")
        self.assertEqual(body["words"], 3)

    def test_settings_persistence_and_partial_update(self) -> None:
        initial = self.client.get("/settings")
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.json()["topic"], "general")

        updated = self.client.post(
            "/settings",
            json={"topic": "technology", "formality": "informal"},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["topic"], "technology")
        self.assertEqual(updated.json()["formality"], "informal")
        self.assertEqual(updated.json()["scope"], "include-next")

        persisted = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(persisted["topic"], "technology")
        self.assertEqual(persisted["formality"], "informal")

    def test_suggest_current_word_and_next_word(self) -> None:
        word_res = self.client.get("/suggest", params={"q": "ap", "k": 2})
        self.assertEqual(word_res.status_code, 200)
        body = word_res.json()
        self.assertEqual(
            body["suggestions"],
            [
                {"text": "apple", "confidence": None, "source": "trie"},
                {"text": "apply", "confidence": None, "source": "trie"},
            ],
        )
        self.assertIsNone(body["debug"])

        next_res = self.client.get(
            "/suggest",
            params={"context": "the", "scope": "include-next", "debug": "true"},
        )
        self.assertEqual(next_res.status_code, 200)
        nxt = next_res.json()
        self.assertEqual(nxt["suggestions"][0]["text"], "cat sat")
        self.assertEqual(nxt["suggestions"][0]["source"], "ngram:2")
        self.assertAlmostEqual(nxt["suggestions"][0]["confidence"], 1.0)
        self.assertAlmostEqual(nxt["debug"]["coverage"], 1.0)

    def test_suggest_uses_saved_settings_and_validates_inputs(self) -> None:
        self.client.post("/settings", json={"formality": "informal", "scope": "current-only"})
        res = self.client.get("/suggest", params={"context": "the"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["suggestions"], [])
        self.assertEqual(res.json()["formality"], "informal")

        for bad_params in (
            {"k": 0},
            {"k": 6},
            {"topic": "sports"},
            {"formality": "slang"},
            {"scope": "everywhere"},
            {"q": "two words"},
            {"q": "a" * 65},
            {"context": "x" * 1001},
        ):
            bad = self.client.get("/suggest", params=bad_params)
            self.assertEqual(bad.status_code, 422, f"expected 422 for {bad_params}")

    def test_refuses_non_localhost_bind(self) -> None:
        with self.assertRaises(ValueError):
            run_server(host="0.0.0.0")
        rejected = self.client.get("/health", headers={"Host": "evil.example.com"})
        self.assertEqual(rejected.status_code, 400)

    def test_serves_demo_editor_and_extension_cors(self) -> None:
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="editor"', page.text)
        self.assertIn('id="engine-pill"', page.text)
        self.assertIn("./editor.css", page.text)
        self.assertIn("./editor.js", page.text)
        self.assertIn('name="aa-remote-api"', page.text)
        self.assertEqual(self.client.get("/editor.css").status_code, 200)
        self.assertEqual(self.client.get("/editor.js").status_code, 200)
        self.assertEqual(self.client.get("/assistant-ui.css").status_code, 200)
        self.assertEqual(self.client.get("/assistant-ui.js").status_code, 200)
        self.assertEqual(self.client.get("/personalizer.js").status_code, 200)
        self.assertEqual(self.client.get("/smart-client.js").status_code, 200)
        self.assertEqual(self.client.get("/smart-model-loader.js").status_code, 200)
        self.assertIn("/download/extension.zip", page.text)

        import io
        import zipfile

        zres = self.client.get(
            "/download/extension.zip",
            headers={
                "Host": "autocomplete-writing-assistant.onrender.com",
                "X-Forwarded-Proto": "https",
            },
        )
        # Default local TestClient blocks non-local Host via TrustedHostMiddleware,
        # so also test local zip and remote pre-baked zip separately.
        self.assertEqual(zres.status_code, 400)

        local_zip = self.client.get("/download/extension.zip")
        self.assertEqual(local_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(local_zip.content)) as zf:
            names = set(zf.namelist())
        self.assertIn("manifest.json", names)
        self.assertIn("config.js", names)
        self.assertIn("content.js", names)
        self.assertIn("personalizer.js", names)

        remote_app = create_app(
            assistant=WritingAssistant(TrieIndex([("apple", 0.9)], k=5), ProfileRegistry(self.data_dir)),
            settings_path=self.settings_path,
            data_dir=self.data_dir,
            allow_remote=True,
        )
        remote_zip = TestClient(remote_app).get(
            "/download/extension.zip",
            headers={
                "Host": "autocomplete-writing-assistant.onrender.com",
                "X-Forwarded-Proto": "https",
            },
        )
        self.assertEqual(remote_zip.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(remote_zip.content)) as zf:
            cfg = zf.read("config.js").decode("utf-8")
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        self.assertIn("https://autocomplete-writing-assistant.onrender.com", cfg)
        self.assertIn(
            "https://autocomplete-writing-assistant.onrender.com/*",
            manifest["host_permissions"],
        )
        self.assertIn(
            "https://autocomplete-writing-assistant.onrender.com/*",
            manifest["content_scripts"][0]["matches"],
        )

        cors = self.client.get(
            "/health",
            headers={"Origin": "chrome-extension://abcdefghijklmnop"},
        )
        self.assertEqual(cors.status_code, 200)
        self.assertEqual(
            cors.headers.get("access-control-allow-origin"),
            "chrome-extension://abcdefghijklmnop",
        )

    def test_extension_manifest_is_valid_mv3_and_safe_permissions(self) -> None:
        ext_dir = Path("extension")
        manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertTrue((ext_dir / manifest["action"]["default_popup"]).exists())
        self.assertTrue((ext_dir / manifest["background"]["service_worker"]).exists())
        for host in manifest["host_permissions"]:
            self.assertRegex(host, r"^http://(127\.0\.0\.1|localhost):8765/")
        self.assertEqual(
            manifest["optional_host_permissions"],
            ["http://*/*", "https://*/*"],
        )
        for cs in manifest["content_scripts"]:
            for match in cs["matches"]:
                self.assertRegex(match, r"^http://(127\.0\.0\.1|localhost):8765/")
            for asset in (*cs["js"], *cs["css"]):
                self.assertTrue((ext_dir / asset).exists(), asset)

    def test_public_mode_api_key_rate_limit_and_phrase_topic(self) -> None:
        trie = TrieIndex([("running", 0.9)], k=5)
        assistant = WritingAssistant(trie, ProfileRegistry(self.data_dir))
        public_client = TestClient(
            create_app(
                assistant=assistant,
                settings_path=self.settings_path,
                data_dir=self.data_dir,
                api_key="secret-token",
                allow_remote=True,
                rate_limit_per_min=2,
            )
        )
        self.assertEqual(public_client.get("/health").json()["mode"], "public")
        self.assertEqual(public_client.get("/suggest", params={"q": "run"}).status_code, 401)
        self.assertEqual(
            public_client.get(
                "/suggest",
                params={"q": "run"},
                headers={"X-API-Key": "secret-token"},
            ).status_code,
            200,
        )
        phrase_res = public_client.get(
            "/suggest",
            params={"context": "the", "topic": "phrase"},
            headers={"X-API-Key": "secret-token"},
        )
        self.assertEqual(phrase_res.status_code, 200)
        self.assertEqual(phrase_res.json()["suggestions"][0]["text"], "cat sat")
        self.assertEqual(
            public_client.get(
                "/suggest",
                params={"q": "run"},
                headers={"X-API-Key": "secret-token"},
            ).status_code,
            429,
        )

        open_public = TestClient(
            create_app(
                assistant=assistant,
                settings_path=self.settings_path,
                data_dir=self.data_dir,
                allow_remote=True,
                rate_limit_per_min=1,
            )
        )
        self.assertEqual(
            open_public.post("/settings", json={"topic": "food"}).status_code,
            403,
        )
        self.assertEqual(
            open_public.get(
                "/suggest", params={"q": "run"}, headers={"X-Forwarded-For": "1.2.3.4"}
            ).status_code,
            200,
        )
        self.assertEqual(
            open_public.get(
                "/suggest", params={"q": "run"}, headers={"X-Forwarded-For": "5.6.7.8"}
            ).status_code,
            200,
        )
        self.assertEqual(
            open_public.get(
                "/suggest", params={"q": "run"}, headers={"X-Forwarded-For": "1.2.3.4"}
            ).status_code,
            429,
        )

    def test_smart_suggest_with_mocked_model(self) -> None:
        trie = TrieIndex([("apple", 0.9), ("apply", 0.5)], k=5)
        assistant = WritingAssistant(trie, ProfileRegistry(self.data_dir))
        client = TestClient(
            create_app(
                assistant=assistant,
                settings_path=self.settings_path,
                data_dir=self.data_dir,
                smart_model=lambda _prompt: '["apply", "apple"]',
                smart_model_path="/tmp/model.gguf",
            )
        )

        self.assertEqual(client.get("/health").status_code, 200)
        status = client.get("/smart-status").json()
        self.assertTrue(status["available"])
        self.assertTrue(status["configured"])
        self.assertEqual(status["runtime"], "server")

        res = client.get("/smart-suggest", params={"q": "ap", "k": 2})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual([i["text"] for i in body["suggestions"]], ["apply", "apple"])
        self.assertFalse(body["degraded"])
        self.assertTrue(body["available"])
        self.assertGreaterEqual(body["latency_ms"], 0.0)

        plain = client.get("/suggest", params={"q": "ap", "k": 2}).json()
        self.assertEqual([i["text"] for i in plain["suggestions"]], ["apple", "apply"])
        self.assertNotIn("degraded", plain)

    def test_smart_status_reports_configured_path_without_runtime(self) -> None:
        client = TestClient(
            create_app(
                assistant=WritingAssistant(
                    TrieIndex([("apple", 0.9)], k=5), ProfileRegistry(self.data_dir)
                ),
                settings_path=self.settings_path,
                data_dir=self.data_dir,
                smart_model_path="/tmp/model.gguf",
            )
        )
        status = client.get("/smart-status").json()
        self.assertTrue(status["configured"])
        self.assertFalse(status["available"])
        self.assertIsNone(status["runtime"])
        self.assertNotIn("model.gguf", client.get("/smart-status").text)

    def test_smart_suggest_without_model_degrades(self) -> None:
        client = TestClient(
            create_app(
                assistant=WritingAssistant(
                    TrieIndex([("apple", 0.9)], k=5), ProfileRegistry(self.data_dir)
                ),
                settings_path=self.settings_path,
                data_dir=self.data_dir,
            )
        )
        status = client.get("/smart-status").json()
        self.assertFalse(status["available"])
        self.assertFalse(status["configured"])
        body = client.get("/smart-suggest", params={"q": "ap", "k": 2}).json()
        self.assertEqual([i["text"] for i in body["suggestions"]], ["apple"])
        self.assertTrue(body["degraded"])
        self.assertFalse(body["available"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
