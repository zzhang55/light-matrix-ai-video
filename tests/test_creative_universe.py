import json
import tempfile
import unittest
from pathlib import Path

from services.creative_universe_service import (
    load_creative_catalogue,
    normalize_target_duration,
)
from services.billing_catalog import BILLING_COSTS, billing_config, video_coin_cost_for_duration


class CreativeUniverseCatalogueTests(unittest.TestCase):
    def test_skill_catalogue_contract_fields_are_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "creative-modules.json"
            path.write_text(json.dumps({
                "version": "test",
                "modules": [{
                    "id": "history-court",
                    "title": "公堂行业审判",
                    "category": "历史方向",
                    "summary": "把行业问题变成案件",
                    "mechanism": "证词与判词递进",
                    "hook_pattern": "惊堂木落下",
                    "product_roles": ["关键证物", "翻案线索"],
                    "fit_tags": ["美业", "服务业"],
                    "difficulty": "medium",
                    "risk_tags": ["避免影视角色复刻"],
                    "chat_starters": ["换成未来法庭"],
                }],
            }, ensure_ascii=False), "utf-8")
            catalogue = load_creative_catalogue(path)
        item = catalogue["items"][0]
        self.assertEqual(item["category_id"], "历史方向")
        self.assertEqual(item["hook"], "惊堂木落下")
        self.assertEqual(item["product_role"], "关键证物、翻案线索")
        self.assertEqual(item["tags"], ["美业", "服务业"])
        self.assertEqual(item["risk_notes"], ["避免影视角色复刻"])
        self.assertEqual(item["chat_starters"], ["换成未来法庭"])

    def test_new_duration_normalization_never_creates_ten_seconds(self):
        self.assertEqual(normalize_target_duration(None), 30)
        self.assertEqual(normalize_target_duration(10), 30)
        self.assertEqual([normalize_target_duration(value) for value in (20, 30, 40)], [20, 30, 40])


class BillingDurationTests(unittest.TestCase):
    def test_video_duration_prices_include_forty_without_changing_legacy_prices(self):
        self.assertEqual(video_coin_cost_for_duration(10), 1135)
        self.assertEqual(video_coin_cost_for_duration(20), 2035)
        self.assertEqual(video_coin_cost_for_duration(30), 2935)
        self.assertEqual(video_coin_cost_for_duration(40), 3835)
        self.assertEqual(BILLING_COSTS["video"][40], 3835)
        self.assertEqual(billing_config()["costs"]["video"][40], 3835)


if __name__ == "__main__":
    unittest.main()
