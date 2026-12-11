import copy
import hashlib
import json
import unittest

from services.group_buy_director_service import (
    GroupBuyDirectorError,
    GroupBuyDirectorService,
    build_deterministic_execution_plan,
    create_execution_plan,
    director_input_from_handoff,
    validate_execution_plan,
)


def digest(value):
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class GroupBuyDirectorPureFunctionTests(unittest.TestCase):
    def setUp(self):
        self.locked_context = {
            "store": {
                "id": 10,
                "name": "舒心推拿馆",
                "city": "杭州",
            },
            "offer": {
                "id": 20,
                "store_id": 10,
                "version": 3,
                "name": "六十分钟肩颈放松",
                "deal_price": "九十九元",
            },
        }
        self.script = {
            "schema_version": 2,
            "title": "附近上班族肩颈放松",
            "dialogue_segments": [
                {
                    "segment_id": "hook",
                    "exact_text": "附近上班久坐，肩颈总是紧绷吗？",
                    "start": 0,
                    "end": 7,
                },
                {
                    "segment_id": "value",
                    "exact_text": "舒心推拿馆这次主推六十分钟肩颈放松，团购价九十九元。",
                    "start": 7,
                    "end": 18,
                },
                {
                    "segment_id": "cta",
                    "exact_text": "想让身体松一松，可以按页面说明提前预约到店。",
                    "start": 20,
                    "end": 28,
                },
            ],
            "visual_brief": "真实门店内景、服务细节与自然到店氛围。",
            "visual_beats": [
                {
                    "id": "visual-1", "title": "环境建立", "start": 0, "end": 5,
                    "visual": "久坐后的肩颈状态与真实室内环境",
                    "action": "镜头自然进入真实门店空间", "camera": "中景推进",
                    "reference_roles": ["store_interior"],
                },
                {
                    "id": "visual-2", "title": "服务展开", "start": 5, "end": 12,
                    "visual": "护理空间和规范服务细节",
                    "action": "沿真实空间呈现服务准备", "camera": "稳定中景",
                    "reference_roles": ["service_detail"],
                },
                {
                    "id": "visual-3", "title": "细节推进", "start": 12, "end": 22,
                    "visual": "真实服务细节与自然过程",
                    "action": "完成一个连续服务细节动作", "camera": "细节近景",
                    "reference_roles": ["service_detail"],
                },
                {
                    "id": "visual-4", "title": "自然收尾", "start": 22, "end": 30,
                    "visual": "放松后的自然状态与到店邀请",
                    "action": "回到整洁空间自然收束", "camera": "中景收束",
                    "reference_roles": ["store_interior"],
                },
            ],
            "asset_requirements": {
                "required_asset_roles": ["store_interior", "service_detail"]
            },
            "target_duration": 30,
        }
        self.cost_fn = lambda plan: plan["segment_count"] * 120

    @property
    def full_dialogue(self):
        return "".join(
            row["exact_text"] for row in self.script["dialogue_segments"]
        )

    def valid_ai_plan(self, payload, *, rationale="AI判断两段更适合当前节奏"):
        plan = copy.deepcopy(payload["deterministic_plan"])
        plan["rationale"] = rationale
        # The model is not authoritative for either of these fields.
        plan["estimated_coin_cost"] = 1
        plan["plan_hash"] = "model-invented-hash"
        return plan

    def test_deterministic_plan_is_bounded_complete_and_stable(self):
        first = build_deterministic_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
        )
        second = build_deterministic_execution_plan(
            script_draft=copy.deepcopy(self.script),
            locked_context=copy.deepcopy(self.locked_context),
            cost_fn=self.cost_fn,
        )

        self.assertEqual(first, second)
        self.assertGreaterEqual(first["total_duration_seconds"], 15)
        self.assertLessEqual(first["total_duration_seconds"], 40)
        self.assertEqual(first["segment_count"], len(first["segments"]))
        self.assertEqual(
            sum(row["duration_seconds"] for row in first["segments"]),
            first["total_duration_seconds"],
        )
        self.assertTrue(all(
            4 <= row["duration_seconds"] <= 15
            for row in first["segments"]
        ))
        self.assertEqual(
            "".join(row["dialogue"] for row in first["segments"]),
            self.full_dialogue,
        )
        self.assertEqual(first["segments"][0]["start_seconds"], 0)
        self.assertEqual(
            first["segments"][-1]["end_seconds"],
            first["total_duration_seconds"],
        )
        self.assertTrue(all(
            row["reference_strategy"] == "locked_assets"
            for row in first["segments"]
        ))
        self.assertEqual(
            first["estimated_coin_cost"], first["segment_count"] * 120
        )
        self.assertEqual(len(first["plan_hash"]), 64)

    def test_overlap_compilation_preserves_cross_visual_dialogue_relation(self):
        plan = build_deterministic_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
        )
        hook_segment = next(
            row for row in plan["segments"]
            if "hook" in row["dialogue_segment_ids"]
        )
        self.assertEqual(hook_segment["dialogue_segment_ids"], ["hook"])
        self.assertEqual(hook_segment["visual_beat_ids"], ["visual-1", "visual-2"])
        self.assertEqual(
            hook_segment["dialogue"],
            self.script["dialogue_segments"][0]["exact_text"],
        )

    def test_technical_segment_can_be_silent_without_inventing_dialogue(self):
        script = copy.deepcopy(self.script)
        script["dialogue_segments"] = [{
            "segment_id": "only",
            "exact_text": "先看看真实门店。",
            "start": 0,
            "end": 5,
        }]
        plan = build_deterministic_execution_plan(
            script_draft=script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
        )
        self.assertEqual(plan["segment_count"], 2)
        self.assertEqual(plan["segments"][1]["dialogue"], "")
        self.assertEqual(plan["segments"][1]["dialogue_segment_ids"], [])

    def test_short_script_stays_one_fifteen_second_segment(self):
        short = copy.deepcopy(self.script)
        short["schema_version"] = 1
        short["target_duration"] = 15
        short["dialogue_segments"] = [
            {"segment_id": "only", "exact_text": "今天想放松一下，可以来店里看看。"}
        ]
        short["visual_beats"] = [{"visual": "真实门店空间自然展示"}]
        result = build_deterministic_execution_plan(
            script_draft=short,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
        )
        self.assertEqual(result["total_duration_seconds"], 15)
        self.assertEqual(result["segment_count"], 1)
        self.assertEqual(result["segments"][0]["duration_seconds"], 15)

    def test_longer_script_uses_three_segments_and_overflow_is_rejected(self):
        long_script = copy.deepcopy(self.script)
        long_script["schema_version"] = 1
        long_script["target_duration"] = 40
        long_script["dialogue_segments"] = [
            {"segment_id": f"part_{index}", "exact_text": "舒" * 39 + "。"}
            for index in range(3)
        ]
        long_script["visual_beats"] = [
            {"visual": "真实门店空间"},
            {"visual": "自然服务细节"},
            {"visual": "门店氛围收尾"},
        ]
        result = build_deterministic_execution_plan(
            script_draft=long_script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
        )
        self.assertEqual(result["segment_count"], 3)
        self.assertTrue(all(
            row["dialogue"].endswith("。") for row in result["segments"]
        ))

        overflow = copy.deepcopy(self.script)
        overflow["dialogue_segments"] = [
            {"segment_id": "too_long", "exact_text": "长" * 200 + "。"}
        ]
        with self.assertRaises(GroupBuyDirectorError) as raised:
            build_deterministic_execution_plan(
                script_draft=overflow,
                locked_context=self.locked_context,
                cost_fn=self.cost_fn,
            )
        self.assertEqual(raised.exception.code, "dialogue_too_dense")

    def test_valid_ai_structure_is_used_but_cost_and_hash_are_system_owned(self):
        result = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=lambda payload: {
                "execution_plan": self.valid_ai_plan(payload)
            },
        )

        self.assertEqual(result["planner_source"], "ai")
        self.assertIsNone(result["planner_warning"])
        self.assertEqual(result["execution_plan"]["total_duration_seconds"], 30)
        self.assertEqual(
            result["execution_plan"]["estimated_coin_cost"],
            result["execution_plan"]["segment_count"] * 120,
        )
        self.assertNotEqual(
            result["execution_plan"]["plan_hash"], "model-invented-hash"
        )

    def test_ai_dialogue_change_or_bad_duration_falls_back_deterministically(self):
        def changed_dialogue(payload):
            plan = self.valid_ai_plan(payload)
            plan["segments"][1]["dialogue"] += "AI擅自新增一句。"
            return plan

        changed = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=changed_dialogue,
        )
        self.assertEqual(changed["planner_source"], "deterministic")
        self.assertEqual(
            changed["planner_warning"],
            "ai_plan_rejected:dialogue_coverage_invalid",
        )
        self.assertEqual(
            "".join(
                row["dialogue"]
                for row in changed["execution_plan"]["segments"]
            ),
            self.full_dialogue,
        )

        def bad_duration(payload):
            plan = self.valid_ai_plan(payload)
            plan["segments"][0]["duration_seconds"] = 16
            plan["segments"][1]["duration_seconds"] = 14
            return plan

        invalid_duration = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=bad_duration,
        )
        self.assertEqual(invalid_duration["planner_source"], "deterministic")
        self.assertEqual(
            invalid_duration["planner_warning"],
            "ai_plan_rejected:segment_duration_out_of_range",
        )

    def test_ai_cannot_change_confirmed_duration_or_visual_summary(self):
        def changed_duration(payload):
            plan = self.valid_ai_plan(payload)
            plan["total_duration_seconds"] = 31
            return plan

        duration_result = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=changed_duration,
        )
        self.assertEqual(duration_result["planner_source"], "deterministic")
        self.assertEqual(
            duration_result["planner_warning"],
            "ai_plan_rejected:confirmed_timeline_duration_conflict",
        )

        def changed_visual(payload):
            plan = self.valid_ai_plan(payload)
            plan["segments"][0]["visual_intent"] = "AI重新发明的画面"
            return plan

        visual_result = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=changed_visual,
        )
        self.assertEqual(visual_result["planner_source"], "deterministic")
        self.assertEqual(
            visual_result["planner_warning"],
            "ai_plan_rejected:visual_timeline_rewrite_invalid",
        )

    def test_ai_mid_sentence_cut_or_unavailable_tail_frame_falls_back(self):
        def mid_sentence(payload):
            plan = self.valid_ai_plan(payload)
            plan["segments"][0].update({
                "end_seconds": 5,
                "duration_seconds": 5,
            })
            plan["segments"][1].update({
                "start_seconds": 5,
                "duration_seconds": plan["segments"][1]["end_seconds"] - 5,
            })
            return plan

        invalid_boundary = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=mid_sentence,
        )
        self.assertEqual(invalid_boundary["planner_source"], "deterministic")
        self.assertEqual(
            invalid_boundary["planner_warning"],
            "ai_plan_rejected:segment_dialogue_boundary_invalid",
        )

        def unavailable_tail_frame(payload):
            plan = self.valid_ai_plan(payload)
            plan["segments"][1]["reference_strategy"] = (
                "locked_assets_plus_previous_end_frame"
            )
            return plan

        invalid_reference = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=unavailable_tail_frame,
        )
        self.assertEqual(invalid_reference["planner_source"], "deterministic")
        self.assertEqual(
            invalid_reference["planner_warning"],
            "ai_plan_rejected:reference_strategy_unsupported",
        )

    def test_ai_exception_falls_back_and_cost_failure_does_not_hide(self):
        def unavailable(_payload):
            raise TimeoutError("planner timeout")

        result = create_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
            ai_planner=unavailable,
        )
        self.assertEqual(result["planner_source"], "deterministic")
        self.assertEqual(result["planner_warning"], "ai_planner_failed")

        with self.assertRaises(GroupBuyDirectorError) as raised:
            create_execution_plan(
                script_draft=self.script,
                locked_context=self.locked_context,
                cost_fn=lambda _plan: -1,
                ai_planner=unavailable,
            )
        self.assertEqual(raised.exception.code, "cost_estimation_invalid")

    def test_persisted_plan_validation_detects_cost_hash_and_dialogue_tampering(self):
        plan = build_deterministic_execution_plan(
            script_draft=self.script,
            locked_context=self.locked_context,
            cost_fn=self.cost_fn,
        )
        self.assertEqual(
            validate_execution_plan(
                plan,
                script_draft=self.script,
                cost_fn=self.cost_fn,
            ),
            plan,
        )

        changed_cost = copy.deepcopy(plan)
        changed_cost["estimated_coin_cost"] += 1
        with self.assertRaises(GroupBuyDirectorError) as raised:
            validate_execution_plan(
                changed_cost,
                script_draft=self.script,
                cost_fn=self.cost_fn,
            )
        self.assertEqual(raised.exception.code, "estimated_cost_conflict")

        changed_hash = copy.deepcopy(plan)
        changed_hash["plan_hash"] = "0" * 64
        with self.assertRaises(GroupBuyDirectorError) as raised:
            validate_execution_plan(
                changed_hash,
                script_draft=self.script,
                cost_fn=self.cost_fn,
            )
        self.assertEqual(raised.exception.code, "plan_hash_conflict")

        changed_dialogue = copy.deepcopy(plan)
        changed_dialogue["segments"][0]["dialogue"] += "重复"
        with self.assertRaises(GroupBuyDirectorError) as raised:
            validate_execution_plan(
                changed_dialogue,
                script_draft=self.script,
                cost_fn=self.cost_fn,
            )
        self.assertEqual(raised.exception.code, "dialogue_coverage_invalid")

        unsupported_duration = copy.deepcopy(plan)
        unsupported_duration["total_duration_seconds"] = 41
        with self.assertRaises(GroupBuyDirectorError) as raised:
            validate_execution_plan(
                unsupported_duration,
                script_draft=self.script,
                cost_fn=self.cost_fn,
            )
        self.assertEqual(raised.exception.code, "total_duration_out_of_range")


class GroupBuyDirectorServiceTests(GroupBuyDirectorPureFunctionTests):
    def setUp(self):
        super().setUp()
        self.handoff = {
            "schema_version": 1,
            "source_type": "group_buy_workspace",
            "group_buy_mode": "ai_co_create",
            "session_id": 8,
            "user_id": 1,
            "store_id": 10,
            "offer_id": 20,
            "offer_version": 3,
            "facts_digest": digest(self.locked_context),
            "locked_context": copy.deepcopy(self.locked_context),
            "script_revision": 2,
            "script_revision_id": 22,
            "script_hash": digest(self.script),
            "script_draft": copy.deepcopy(self.script),
            "confirmed_at": "2026-08-14T08:00:00+00:00",
        }
        self.plans = []
        self.service = GroupBuyDirectorService(
            plans=self.plans,
            cost_fn=self.cost_fn,
            now_fn=lambda: "2026-08-14T09:00:00+00:00",
        )

    def test_handoff_requires_confirmation_owner_and_untampered_snapshots(self):
        result = director_input_from_handoff(self.handoff, user_id=1)
        self.assertEqual(result["session_id"], 8)
        self.assertEqual(result["script_hash"], digest(self.script))

        unconfirmed = copy.deepcopy(self.handoff)
        unconfirmed["confirmed_at"] = None
        with self.assertRaises(GroupBuyDirectorError) as raised:
            director_input_from_handoff(unconfirmed, user_id=1)
        self.assertEqual(raised.exception.code, "confirmed_handoff_required")

        with self.assertRaises(GroupBuyDirectorError) as raised:
            director_input_from_handoff(self.handoff, user_id=2)
        self.assertEqual(raised.exception.code, "handoff_not_owned")

        changed_script = copy.deepcopy(self.handoff)
        changed_script["script_draft"]["title"] = "确认后被替换"
        with self.assertRaises(GroupBuyDirectorError) as raised:
            director_input_from_handoff(changed_script, user_id=1)
        self.assertEqual(raised.exception.code, "confirmed_script_changed")

        changed_context = copy.deepcopy(self.handoff)
        changed_context["locked_context"]["offer"]["version"] = 4
        with self.assertRaises(GroupBuyDirectorError) as raised:
            director_input_from_handoff(changed_context, user_id=1)
        self.assertEqual(raised.exception.code, "confirmed_context_changed")

    def test_create_is_idempotent_detached_and_exposes_execution_contract(self):
        first = self.service.create_plan(
            user_id=1,
            request_id="director_create_001",
            handoff=self.handoff,
        )
        replay = self.service.create_plan(
            user_id=1,
            request_id="director_create_001",
            handoff=self.handoff,
        )

        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(self.plans), 1)
        self.assertEqual(first["director_plan"]["status"], "draft")
        self.assertEqual(first["director_plan"]["version"], 1)
        self.assertEqual(first["execution_plan"], first["director_plan"]["execution_plan"])
        self.assertNotIn("operations", first["director_plan"])
        self.assertNotIn("script_draft_snapshot", first["director_plan"])
        self.assertNotIn("locked_context_snapshot", first["director_plan"])

        first["execution_plan"]["rationale"] = "调用方修改"
        self.handoff["script_draft"]["title"] = "调用方修改"
        stored = self.service.get_plan(user_id=1, plan_id=1)
        self.assertNotEqual(stored["execution_plan"]["rationale"], "调用方修改")
        self.assertNotEqual(
            self.plans[0]["script_draft_snapshot"]["title"], "调用方修改"
        )

    def test_valid_ai_replan_uses_cas_then_confirm_is_idempotent_and_terminal(self):
        def planner(payload):
            return self.valid_ai_plan(
                payload,
                rationale=f"AI按要求调整：{payload['instruction'] or '自动规划'}",
            )

        self.service.ai_planner = planner
        created = self.service.create(
            user_id=1,
            request_id="director_create_002",
            handoff=self.handoff,
        )
        original_hash = created["execution_plan"]["plan_hash"]
        replanned = self.service.replan(
            user_id=1,
            plan_id=1,
            request_id="director_replan_001",
            expected_version=1,
            expected_plan_hash=original_hash,
            instruction="节奏再舒缓一些",
        )
        replay = self.service.replan(
            user_id=1,
            plan_id=1,
            request_id="director_replan_001",
            expected_version=1,
            expected_plan_hash=original_hash,
            instruction="节奏再舒缓一些",
        )
        self.assertEqual(replanned["director_plan"]["version"], 2)
        self.assertEqual(replanned["director_plan"]["planner_source"], "ai")
        self.assertNotEqual(replanned["execution_plan"]["plan_hash"], original_hash)
        self.assertTrue(replay["idempotent_replay"])

        with self.assertRaises(GroupBuyDirectorError) as raised:
            self.service.confirm(
                user_id=1,
                plan_id=1,
                request_id="director_confirm_stale",
                expected_version=1,
                expected_plan_hash=original_hash,
            )
        self.assertEqual(raised.exception.code, "director_plan_version_conflict")

        current_hash = replanned["execution_plan"]["plan_hash"]
        confirmed = self.service.confirm(
            user_id=1,
            plan_id=1,
            request_id="director_confirm_001",
            expected_version=2,
            expected_plan_hash=current_hash,
        )
        confirm_replay = self.service.confirm(
            user_id=1,
            plan_id=1,
            request_id="director_confirm_001",
            expected_version=2,
            expected_plan_hash=current_hash,
        )
        self.assertEqual(confirmed["director_plan"]["status"], "confirmed")
        self.assertEqual(confirmed["director_plan"]["version"], 3)
        self.assertTrue(confirm_replay["idempotent_replay"])

        with self.assertRaises(GroupBuyDirectorError) as raised:
            self.service.replan(
                user_id=1,
                plan_id=1,
                request_id="director_replan_after_confirm",
                expected_version=3,
                expected_plan_hash=current_hash,
                instruction="再改一次",
            )
        self.assertEqual(raised.exception.code, "director_plan_already_confirmed")

    def test_persist_failure_rolls_back_create(self):
        service = GroupBuyDirectorService(
            plans=[],
            cost_fn=self.cost_fn,
            persist=lambda _state: (_ for _ in ()).throw(RuntimeError("disk full")),
        )
        with self.assertRaises(GroupBuyDirectorError) as raised:
            service.create_plan(
                user_id=1,
                request_id="director_create_bad",
                handoff=self.handoff,
            )
        self.assertEqual(raised.exception.code, "persistence_failed")
        self.assertEqual(service.plans, [])


if __name__ == "__main__":
    unittest.main()
