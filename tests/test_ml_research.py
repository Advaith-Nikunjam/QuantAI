"""Report integrity, authorization and no order-control side effects."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from quantai.api import create_app
from quantai.config import Config
from quantai.ml_research import catalog, RESULTS


class MLResearchTests(unittest.TestCase):
    def test_catalog(self):
        data = catalog()
        self.assertFalse(data["model_order_authority"])
        self.assertEqual(data["execution"], "research_only")
        self.assertEqual(data["unavailable"], [])
        wave, pilot = data["runs"]
        self.assertEqual((wave["archive_count"], wave["candles"]), (132, 1154304))
        self.assertEqual((pilot["archive_count"], pilot["candles"]), (48, 420480))
        self.assertEqual(wave["report"]["v2_baseline_holdout"]["trades"], 1590)
        self.assertEqual(pilot["report"]["holdout_baseline"]["trades"], 2338)
        for run in data["runs"]:
            self.assertIsNone(run["report"]["selected"])
            self.assertFalse(run["report"]["approved_for_trading"])

    def test_unified_pilot_is_read_only(self):
        u = catalog()["unified_pilot"]
        self.assertEqual((u["archive_count"], u["candles"], u["finite_forecasts"]), (56, 16128, 188))
        self.assertEqual(u["unified_pilot"]["trades"], 3)
        self.assertFalse(u["approved_for_trading"])
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            shutil.copytree(RESULTS,path,dirs_exist_ok=True)
            file=path/"unified-kronos-2026-report.json"
            r=json.loads(file.read_text());r["approved_for_trading"]=True;file.write_text(json.dumps(r))
            self.assertIsNone(catalog(path)["unified_pilot"])

    def test_missing_and_corrupt_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            self.assertEqual(len(catalog(path)["unavailable"]), 2)
            shutil.copytree(RESULTS, path, dirs_exist_ok=True)
            with (path / "wave2-2026-manifest.json").open("a") as f:
                f.write(" ")
            data = catalog(path)
            self.assertEqual([r["id"] for r in data["runs"]], ["pilot-2025"])
            self.assertEqual(data["unavailable"][0]["id"], "wave2-2026")

    def test_auth_and_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = Config(db=Path(directory) / "test.sqlite3", source="replay",
                         api_token="test-token", paper_entries=True)
            with TestClient(create_app(cfg)) as client:
                hdr = {"Authorization": "Bearer test-token"}
                self.assertEqual(client.get("/api/ml-research").status_code, 401)
                before = client.get("/api/state", headers=hdr).json()
                response = client.get("/api/ml-research", headers=hdr)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.json()["runs"]), 2)
                self.assertEqual(client.post("/api/ml-research", headers=hdr).status_code, 405)
                after = client.get("/api/state", headers=hdr).json()
                for k in ("equity", "positions", "trades", "orders", "margin", "paused"):
                    self.assertEqual(before[k], after[k])
