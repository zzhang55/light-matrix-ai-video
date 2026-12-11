import copy
import json
import unittest

from services.asset_plan_service import build_asset_plan
from services.local_life_storyboard_service import (
    preflight_local_life_script,
)
from services.template_recipe_service import (
    TemplateRecipeError,
    compile_template_recipe,
    load_template_recipe,
    snapshot_sha256,
    validate_template_recipe,
)


class TemplateRecipeServiceTests(unittest.TestCase):
    def setUp(self):
        self.recipe = load_template_recipe()
        self.variables = {
            "store_name": "江城松弛馆",
            "city": "武汉",
            "project_name": "肩颈舒缓体验",
            "project_selling_point": "独立安静空间与规范用品",
            "cta_text": "想了解可以提前预约",
        }

    def _recipe_copy(self):
        return copy.deepcopy(self.recipe)

    def test_official_recipe_compiles_into_existing_single_task_contract(self):
        result = compile_template_recipe(self.recipe, self.variables)
        script = result["script_json"]

        self.assertEqual(result["source_type"], "template_gallery")
        self.assertNotIn("template_id", result)
        self.assertEqual(
            result["gallery_template_ref"]["gallery_template_id"],
            "store_atmosphere_offer",
        )
        self.assertEqual(
            result["gallery_template_version_ref"][
                "gallery_template_version_id"
            ],
            "store_atmosphere_offer_v1",
        )
        self.assertEqual(script["generation_mode"], "single_task")
        self.assertEqual(script["duration_seconds"], 15)
        self.assertEqual(script["content_mode"], "boss_talk")
        self.assertEqual(script["presenter_mode"], "none")
        self.assertEqual(len(script["visual_beats"]), 4)
        self.assertIn("江城松弛馆", script["full_dialogue"])
        self.assertIn("武汉", script["full_dialogue"])
        self.assertIn("肩颈舒缓体验", script["full_dialogue"])
        self.assertNotIn("{{", json.dumps(script, ensure_ascii=False))
        self.assertIsNone(script["bgm"]["track_id"])
        self.assertEqual(script["audio_policy"], {
            "allow_user_audio_upload": False,
            "allow_voice_clone": False,
            "bgm_mode": "disabled",
            "voice_reference_mode": "not_consumed",
        })
        self.assertEqual(script["postprocess_policy"], {
            "allow_structure_edit": False,
            "subtitles": False,
            "text_overlays": False,
        })
        self.assertEqual(script["safety"], {
            "allow_unverified_claims": False,
            "requires_confirmed_facts": True,
            "requires_owned_or_authorized_assets": True,
        })
        self.assertEqual(script["shots"][0]["audio_delivery"], "voice_over")
        self.assertEqual(
            result["gallery_template_version_ref"]["rights_status"],
            "project_owned_or_authorized",
        )

        preflight = preflight_local_life_script(script)
        self.assertTrue(preflight["ready"])
        plan = build_asset_plan(script, selected_idea=result["candidate"])
        self.assertEqual(plan["generation_mode"], "single_task")
        self.assertEqual(plan["person"]["strategy"], "no_people")
        self.assertEqual(
            [row["requirement_id"] for row in plan["requirements"]],
            ["storefront_scene", "interior_scene", "project_product"],
        )
        self.assertEqual(
            [row["allowed_asset_kinds"] for row in plan["requirements"]],
            [["scene"], ["scene"], ["product"]],
        )
        self.assertTrue(all(
            row["required"] for row in plan["requirements"]
        ))

    def test_snapshots_and_hashes_are_deterministic_and_detached(self):
        recipe = self._recipe_copy()
        variables = dict(reversed(list(self.variables.items())))
        first = compile_template_recipe(recipe, variables)
        second = compile_template_recipe(self.recipe, self.variables)

        for key in (
            "template_spec_sha256",
            "template_input_sha256",
            "template_execution_sha256",
        ):
            self.assertEqual(first[key], second[key])
        self.assertEqual(
            snapshot_sha256(first["template_spec_snapshot"]),
            first["template_spec_sha256"],
        )
        self.assertEqual(
            snapshot_sha256(first["template_input_snapshot"]),
            first["template_input_sha256"],
        )
        self.assertEqual(
            snapshot_sha256(first["template_execution_snapshot"]),
            first["template_execution_sha256"],
        )

        execution_before = copy.deepcopy(first["template_execution_snapshot"])
        recipe["title"] = "调用方后来修改的标题"
        variables["store_name"] = "调用方后来修改的门店"
        first["script_json"]["full_dialogue"] = "调用方修改"
        first["candidate"]["title"] = "调用方修改"
        self.assertEqual(
            first["template_spec_snapshot"]["title"],
            "15秒门店氛围与项目卖点",
        )
        self.assertEqual(
            first["template_input_snapshot"]["confirmed_variables"][
                "store_name"
            ],
            "江城松弛馆",
        )
        self.assertEqual(
            first["template_execution_snapshot"], execution_before
        )

    def test_recipe_requires_fixed_duration_aspect_and_continuous_beats(self):
        invalid_cases = []

        duration = self._recipe_copy()
        duration["duration_seconds"] = 14
        invalid_cases.append((duration, "15秒"))

        aspect = self._recipe_copy()
        aspect["aspect_ratio"] = "16:9"
        invalid_cases.append((aspect, "9:16"))

        too_few = self._recipe_copy()
        too_few["visual_beats_template"] = too_few[
            "visual_beats_template"
        ][:3]
        invalid_cases.append((too_few, "4至7"))

        gap = self._recipe_copy()
        gap["visual_beats_template"][1]["start_seconds"] = 3.5
        invalid_cases.append((gap, "连续"))

        short = self._recipe_copy()
        short["visual_beats_template"][-1]["end_seconds"] = 14.5
        invalid_cases.append((short, "15秒"))

        for recipe, message in invalid_cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(TemplateRecipeError, message):
                    validate_template_recipe(recipe)

    def test_recipe_rejects_duplicate_ids_and_undeclared_placeholders(self):
        duplicate_slot = self._recipe_copy()
        duplicate_slot["slots"][1]["slot_id"] = "store_name"
        with self.assertRaisesRegex(TemplateRecipeError, "重复"):
            validate_template_recipe(duplicate_slot)

        duplicate_beat = self._recipe_copy()
        duplicate_beat["visual_beats_template"][1]["beat_id"] = (
            "storefront_opening"
        )
        with self.assertRaisesRegex(TemplateRecipeError, "重复"):
            validate_template_recipe(duplicate_beat)

        undeclared = self._recipe_copy()
        undeclared["visual_beats_template"][0]["visual"] += (
            "，并展示{{unconfirmed_price}}"
        )
        with self.assertRaisesRegex(TemplateRecipeError, "未声明"):
            validate_template_recipe(undeclared)

    def test_confirmed_variables_are_required_bounded_and_closed(self):
        missing = dict(self.variables)
        missing.pop("project_name")
        with self.assertRaisesRegex(TemplateRecipeError, "缺少必填变量"):
            compile_template_recipe(self.recipe, missing)

        too_long = dict(self.variables)
        too_long["store_name"] = "一" * 13
        with self.assertRaisesRegex(TemplateRecipeError, "最大12字"):
            compile_template_recipe(self.recipe, too_long)

        unknown = dict(self.variables)
        unknown["price"] = "99元"
        with self.assertRaisesRegex(TemplateRecipeError, "未声明的变量"):
            compile_template_recipe(self.recipe, unknown)

        unresolved_injection = dict(self.variables)
        unresolved_injection["project_name"] = "{{other_project}}"
        with self.assertRaisesRegex(TemplateRecipeError, "不能包含模板占位符"):
            compile_template_recipe(self.recipe, unresolved_injection)

    def test_asset_references_must_be_complete_and_bidirectional(self):
        unknown = self._recipe_copy()
        unknown["visual_beats_template"][0][
            "asset_requirement_ids"
        ] = ["missing_scene"]
        with self.assertRaisesRegex(TemplateRecipeError, "未知素材槽位"):
            validate_template_recipe(unknown)

        mismatch = self._recipe_copy()
        storefront = next(
            slot
            for slot in mismatch["slots"]
            if slot["slot_id"] == "storefront_scene"
        )
        storefront["used_by_visual_beats"] = [
            "storefront_opening",
            "quiet_closing",
        ]
        with self.assertRaisesRegex(TemplateRecipeError, "引用不一致"):
            validate_template_recipe(mismatch)

        empty = self._recipe_copy()
        empty["visual_beats_template"][0]["asset_requirement_ids"] = []
        with self.assertRaisesRegex(TemplateRecipeError, "必须引用素材槽位"):
            validate_template_recipe(empty)

        optional_asset = self._recipe_copy()
        optional_asset["slots"][-1]["required"] = False
        with self.assertRaisesRegex(TemplateRecipeError, "required=true"):
            validate_template_recipe(optional_asset)

    def test_published_recipe_cannot_depend_on_mutable_external_data(self):
        dependency = self._recipe_copy()
        dependency["publication"]["external_dependencies"] = [
            "current_store_record"
        ]
        with self.assertRaisesRegex(TemplateRecipeError, "外部可变"):
            validate_template_recipe(dependency)

        concrete_asset = self._recipe_copy()
        concrete_asset["slots"][-1]["asset_id"] = 42
        with self.assertRaisesRegex(TemplateRecipeError, "外部可变字段"):
            validate_template_recipe(concrete_asset)

        remote_url = self._recipe_copy()
        remote_url["candidate_template"]["why_this_works"] = (
            "运行时从 https://example.com/offer 获取文案"
        )
        with self.assertRaisesRegex(TemplateRecipeError, "外部地址"):
            validate_template_recipe(remote_url)

        wrong_rights = self._recipe_copy()
        wrong_rights["publication"]["rights_status"] = "unknown"
        with self.assertRaisesRegex(TemplateRecipeError, "rights_status"):
            validate_template_recipe(wrong_rights)

        draft = self._recipe_copy()
        draft["version_status"] = "draft"
        draft["publication"]["immutable"] = False
        validate_template_recipe(draft)
        with self.assertRaisesRegex(TemplateRecipeError, "只能编译已发布"):
            compile_template_recipe(draft, self.variables)

    def test_p0_audio_and_slot_contract_rejects_unsupported_promises(self):
        bgm = self._recipe_copy()
        bgm["audio_policy"]["bgm_mode"] = "merchant_upload"
        with self.assertRaisesRegex(TemplateRecipeError, "bgm_mode"):
            validate_template_recipe(bgm)

        cloned_voice = self._recipe_copy()
        cloned_voice["audio_policy"]["allow_voice_clone"] = True
        with self.assertRaisesRegex(TemplateRecipeError, "声音复刻"):
            validate_template_recipe(cloned_voice)

        consumed_reference = self._recipe_copy()
        consumed_reference["audio_policy"]["voice_reference_mode"] = (
            "consumed"
        )
        with self.assertRaisesRegex(TemplateRecipeError, "voice_reference_mode"):
            validate_template_recipe(consumed_reference)

        upload = self._recipe_copy()
        upload["audio_policy"]["allow_user_audio_upload"] = True
        with self.assertRaisesRegex(TemplateRecipeError, "上传音频"):
            validate_template_recipe(upload)

        legacy_audio = self._recipe_copy()
        legacy_audio["audio_policy"]["voice_clone"] = False
        with self.assertRaisesRegex(TemplateRecipeError, "字段"):
            validate_template_recipe(legacy_audio)

        audio_slot = self._recipe_copy()
        audio_slot["slots"][-1]["slot_type"] = "audio"
        with self.assertRaisesRegex(
            TemplateRecipeError, "text/scene/product/person"
        ):
            validate_template_recipe(audio_slot)

    def test_postprocess_safety_and_gallery_metadata_are_strict(self):
        subtitles = self._recipe_copy()
        subtitles["postprocess_policy"]["subtitles"] = True
        with self.assertRaisesRegex(TemplateRecipeError, "subtitles"):
            validate_template_recipe(subtitles)

        overlays = self._recipe_copy()
        overlays["postprocess_policy"]["text_overlays"] = True
        with self.assertRaisesRegex(TemplateRecipeError, "text_overlays"):
            validate_template_recipe(overlays)

        structure_edit = self._recipe_copy()
        structure_edit["postprocess_policy"]["allow_structure_edit"] = True
        with self.assertRaisesRegex(TemplateRecipeError, "allow_structure_edit"):
            validate_template_recipe(structure_edit)

        unverified_claims = self._recipe_copy()
        unverified_claims["safety"]["allow_unverified_claims"] = True
        with self.assertRaisesRegex(TemplateRecipeError, "allow_unverified_claims"):
            validate_template_recipe(unverified_claims)

        no_asset_rights = self._recipe_copy()
        no_asset_rights["safety"][
            "requires_owned_or_authorized_assets"
        ] = False
        with self.assertRaisesRegex(
            TemplateRecipeError, "requires_owned_or_authorized_assets"
        ):
            validate_template_recipe(no_asset_rights)

        no_confirmed_facts = self._recipe_copy()
        no_confirmed_facts["safety"]["requires_confirmed_facts"] = False
        with self.assertRaisesRegex(
            TemplateRecipeError, "requires_confirmed_facts"
        ):
            validate_template_recipe(no_confirmed_facts)

        for key, invalid_value in (
            ("summary", ""),
            ("selection_guidance", ""),
            ("risk_notes", []),
            ("risk_notes", [""]),
        ):
            with self.subTest(key=key, invalid_value=invalid_value):
                invalid = self._recipe_copy()
                invalid[key] = invalid_value
                with self.assertRaises(TemplateRecipeError):
                    validate_template_recipe(invalid)

    def test_cta_slot_must_be_used_in_locked_dialogue(self):
        recipe = self._recipe_copy()
        offer_segment = recipe["dialogue_segments_template"][1]
        offer_segment["exact_text"] = offer_segment["exact_text"].replace(
            "{{cta_text}}", "欢迎了解"
        )
        with self.assertRaisesRegex(
            TemplateRecipeError, "必须出现在锁定台词"
        ):
            validate_template_recipe(recipe)

    def test_presenter_mode_and_person_slot_must_agree(self):
        own_without_person = self._recipe_copy()
        own_without_person["presenter_mode"] = "own"
        with self.assertRaisesRegex(TemplateRecipeError, "必须声明 person"):
            validate_template_recipe(own_without_person)

        none_on_screen = self._recipe_copy()
        none_on_screen["dialogue_segments_template"][0][
            "visibility"
        ] = "on_screen"
        with self.assertRaisesRegex(TemplateRecipeError, "不得包含 on_screen"):
            validate_template_recipe(none_on_screen)

        generated_with_person = self._recipe_copy()
        generated_with_person["presenter_mode"] = "generated"
        generated_with_person["slots"].append({
            "slot_id": "generated_person",
            "slot_type": "person",
            "label": "错误的人物参考",
            "purpose": "不应由 generated 模式声明",
            "required": True,
            "count": 1,
            "used_by_visual_beats": ["quiet_closing"],
        })
        generated_with_person["visual_beats_template"][-1][
            "asset_requirement_ids"
        ].append("generated_person")
        with self.assertRaisesRegex(TemplateRecipeError, "不得声明 person"):
            validate_template_recipe(generated_with_person)

        generated_on_screen = self._recipe_copy()
        generated_on_screen["presenter_mode"] = "generated"
        generated_on_screen["dialogue_segments_template"][0][
            "visibility"
        ] = "on_screen"
        compiled = compile_template_recipe(
            generated_on_screen, self.variables
        )
        shot = compiled["script_json"]["shots"][0]
        self.assertEqual(shot["audio_delivery"], "mixed")
        self.assertEqual(
            shot["person_reference_policy"], "generated_character"
        )

    def test_person_is_supported_by_contract_but_not_required_by_sample(self):
        person_recipe = self._recipe_copy()
        person_recipe["presenter_mode"] = "own"
        person_recipe["slots"].append({
            "slot_id": "presenter_person",
            "slot_type": "person",
            "label": "授权出镜人物",
            "purpose": "固定需要出镜的人物身份",
            "required": True,
            "count": 1,
            "used_by_visual_beats": ["quiet_closing"],
        })
        person_recipe["visual_beats_template"][-1][
            "asset_requirement_ids"
        ].append("presenter_person")
        person_recipe["dialogue_segments_template"][1][
            "visibility"
        ] = "on_screen"

        validated = validate_template_recipe(person_recipe)
        compiled = compile_template_recipe(validated, self.variables)
        kinds = [
            requirement["allowed_asset_kinds"]
            for requirement in compiled["script_json"][
                "asset_requirements"
            ]["requirements"]
        ]
        self.assertIn(["person"], kinds)
        self.assertEqual(
            compiled["script_json"]["shots"][0]["audio_delivery"],
            "mixed",
        )
        self.assertFalse(any(
            slot["slot_type"] == "person"
            for slot in self.recipe["slots"]
        ))


if __name__ == "__main__":
    unittest.main()
