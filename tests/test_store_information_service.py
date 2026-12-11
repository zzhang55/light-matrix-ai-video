import unittest

from services.store_information_service import (
    normalize_store_information_items,
    organize_store_information,
)


class StoreInformationServiceTests(unittest.TestCase):
    def test_paragraphs_become_editable_evidence_backed_rows(self):
        source = (
            "全国100多家门店\n\n"
            "所有项目按次收费，不推销、不办卡\n\n"
            "主要服务久坐上班族，做肩颈和腰背放松"
        )
        result = organize_store_information(source, use_model=False)
        self.assertEqual(len(result["items"]), 3)
        self.assertEqual(
            [item["category"] for item in result["items"]],
            ["brand_scale", "service_promise", "target_customer"],
        )
        self.assertTrue(all(item["source_text"] in source for item in result["items"]))
        self.assertTrue(all(item["confirmed"] is False for item in result["items"]))

    def test_normalization_deduplicates_and_preserves_custom_labels(self):
        items = normalize_store_information_items([
            {"label": "收费方式", "value": "按次收费", "category": "service_promise"},
            {"label": "收费方式", "value": "按次收费", "category": "service_promise"},
            {"label": "我的备注", "value": "周末需要预约", "category": "custom"},
        ])
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1]["label"], "我的备注")
        self.assertEqual(items[1]["category"], "other")

    def test_empty_and_oversized_input_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "请先输入"):
            organize_store_information("  ", use_model=False)
        with self.assertRaisesRegex(ValueError, "不能超过"):
            organize_store_information("门" * 6001, use_model=False)


if __name__ == "__main__":
    unittest.main()
