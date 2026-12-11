import unittest

from services.video_pipeline_service import build_video_plan


class GroupBuyMultiSegmentPlanTests(unittest.TestCase):
    def _build_plan(self, shots, *, target_duration, product=None):
        return build_video_plan(
            template={"id": 1, "version": 1, "title": "基础模板"},
            store={"id": 8, "name": "测试门店"},
            person=None,
            scene={"id": 21},
            generated_content={
                "title": "团购共创",
                "script_text": "".join(row["dialogue"] for row in shots),
                "shots": shots,
            },
            plan_id=3,
            user_id=5,
            timestamp="2026-08-14T00:00:00+08:00",
            model_profile={"provider": "seedance", "unit_price_720p": 0},
            target_duration=target_duration,
            product=product,
            presenter_mode="none",
            require_product_for_no_people=False,
        )

    def test_explicit_director_segments_keep_non_legacy_total_duration(self):
        plan = self._build_plan(
            [
                {
                    "duration": 12,
                    "dialogue": "第一段",
                    "visual": "参考真实门店，稳定推进",
                },
                {
                    "duration": 11,
                    "dialogue": "第二段",
                    "visual": "保持同一门店，动作承接",
                },
            ],
            target_duration=23,
        )

        self.assertEqual(plan["target_duration"], 23)
        self.assertEqual(plan["generation_mode"], "multi_clip")
        self.assertEqual([shot["duration"] for shot in plan["shots"]], [12, 11])

    def test_confirmed_director_prompt_is_concise_and_material_grounded(self):
        dialogue = "这句锁定台词在正式提示词里只出现一次。"
        source_policy = "generated_with_references"
        plan = self._build_plan(
            [{
                "duration": 15,
                "dialogue": dialogue,
                "visual": "从护理室入口缓慢推进到整洁床位",
                "task_action": "沿过道完成一次不间断的稳定推进",
                "camera_plan": "平视中景缓慢推进",
                "transition": "hard_cut",
                # Even an unsafe upstream hint cannot claim an unbound frame.
                "continuity_reference_strategy": "previous_tail_frame",
                "source_policy": source_policy,
                "storyboard_stage": "director_confirmed",
            }],
            target_duration=15,
            product={"id": 22},
        )

        shot = plan["shots"][0]
        prompt = shot["prompt"]
        self.assertIn("画面意图：从护理室入口缓慢推进到整洁床位", prompt)
        self.assertIn("主体动作：沿过道完成一次不间断的稳定推进", prompt)
        self.assertIn("图片1=真实门店场景", prompt)
        self.assertIn("图片2=真实产品或仪器", prompt)
        self.assertIn("本段0–15秒为单一连续镜头", prompt)
        self.assertIn("仅以图片1、图片2为依据", prompt)
        self.assertIn("供后期直接切换", prompt)
        self.assertEqual(prompt.count(dialogue), 1)
        self.assertNotIn("上一段", prompt)
        self.assertNotIn("previous_tail_frame", prompt)
        for parameter in ("--duration", "--resolution", "--ratio", "720p", "9:16"):
            self.assertNotIn(parameter, prompt)
        self.assertEqual(shot["dialogue"], dialogue)
        self.assertEqual(shot["reference_assets"], [21, 22])
        self.assertEqual(shot["source_policy"], source_policy)
        self.assertNotIn("prompt_compiler", shot)

    def test_non_director_prompt_keeps_legacy_output(self):
        plan = self._build_plan(
            [{
                "duration": 15,
                "dialogue": "旧链路台词",
                "shot_type": "门店环境中景",
                "task_action": "稳定展示护理床",
                "visual": "柔和室内光",
                "source_policy": "legacy_policy_must_not_change_output",
            }],
            target_duration=15,
            product={"id": 22},
        )

        self.assertEqual(
            plan["shots"][0]["prompt"],
            (
                "9:16 真实产品与门店展示短视频，第 1 镜。门店环境中景。"
                "画面动作：稳定展示护理床。保持产品外观、包装、颜色和材质一致。"
                "保持门店空间布局、光线和主要陈设一致。画面要求：柔和室内光。"
                "口播仅作为画外音；画面中不得出现人物、真人手部或身体，也不得出现人影或人体局部。"
                "光线柔和，不生成字幕、标识、二维码或水印。"
            ),
        )
        self.assertNotIn("source_policy", plan["shots"][0])


if __name__ == "__main__":
    unittest.main()
