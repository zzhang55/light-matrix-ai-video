import json
import unittest

from services.group_buy_ai_organizer import organize_group_buy_inputs_with_ai


class GroupBuyAiOrganizerTests(unittest.TestCase):
    def test_keeps_only_facts_supported_by_the_corresponding_input(self):
        def fake_chat(messages, **kwargs):
            del kwargs
            self.assertIn("杭州舒心推拿馆", messages[1]["content"])
            return json.dumps({
                "store": {
                    "name": "杭州舒心推拿馆",
                    "city": "杭州",
                    "address": "西湖区文三路",
                    "industry": "全国连锁养生品牌",
                },
                "offer": {
                    "name": "60分钟肩颈推拿",
                    "deal_price": "99元",
                    "original_price": "399元",
                    "service_duration": "60分钟",
                    "service_items": ["肩颈推拿", "免费艾灸"],
                },
            }, ensure_ascii=False), {}

        result = organize_group_buy_inputs_with_ai({
            "store_input": "杭州舒心推拿馆，地址在西湖区文三路。",
            "offer_input": "60 分钟肩颈推拿，团购价 99 元。",
            "known_stores": [{"id": 88, "name": "不应发送的秘密门店"}],
        }, chat_json=fake_chat)

        self.assertEqual(result["store"]["name"], "杭州舒心推拿馆")
        self.assertEqual(result["store"]["city"], "杭州")
        self.assertEqual(result["store"]["address"], "西湖区文三路")
        self.assertNotIn("industry", result["store"])
        self.assertEqual(result["offer"]["deal_price"], "99元")
        self.assertNotIn("original_price", result["offer"])
        self.assertEqual(result["offer"]["service_items"], ["肩颈推拿"])
        self.assertEqual(
            result["offer"]["source_text"],
            "60 分钟肩颈推拿，团购价 99 元。",
        )

    def test_existing_record_ids_are_not_sent_to_the_model(self):
        captured = {}

        def fake_chat(messages, **kwargs):
            del kwargs
            captured["content"] = messages[1]["content"]
            return '{"store": {}, "offer": {}}', {}

        result = organize_group_buy_inputs_with_ai({
            "store_input": {"id": 42},
            "offer_input": "肩颈按摩团购",
            "known_stores": [{"id": 42, "name": "私有门店名称"}],
        }, chat_json=fake_chat)

        self.assertNotIn("42", captured["content"])
        self.assertNotIn("私有门店名称", captured["content"])
        self.assertEqual(result["store"], {})
        self.assertEqual(result["offer"]["source_text"], "肩颈按摩团购")


if __name__ == "__main__":
    unittest.main()
