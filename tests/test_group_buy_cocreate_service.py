import copy
import threading
import unittest

from services.group_buy_cocreate_service import (
    GroupBuyCocreateError,
    GroupBuyCocreateService,
    build_cocreate_locked_context,
    cocreate_facts_digest,
    deterministic_cocreate_generator,
    mark_interrupted_cocreate_chat_operations,
    normalize_cocreate_draft,
    _chat_failure,
)
from services.text_model_client import LLMCallError


class GroupBuyCocreateServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = {
            "id": 10,
            "user_id": 1,
            "name": "舒心推拿馆",
            "city": "杭州",
            "industry": "养生馆",
            "main_project": "肩颈推拿",
            "description": "社区到店服务门店",
        }
        self.offer = {
            "id": 20,
            "store_id": 10,
            "name": "60分钟肩颈推拿",
            "deal_price": "99元",
            "service_duration": "60分钟",
            "service_items": ["肩颈推拿"],
            "platforms": ["douyin"],
            "version": 3,
            "status": "active",
        }
        self.confirmation = {
            "schema_version": 1,
            "kind": "group_buy_workspace_confirmation",
            "status": "confirmed",
            "domain": "group_buy_lead_generation",
            "user_id": 1,
            "store": copy.deepcopy(self.store),
            "offer": copy.deepcopy(self.offer),
            "preset_context": {
                "store_id": 10,
                "offer_id": 20,
                "offer_version": 3,
            },
        }
        self.sessions = []
        self.messages = []
        self.revisions = []
        self.service = GroupBuyCocreateService(
            sessions=self.sessions,
            messages=self.messages,
            revisions=self.revisions,
            now_fn=lambda: "2026-08-12T08:00:00+00:00",
        )

    def create(self, request_id="create_session_001", **overrides):
        values = {
            "user_id": 1,
            "confirmation": copy.deepcopy(self.confirmation),
            "request_id": request_id,
            "expected_offer_version": 3,
            "expected_facts_digest": cocreate_facts_digest(
                self.store, self.offer
            ),
        }
        values.update(overrides)
        return self.service.create_session(**values)

    @staticmethod
    def forty_second_proposal(payload, *, speech_units=155, partition=True):
        draft = copy.deepcopy(payload["current_draft"])
        draft["title"] = "自然语速团购引流脚本"
        draft["target_duration"] = 40
        draft["visual_beats"] = [{
            "id": "visual-1",
            "title": "连续门店画面",
            "start": 0,
            "end": 40,
            "visual": "在真实门店空间连续呈现自然服务氛围",
            "action": "人物完成一个自然连续的介绍动作",
            "camera": "稳定中景缓慢推进",
            "reference_roles": ["person", "store_scene"],
        }]
        if partition:
            counts = [
                speech_units // 3 + (1 if index < speech_units % 3 else 0)
                for index in range(3)
            ]
            boundaries = ((0, 14), (14, 27), (27, 40))
            draft["dialogue_segments"] = [
                {
                    "segment_id": segment_id,
                    "exact_text": "真" * count + "，。！？；",
                    "start": start,
                    "end": end,
                }
                for segment_id, count, (start, end) in zip(
                    ("hook", "value", "cta"), counts, boundaries,
                    strict=True,
                )
            ]
        else:
            draft["dialogue_segments"] = [{
                "segment_id": "hook",
                "exact_text": "真" * speech_units,
                "start": 0,
                "end": 40,
            }]
        return {
            "response_type": "proposal",
            "reply": "我按40秒重新安排了完整画面与口播。",
            "change_summary": "调整自然语速与生成切点。",
            "proposal": draft,
        }

    @staticmethod
    def proposal_generator(payload):
        if payload["action"] == "initial_draft":
            return deterministic_cocreate_generator(payload)
        if payload["action"] == "discuss":
            return {"reply": "建议先强化开头，再保留自然到店邀请。"}
        draft = copy.deepcopy(payload["current_draft"])
        draft["dialogue_segments"][0]["exact_text"] = (
            "最近肩颈紧，可以先看看这项到店服务。"
        )
        draft["visual_brief"] = (
            "呈现真实服务氛围和自然人物动作；无字幕、无贴纸、无屏幕文字。"
        )
        return {
            "reply": "我给出一版更直接的建议，应用后才会替换正文。",
            "change_summary": "强化开头，保留自然邀请。",
            "proposal": draft,
        }

    def test_create_and_read_persist_three_domain_objects(self):
        result = self.create()

        self.assertEqual(result["session"]["state"], "active")
        self.assertEqual(result["session"]["current_revision"], 1)
        self.assertEqual(result["current_revision"]["status"], "applied")
        self.assertEqual(result["current_revision"]["source"], "initial_draft")
        self.assertEqual(result["messages"][0]["role"], "assistant")
        self.assertEqual(len(self.sessions), 1)
        self.assertEqual(len(self.messages), 1)
        self.assertEqual(len(self.revisions), 1)

        read = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(read["session"]["facts_digest"], result["session"]["facts_digest"])
        self.assertEqual(read["current_revision"]["draft_hash"], result["current_revision"]["draft_hash"])
        self.assertNotIn("operations", read["session"])
        self.assertNotIn("creation_run", result)
        self.assertNotIn("video_job", result)

    def test_list_unfinished_sessions_maps_statuses_and_is_read_only(self):
        for index in range(1, 8):
            self.create(f"unfinished_session_{index:03d}")

        handoff, working, pending, draft, cancelled, handed_off, with_run = (
            self.sessions
        )
        handoff.update({
            "state": "handoff_ready",
            "updated_at": "2026-08-12T08:07:00+00:00",
        })
        working.update({
            "pending_revision_id": 999,
            "updated_at": "2026-08-12T08:06:00+00:00",
        })
        working["operations"].append({
            "request_id": "unfinished_working_001",
            "action": "send_message",
            "status": "running",
            "attempt": 1,
            "max_attempts": 3,
            "status_message": "AI 正在更新脚本",
            "created_at": "2026-08-12T08:06:00+00:00",
        })
        pending.update({
            "pending_revision_id": 998,
            "updated_at": "2026-08-12T08:05:00+00:00",
        })
        draft["updated_at"] = "2026-08-12T08:04:00+00:00"
        cancelled.update({
            "state": "cancelled",
            "updated_at": "2026-08-12T08:10:00+00:00",
        })
        handed_off.update({
            "state": "handed_off",
            "updated_at": "2026-08-12T08:11:00+00:00",
        })
        with_run.update({
            "creation_run_id": 700,
            "updated_at": "2026-08-12T08:12:00+00:00",
        })
        outsider = copy.deepcopy(draft)
        outsider.update({
            "id": 800,
            "user_id": 2,
            "updated_at": "2026-08-12T08:13:00+00:00",
        })
        self.sessions.append(outsider)
        before = copy.deepcopy(self.sessions)

        result = self.service.list_unfinished_sessions(
            user_id=1,
            limit=20,
        )

        self.assertEqual(
            [item["id"] for item in result["items"]],
            [handoff["id"], working["id"], pending["id"], draft["id"]],
        )
        by_id = {item["id"]: item for item in result["items"]}
        self.assertEqual(
            by_id[handoff["id"]]["display_status"], "awaiting_materials"
        )
        self.assertEqual(
            by_id[handoff["id"]]["status_label"], "待选择参考素材"
        )
        self.assertEqual(
            by_id[handoff["id"]]["action_label"], "继续选择素材"
        )
        self.assertEqual(
            by_id[working["id"]]["display_status"], "ai_working"
        )
        self.assertEqual(
            by_id[working["id"]]["active_chat_operation"]["status"],
            "running",
        )
        self.assertEqual(
            by_id[pending["id"]]["display_status"], "pending_review"
        )
        self.assertEqual(by_id[draft["id"]]["display_status"], "draft")
        self.assertEqual(
            by_id[handoff["id"]]["resume_path"],
            f"/group-buy/ai/{handoff['id']}",
        )
        self.assertEqual(by_id[handoff["id"]]["store_name"], "舒心推拿馆")
        self.assertEqual(
            by_id[handoff["id"]]["offer_name"], "60分钟肩颈推拿"
        )
        self.assertIsNone(by_id[handoff["id"]]["creation_run_id"])
        self.assertEqual(self.sessions, before)

        limited = self.service.list_unfinished_sessions(user_id=1, limit=2)
        self.assertEqual(
            [item["id"] for item in limited["items"]],
            [handoff["id"], working["id"]],
        )
        excluded = self.service.list_unfinished_sessions(
            user_id=1,
            excluded_session_ids={handoff["id"]},
        )
        self.assertNotIn(
            handoff["id"], [item["id"] for item in excluded["items"]]
        )

    def test_list_unfinished_sessions_rejects_invalid_limit(self):
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.list_unfinished_sessions(user_id=1, limit="0")
        self.assertEqual(raised.exception.code, "session_limit_invalid")

    def test_dual_track_allows_dialogue_crossing_visuals_and_silent_gap(self):
        draft = {
            "schema_version": 2,
            "title": "双轨测试",
            "target_duration": 18,
            "visual_brief": "真实门店空间与自然服务过程。",
            "visual_beats": [
                {"id": "v1", "title": "环境", "start": 0, "end": 3,
                 "visual": "真实门店环境", "action": "镜头进入空间", "camera": "中景",
                 "reference_roles": ["store_scene"]},
                {"id": "v2", "title": "服务", "start": 3, "end": 10,
                 "visual": "自然服务过程", "action": "连续准备动作", "camera": "近景",
                 "reference_roles": ["store_scene"]},
                {"id": "v3", "title": "收尾", "start": 10, "end": 18,
                 "visual": "门店氛围收尾", "action": "稳定停留", "camera": "中景",
                 "reference_roles": ["store_scene"]},
            ],
            "dialogue_segments": [
                {"segment_id": "hook", "exact_text": "第一句口播跨过两个画面。", "start": 0, "end": 7},
                {"segment_id": "cta", "exact_text": "第二句从后面开始。", "start": 10, "end": 15},
            ],
            "asset_requirements": {},
        }
        normalized = normalize_cocreate_draft(
            draft,
            locked_context=build_cocreate_locked_context(self.store, self.offer),
        )

        first_dialogue = normalized["dialogue_segments"][0]
        overlapping_visuals = [
            row["id"] for row in normalized["visual_beats"]
            if row["start"] < first_dialogue["end"]
            and row["end"] > first_dialogue["start"]
        ]
        self.assertEqual(overlapping_visuals, ["v1", "v2"])
        self.assertEqual(normalized["dialogue_segments"][0]["end"], 7)
        self.assertEqual(normalized["dialogue_segments"][1]["start"], 10)

    def test_aliases_and_legacy_draft_upgrade_to_stable_v2_timeline(self):
        locked = build_cocreate_locked_context(self.store, self.offer)
        legacy = {
            "title": "旧稿",
            "total_duration": 18,
            "segments": [
                {"id": "a", "text": "先看看真实门店。"},
                {"id": "b", "text": "觉得合适再预约到店。"},
            ],
            "visual_brief": "真实门店空间自然推进。",
            "visual_beats": [
                {"beat_id": "old-a", "visual": "真实门店环境"},
                {"beat_id": "old-b", "visual": "自然服务细节"},
            ],
            "asset_requirements": {},
        }
        first = normalize_cocreate_draft(legacy, locked_context=locked)
        second = normalize_cocreate_draft(legacy, locked_context=locked)

        self.assertEqual(first, second)
        self.assertEqual(first["schema_version"], 2)
        self.assertEqual(first["target_duration"], 18)
        self.assertEqual(first["dialogue_segments"][0]["segment_id"], "a")
        self.assertIn("start", first["dialogue_segments"][0])
        self.assertEqual(first["visual_beats"][0]["id"], "old-a")
        self.assertEqual(first["visual_beats"][-1]["end"], 18)

    def test_invalid_same_track_overlap_and_visual_gap_are_rejected(self):
        created = self.create()
        draft = copy.deepcopy(created["current_revision"]["draft"])
        draft["dialogue_segments"][1]["start"] = (
            draft["dialogue_segments"][0]["end"] - 1
        )
        with self.assertRaises(GroupBuyCocreateError) as raised:
            normalize_cocreate_draft(
                draft,
                locked_context=build_cocreate_locked_context(self.store, self.offer),
            )
        self.assertEqual(raised.exception.code, "dialogue_timeline_overlap")

        draft = copy.deepcopy(created["current_revision"]["draft"])
        draft["visual_beats"][1]["start"] += 1
        with self.assertRaises(GroupBuyCocreateError) as raised:
            normalize_cocreate_draft(
                draft,
                locked_context=build_cocreate_locked_context(self.store, self.offer),
            )
        self.assertEqual(raised.exception.code, "visual_timeline_gap")

    def test_invalid_initial_timeline_falls_back_but_invalid_rewrite_is_rejected(self):
        def invalid_initial(payload):
            generated = deterministic_cocreate_generator(payload)
            draft = generated["draft"]
            draft["visual_beats"] = [
                {"id": "v1", "title": "一", "start": 0, "end": 10,
                 "visual": "真实门店", "action": "推进", "camera": "中景"},
                {"id": "v2", "title": "二", "start": 9, "end": 18,
                 "visual": "服务细节", "action": "停留", "camera": "近景"},
            ]
            return generated

        self.service.ai_generator = invalid_initial
        created = self.create()
        self.assertEqual(created["current_revision"]["draft"]["schema_version"], 2)
        self.assertEqual(created["current_revision"]["draft"]["visual_beats"][0]["start"], 0)
        applied_hash = created["current_revision"]["draft_hash"]

        def invalid_rewrite(payload):
            draft = copy.deepcopy(payload["current_draft"])
            draft["visual_beats"][1]["start"] = draft["visual_beats"][0]["end"] - 1
            return {"reply": "模型给出非法时间线", "proposal": draft}

        self.service.ai_generator = invalid_rewrite
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="invalid_timeline_rewrite_01",
                content="重新排一下时间",
                action="rewrite",
                base_revision=1,
                session_version=1,
            )
        self.assertEqual(raised.exception.code, "visual_timeline_overlap")
        live = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(live["current_revision"]["draft_hash"], applied_hash)
        self.assertIsNone(live["pending_revision"])

    def test_initial_transport_or_parse_failure_uses_safe_local_draft(self):
        failures = (TimeoutError("chat timeout"), ValueError("bad model json"))
        for index, failure in enumerate(failures, 1):
            with self.subTest(failure=type(failure).__name__):
                def broken_generator(_payload, error=failure):
                    raise error

                service = GroupBuyCocreateService(ai_generator=broken_generator)
                result = service.create_session(
                    user_id=1,
                    confirmation=copy.deepcopy(self.confirmation),
                    request_id=f"initial_model_failure_{index:02d}",
                    expected_offer_version=3,
                    expected_facts_digest=cocreate_facts_digest(
                        self.store, self.offer
                    ),
                )
                self.assertEqual(
                    result["current_revision"]["draft"]["schema_version"], 2
                )
                self.assertEqual(
                    result["current_revision"]["draft"]["target_duration"], 18
                )
                self.assertEqual(len(service.revisions), 1)

    def test_rewrite_transport_or_parse_failure_is_503_and_keeps_current(self):
        created = self.create()
        applied_hash = created["current_revision"]["draft_hash"]
        failures = (TimeoutError("chat timeout"), ValueError("bad model json"))

        for index, failure in enumerate(failures, 1):
            with self.subTest(failure=type(failure).__name__):
                def broken_generator(_payload, error=failure):
                    raise error

                self.service.ai_generator = broken_generator
                live = self.service.get_session(user_id=1, session_id=1)
                request_id = f"rewrite_model_failure_{index:02d}"
                with self.assertRaises(GroupBuyCocreateError) as raised:
                    self.service.send_message(
                        user_id=1,
                        session_id=1,
                        request_id=request_id,
                        content="请继续调整这版脚本",
                        action="rewrite",
                        base_revision=1,
                        session_version=live["session"]["session_version"],
                    )
                self.assertEqual(raised.exception.code, "ai_generation_failed")
                self.assertEqual(raised.exception.status, 503)
                after = self.service.get_session(user_id=1, session_id=1)
                self.assertEqual(
                    after["current_revision"]["draft_hash"], applied_hash
                )
                self.assertIsNone(after["pending_revision"])

                with self.assertRaises(GroupBuyCocreateError) as replayed:
                    self.service.send_message(
                        user_id=1,
                        session_id=1,
                        request_id=request_id,
                        content="请继续调整这版脚本",
                        action="rewrite",
                        base_revision=1,
                        session_version=after["session"]["session_version"],
                    )
                self.assertEqual(replayed.exception.code, "ai_generation_failed")
                self.assertEqual(replayed.exception.status, 503)

    def test_create_is_idempotent_and_does_not_duplicate_rows(self):
        first = self.create("same_create_request")
        replay = self.create("same_create_request")

        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(self.sessions), 1)
        self.assertEqual(len(self.messages), 1)
        self.assertEqual(len(self.revisions), 1)

    def test_create_rejects_cross_user_and_stale_confirmed_facts(self):
        foreign = copy.deepcopy(self.confirmation)
        foreign["user_id"] = 2
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.create(confirmation=foreign)
        self.assertEqual(raised.exception.code, "confirmation_not_owned")

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.create(expected_offer_version=2)
        self.assertEqual(raised.exception.code, "offer_version_conflict")

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.create(expected_facts_digest="0" * 64)
        self.assertEqual(raised.exception.code, "facts_digest_conflict")
        self.assertEqual(self.sessions, [])

    def test_send_message_creates_pending_proposal_without_changing_current(self):
        self.service.ai_generator = self.proposal_generator
        created = self.create()
        current_id = created["current_revision"]["id"]

        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="rewrite_message_001",
            content="开头更直接一点",
            action="rewrite",
            base_revision=1,
            session_version=1,
        )

        self.assertEqual(result["current_revision"]["id"], current_id)
        self.assertEqual(result["current_revision"]["status"], "applied")
        self.assertEqual(result["pending_revision"]["status"], "pending")
        self.assertEqual(result["proposal"]["source"], "ai_proposal")
        self.assertEqual(result["assistant_message"]["kind"], "proposal")
        self.assertEqual(result["session"]["current_revision"], 1)

    def test_duration_above_limit_returns_local_clarification_without_generator(self):
        variants = (
            "调整到45s",
            "调整到45秒",
            "调整到45 秒",
            "45秒左右",
        )
        for index, content in enumerate(variants, 1):
            with self.subTest(content=content):
                generator_calls = []

                def generator(payload):
                    if payload["action"] == "initial_draft":
                        return deterministic_cocreate_generator(payload)
                    generator_calls.append(copy.deepcopy(payload))
                    raise AssertionError("unsupported duration must stay local")

                service = GroupBuyCocreateService(ai_generator=generator)
                created = service.create_session(
                    user_id=1,
                    confirmation=copy.deepcopy(self.confirmation),
                    request_id=f"duration_create_{index:02d}",
                )
                current_id = created["current_revision"]["id"]
                current_hash = created["current_revision"]["draft_hash"]

                result = service.send_message(
                    user_id=1,
                    session_id=1,
                    request_id=f"duration_limit_{index:02d}",
                    client_message_id=f"duration_client_{index:02d}",
                    content=content,
                    action="auto",
                    base_revision=1,
                    session_version=1,
                )

                self.assertEqual(generator_calls, [])
                self.assertEqual(result["response_type"], "clarification")
                self.assertEqual(
                    result["assistant_message"]["content"],
                    "目前成片最多支持40秒，只能按40秒以内制作。要按40秒调整吗？",
                )
                self.assertEqual(
                    result["assistant_message"]["kind"], "clarification"
                )
                self.assertFalse(result["stale"])
                self.assertIsNone(result["proposal"])
                self.assertIsNone(result["pending_revision"])
                self.assertEqual(result["current_revision"]["id"], current_id)
                self.assertEqual(
                    result["current_revision"]["draft_hash"], current_hash
                )
                self.assertEqual(result["session"]["current_revision"], 1)
                self.assertEqual(result["session"]["session_version"], 3)
                self.assertEqual(len(service.revisions), 1)
                self.assertEqual(
                    [row["role"] for row in result["messages"]],
                    ["assistant", "user", "assistant"],
                )
                operation = service.sessions[0]["operations"][-1]
                self.assertEqual(operation["status"], "succeeded")

                replay = service.send_message(
                    user_id=1,
                    session_id=1,
                    request_id=f"duration_limit_{index:02d}",
                    client_message_id=f"duration_client_{index:02d}",
                    content=content,
                    action="auto",
                    base_revision=1,
                    session_version=1,
                )
                self.assertTrue(replay["idempotent_replay"])
                self.assertEqual(len(service.messages), 3)
                self.assertEqual(generator_calls, [])

    def test_duration_limit_reply_preserves_an_existing_pending_proposal(self):
        self.service.ai_generator = self.proposal_generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_before_duration_limit",
            content="先把开头改直接一点",
            action="rewrite",
            base_revision=1,
            session_version=1,
        )
        pending_id = proposed["pending_revision"]["id"]
        current_id = proposed["current_revision"]["id"]
        generator_calls = []

        def unexpected_generator(payload):
            generator_calls.append(copy.deepcopy(payload))
            raise AssertionError("unsupported duration must stay local")

        self.service.ai_generator = unexpected_generator
        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="duration_with_pending_reply",
            content="那就调整到45秒吧",
            action="auto",
            base_revision=1,
            session_version=proposed["session"]["session_version"],
        )

        self.assertEqual(generator_calls, [])
        self.assertEqual(result["response_type"], "clarification")
        self.assertIsNone(result["proposal"])
        self.assertEqual(result["pending_revision"]["id"], pending_id)
        self.assertEqual(result["pending_revision"]["status"], "pending")
        self.assertEqual(result["current_revision"]["id"], current_id)
        self.assertEqual(len(self.revisions), 2)

    @staticmethod
    def _duration_proposal(payload, *, expand_dialogue=False):
        draft = copy.deepcopy(payload["current_draft"])
        draft["target_duration"] = 40
        boundaries = ((0, 8), (8, 20), (20, 30), (30, 40))
        for beat, (start, end) in zip(
            draft["visual_beats"], boundaries, strict=True,
        ):
            beat["start"] = start
            beat["end"] = end
        if expand_dialogue:
            rows = draft["dialogue_segments"]
            rows[0].update({
                "exact_text": (
                    "想找一项靠谱的到店服务，可以先看看舒心推拿馆，"
                    "先了解清楚再决定。"
                ),
                "start": 0,
                "end": 12,
            })
            rows[1].update({
                "exact_text": (
                    "这次是60分钟肩颈推拿，具体内容以团购详情为准，"
                    "到店前也可以先看看页面说明。"
                ),
                "start": 14,
                "end": 27,
            })
            rows[2].update({
                "exact_text": "觉得适合自己，再按页面说明预约到店。",
                "start": 29,
                "end": 38,
            })
        return {
            "response_type": "proposal",
            "reply": "我按新的时长整理了一版完整建议。",
            "change_summary": "将成片调整到40秒。",
            "proposal": draft,
        }

    def test_contextual_duration_extension_rejects_visual_only_model_output(self):
        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            return self._duration_proposal(payload, expand_dialogue=False)

        self.service.ai_generator = generator
        created = self.create("duration_quality_create_01")
        current_id = created["current_revision"]["id"]
        current_hash = created["current_revision"]["draft_hash"]
        clarified = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="duration_quality_ask_01",
            content="时间太短了，帮我扩张到45s左右吧，你自己看看脚本怎么加",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        self.assertEqual(clarified["response_type"], "clarification")

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="duration_quality_confirm_01",
                content="ok",
                action="auto",
                base_revision=1,
                session_version=clarified["session"]["session_version"],
            )
        self.assertEqual(
            raised.exception.code, "ai_duration_extension_incomplete"
        )
        self.assertEqual(raised.exception.status, 503)
        self.assertTrue(raised.exception.details["dialogue_unchanged"])
        self.assertEqual(raised.exception.details["proposal_duration"], 40)
        self.assertEqual(raised.exception.details["last_dialogue_end"], 16)

        live = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(live["current_revision"]["id"], current_id)
        self.assertEqual(live["current_revision"]["draft_hash"], current_hash)
        self.assertIsNone(live["pending_revision"])
        self.assertEqual(len(self.revisions), 1)
        self.assertEqual(
            [row["role"] for row in self.messages],
            ["assistant", "user", "assistant", "user"],
        )
        operation = self.sessions[0]["operations"][-1]
        self.assertEqual(operation["status"], "failed")
        self.assertEqual(
            operation["failure"]["code"],
            "ai_duration_extension_incomplete",
        )
        self.assertEqual(operation["failure"]["status"], 503)
        self.assertEqual(
            operation["failure"]["message"], str(raised.exception)
        )

        with self.assertRaises(GroupBuyCocreateError) as replayed:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="duration_quality_confirm_01",
                content="ok",
                action="auto",
                base_revision=1,
                session_version=live["session"]["session_version"],
            )
        self.assertEqual(
            replayed.exception.code, "ai_duration_extension_incomplete"
        )
        self.assertEqual(len(self.messages), 4)

    def test_duration_extension_accepts_expanded_dialogue_near_new_ending(self):
        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            return self._duration_proposal(payload, expand_dialogue=True)

        self.service.ai_generator = generator
        self.create("duration_quality_good_create")
        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="duration_quality_good_01",
            content="把视频从18秒延长到40秒，口播也一起扩写完整",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        proposal = result["pending_revision"]["draft"]
        self.assertEqual(proposal["target_duration"], 40)
        self.assertEqual(proposal["dialogue_segments"][-1]["end"], 38)
        self.assertEqual(result["response_type"], "proposal")

    def test_duration_extension_rejects_changed_dialogue_ending_too_early(self):
        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            result = self._duration_proposal(payload, expand_dialogue=True)
            result["proposal"]["dialogue_segments"][-1]["end"] = 32
            return result

        self.service.ai_generator = generator
        self.create("duration_quality_early_create")
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="duration_quality_early_01",
                content="把视频从18秒延长到40秒，口播也一起扩写完整",
                action="auto",
                base_revision=1,
                session_version=1,
            )

        self.assertEqual(
            raised.exception.code, "ai_duration_extension_incomplete"
        )
        self.assertFalse(raised.exception.details["dialogue_unchanged"])
        self.assertEqual(raised.exception.details["last_dialogue_end"], 32)
        self.assertEqual(raised.exception.details["trailing_silence"], 8)
        self.assertEqual(raised.exception.details["allowed_trailing_silence"], 5)
        live = self.service.get_session(user_id=1, session_id=1)
        self.assertIsNone(live["pending_revision"])
        self.assertEqual(len(self.revisions), 1)

    def test_explicit_visual_only_extension_can_keep_original_dialogue(self):
        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            return self._duration_proposal(payload, expand_dialogue=False)

        self.service.ai_generator = generator
        created = self.create("duration_visual_only_create")
        original_dialogue = copy.deepcopy(
            created["current_revision"]["draft"]["dialogue_segments"]
        )
        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="duration_visual_only_01",
            content="只延长画面到40秒，口播保持不变，后面可以留白",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        proposal = result["pending_revision"]["draft"]
        self.assertEqual(proposal["target_duration"], 40)
        self.assertEqual(proposal["dialogue_segments"], original_dialogue)
        self.assertEqual(proposal["dialogue_segments"][-1]["end"], 16)

    def test_unitless_duration_above_limit_requires_current_duration_question(self):
        generator_calls = []
        fail_next = {"value": False}

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            generator_calls.append(copy.deepcopy(payload))
            if fail_next["value"]:
                raise TimeoutError("provider timeout")
            return {
                "response_type": "clarification",
                "reply": "请问您是想把视频时长调整到多少秒呢？",
            }

        service = GroupBuyCocreateService(ai_generator=generator)
        service.create_session(
            user_id=1,
            confirmation=copy.deepcopy(self.confirmation),
            request_id="duration_context_create",
        )
        asked = service.send_message(
            user_id=1,
            session_id=1,
            request_id="duration_context_ask",
            content="我想把视频做长一点",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        fail_next["value"] = True
        with self.assertRaises(GroupBuyCocreateError):
            service.send_message(
                user_id=1,
                session_id=1,
                request_id="duration_context_failed",
                content="我再想一下",
                action="auto",
                base_revision=1,
                session_version=asked["session"]["session_version"],
            )
        live = service.get_session(user_id=1, session_id=1)
        result = service.send_message(
            user_id=1,
            session_id=1,
            request_id="duration_context_reply",
            content="45左右吧",
            action="auto",
            base_revision=1,
            session_version=live["session"]["session_version"],
        )

        self.assertEqual(len(generator_calls), 2)
        self.assertEqual(result["response_type"], "clarification")
        self.assertEqual(
            result["assistant_message"]["content"],
            "目前成片最多支持40秒，只能按40秒以内制作。要按40秒调整吗？",
        )
        self.assertIsNone(result["proposal"])
        self.assertEqual(len(service.revisions), 1)

    def test_non_duration_numbers_continue_to_the_generator(self):
        generator_calls = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            generator_calls.append(copy.deepcopy(payload))
            return {
                "response_type": "discussion",
                "reply": "我会继续按已确认的团购资料来讨论。",
            }

        service = GroupBuyCocreateService(ai_generator=generator)
        service.create_session(
            user_id=1,
            confirmation=copy.deepcopy(self.confirmation),
            request_id="number_passthrough_create",
        )
        result = service.send_message(
            user_id=1,
            session_id=1,
            request_id="number_passthrough_reply",
            content="套餐价格是128元，服务60分钟",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        unitless_without_question = service.send_message(
            user_id=1,
            session_id=1,
            request_id="unitless_passthrough_reply",
            content="45左右吧",
            action="auto",
            base_revision=1,
            session_version=result["session"]["session_version"],
        )
        ordinal_timeline_position = service.send_message(
            user_id=1,
            session_id=1,
            request_id="ordinal_second_passthrough",
            content="第45秒画面改成门头",
            action="auto",
            base_revision=1,
            session_version=unitless_without_question["session"]["session_version"],
        )
        minutes_not_seconds = service.send_message(
            user_id=1,
            session_id=1,
            request_id="minutes_passthrough_reply",
            content="套餐服务是45分钟",
            action="auto",
            base_revision=1,
            session_version=ordinal_timeline_position["session"]["session_version"],
        )
        supported_boundary = service.send_message(
            user_id=1,
            session_id=1,
            request_id="duration_boundary_reply",
            content="调整到40秒",
            action="auto",
            base_revision=1,
            session_version=minutes_not_seconds["session"]["session_version"],
        )

        self.assertEqual(len(generator_calls), 5)
        self.assertEqual(result["response_type"], "discussion")
        self.assertEqual(
            unitless_without_question["response_type"], "discussion"
        )
        self.assertEqual(
            ordinal_timeline_position["response_type"], "discussion"
        )
        self.assertEqual(minutes_not_seconds["response_type"], "discussion")
        self.assertEqual(supported_boundary["response_type"], "discussion")
        self.assertEqual(
            result["assistant_message"]["content"],
            "我会继续按已确认的团购资料来讨论。",
        )
        self.assertIsNone(result["pending_revision"])

    def test_client_message_id_prevents_duplicate_user_turn(self):
        self.service.ai_generator = self.proposal_generator
        self.create()
        self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="client_dedupe_request_01",
            client_message_id="client_message_same_01",
            content="开头更直接一点",
            base_revision=1,
            session_version=1,
        )
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="client_dedupe_request_02",
                client_message_id="client_message_same_01",
                content="再发一次同样消息",
                base_revision=1,
                session_version=3,
            )
        self.assertEqual(
            raised.exception.code, "client_message_id_conflict"
        )
        user_turns = [
            row for row in self.messages if row.get("role") == "user"
        ]
        self.assertEqual(len(user_turns), 1)

    def test_discussion_message_never_creates_a_script_proposal(self):
        self.service.ai_generator = self.proposal_generator
        self.create()

        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="discuss_message_001",
            content="你觉得现在最该改哪里",
            action="discuss",
            base_revision=1,
            session_version=1,
        )

        self.assertIsNone(result["proposal"])
        self.assertIsNone(result["pending_revision"])
        self.assertEqual(result["assistant_message"]["kind"], "discussion")
        self.assertEqual(len(self.revisions), 1)

    def test_discussion_ignores_generator_proposal_and_history_is_paginated(self):
        def over_eager_generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            return {
                "reply": "我们先只讨论方向。",
                "proposal": copy.deepcopy(payload["current_draft"]),
            }

        self.service.ai_generator = over_eager_generator
        self.create()
        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="discussion_no_proposal",
            content="先讨论，不要改稿",
            action="discuss",
            base_revision=1,
            session_version=1,
        )

        self.assertIsNone(result["proposal"])
        first_page = self.service.list_messages(
            user_id=1, session_id=1, limit=2
        )
        self.assertEqual(len(first_page["messages"]), 2)
        self.assertTrue(first_page["has_more"])
        next_page = self.service.list_messages(
            user_id=1,
            session_id=1,
            after_id=first_page["next_cursor"],
            limit=2,
        )
        self.assertEqual(len(next_page["messages"]), 1)
        self.assertFalse(next_page["has_more"])
        revisions = self.service.list_revisions(user_id=1, session_id=1)
        self.assertEqual(len(revisions["revisions"]), 1)
        read = self.service.get_revision(
            user_id=1, session_id=1, revision_id=1
        )
        self.assertEqual(read["revision"]["source"], "initial_draft")

        for index in range(60):
            self.messages.append({
                "id": self.service._next_id(self.messages),
                "session_id": 1,
                "user_id": 1,
                "request_id": f"history_fill_{index:02d}",
                "role": "assistant",
                "kind": "discussion",
                "content": f"历史回复 {index + 1}",
                "created_at": "2026-08-20T10:00:00+00:00",
            })
        latest = self.service.list_messages(
            user_id=1,
            session_id=1,
            limit=50,
            latest=True,
        )
        self.assertEqual(len(latest["messages"]), 50)
        self.assertEqual(latest["messages"][-1]["content"], "历史回复 60")
        self.assertTrue(latest["has_older"])
        self.assertFalse(latest["has_more"])
        older = self.service.list_messages(
            user_id=1,
            session_id=1,
            before_id=latest["previous_cursor"],
            limit=50,
        )
        self.assertEqual(older["messages"][-1]["id"] + 1,
                         latest["messages"][0]["id"])

    def test_auto_turn_persists_discussion_and_clarification_without_revision(self):
        response_types = ("discussion", "clarification")
        for index, response_type in enumerate(response_types, 1):
            with self.subTest(response_type=response_type):
                service = GroupBuyCocreateService(
                    ai_generator=lambda payload, kind=response_type: (
                        deterministic_cocreate_generator(payload)
                        if payload["action"] == "initial_draft"
                        else {
                            "response_type": kind,
                            "reply": "先回答问题，再决定是否改稿。",
                        }
                    )
                )
                service.create_session(
                    user_id=1,
                    confirmation=copy.deepcopy(self.confirmation),
                    request_id=f"auto_type_create_{index:02d}",
                )
                result = service.send_message(
                    user_id=1,
                    session_id=1,
                    request_id=f"auto_type_message_{index:02d}",
                    content="你觉得现在这版怎么样",
                    action="auto",
                    base_revision=1,
                    session_version=1,
                )

                self.assertEqual(result["response_type"], response_type)
                self.assertEqual(
                    result["assistant_message"]["kind"], response_type
                )
                self.assertIsNone(result["proposal"])
                self.assertIsNone(result["pending_revision"])
                self.assertEqual(len(service.revisions), 1)

    def test_auto_proposal_creates_pending_and_receives_existing_pending_context(self):
        captured = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            captured.append(copy.deepcopy(payload))
            if len(captured) == 1:
                draft = copy.deepcopy(payload["current_draft"])
                draft["dialogue_segments"][0]["exact_text"] = (
                    "肩颈紧的时候，可以先看看这项到店服务。"
                )
                return {
                    "response_type": "proposal",
                    "reply": "我整理了一份完整建议。",
                    "change_summary": "调整开头。",
                    "proposal": draft,
                }
            return {
                "response_type": "discussion",
                "reply": "上一版还在待同步，我们可以继续比较。",
            }

        self.service.ai_generator = generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="auto_pending_first_01",
            content="把开头改直接一点",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        discussed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="auto_pending_second_01",
            content="这版和原稿差在哪里",
            action="auto",
            base_revision=1,
            session_version=3,
        )

        self.assertEqual(proposed["response_type"], "proposal")
        self.assertEqual(discussed["response_type"], "discussion")
        self.assertEqual(proposed["operation"]["response_type"], "proposal")
        self.assertEqual(
            proposed["operation"]["proposal_revision_id"],
            proposed["pending_revision"]["id"],
        )
        self.assertEqual(
            proposed["operation"]["assistant_message_id"],
            proposed["assistant_message"]["id"],
        )
        self.assertFalse(proposed["operation"]["stale"])
        self.assertEqual(
            discussed["operation"]["response_type"], "discussion"
        )
        self.assertIsNone(
            discussed["operation"]["proposal_revision_id"]
        )
        self.assertEqual(
            discussed["operation"]["assistant_message_id"],
            discussed["assistant_message"]["id"],
        )
        self.assertEqual(
            discussed["pending_revision"]["id"],
            proposed["pending_revision"]["id"],
        )
        self.assertEqual(
            captured[1]["pending_draft"]["dialogue_segments"][0]["exact_text"],
            "肩颈紧的时候，可以先看看这项到店服务。",
        )
        self.assertLessEqual(len(captured[1]["history"]), 8)
        self.assertEqual(captured[1]["history"][-1]["content"], "这版和原稿差在哪里")

    def test_auto_failure_keeps_existing_current_and_pending(self):
        self.service.ai_generator = self.proposal_generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_before_auto_failure",
            content="先给一版建议",
            base_revision=1,
            session_version=1,
        )
        current_id = proposed["current_revision"]["id"]
        pending_id = proposed["pending_revision"]["id"]
        self.service.ai_generator = lambda _payload: (_ for _ in ()).throw(
            TimeoutError("provider timeout")
        )

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="auto_failure_with_pending",
                content="继续聊聊这个开头",
                action="auto",
                base_revision=1,
                session_version=3,
            )

        self.assertEqual(raised.exception.code, "ai_generation_failed")
        self.assertEqual(raised.exception.status, 503)
        live = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(live["current_revision"]["id"], current_id)
        self.assertEqual(live["pending_revision"]["id"], pending_id)

    def test_offline_generator_never_fakes_a_later_chat_turn(self):
        self.create()
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="offline_auto_chat_01",
                content="你觉得这版怎么样",
                action="auto",
                base_revision=1,
                session_version=1,
            )
        self.assertEqual(raised.exception.code, "ai_model_unavailable")
        self.assertEqual(raised.exception.status, 503)
        live = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(live["session"]["current_revision"], 1)
        self.assertIsNone(live["pending_revision"])

    def test_apply_requires_explicit_action_and_cas_then_is_idempotent(self):
        self.service.ai_generator = self.proposal_generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="rewrite_for_apply_01",
            content="开头更直接一点",
            base_revision=1,
            session_version=1,
        )
        pending_id = proposed["pending_revision"]["id"]

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.apply_proposal(
                user_id=1,
                session_id=1,
                request_id="apply_proposal_bad",
                revision_id=pending_id,
                base_revision=1,
                session_version=2,
            )
        self.assertEqual(raised.exception.code, "session_version_conflict")

        applied = self.service.apply_proposal(
            user_id=1,
            session_id=1,
            request_id="apply_proposal_ok_01",
            revision_id=pending_id,
            base_revision=1,
            session_version=3,
            sections=[],
        )
        replay = self.service.apply_proposal(
            user_id=1,
            session_id=1,
            request_id="apply_proposal_ok_01",
            revision_id=pending_id,
            base_revision=1,
            session_version=3,
        )

        self.assertEqual(applied["current_revision"]["id"], pending_id)
        self.assertEqual(applied["current_revision"]["status"], "applied")
        self.assertEqual(
            applied["applied_sections"], ["dialogue", "visual", "meta"]
        )
        self.assertIsNone(applied["pending_revision"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(self.revisions), 2)

    def test_partial_apply_merges_selected_group_into_new_applied_revision(self):
        self.service.ai_generator = self.proposal_generator
        created = self.create()
        current_draft = created["current_revision"]["draft"]
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="partial_apply_proposal_01",
            content="开头和画面都调整一下",
            base_revision=1,
            session_version=1,
        )
        source_pending_id = proposed["pending_revision"]["id"]

        applied = self.service.apply_proposal(
            user_id=1,
            session_id=1,
            request_id="partial_apply_dialogue_01",
            revision_id=source_pending_id,
            base_revision=1,
            session_version=3,
            sections=["dialogue"],
        )
        replay = self.service.apply_proposal(
            user_id=1,
            session_id=1,
            request_id="partial_apply_dialogue_01",
            revision_id=source_pending_id,
            base_revision=1,
            session_version=3,
            sections=["dialogue"],
        )

        self.assertEqual(applied["applied_sections"], ["dialogue"])
        self.assertEqual(
            applied["current_revision"]["source"],
            "ai_proposal_partial_apply",
        )
        self.assertNotEqual(applied["current_revision"]["id"], source_pending_id)
        self.assertEqual(
            applied["current_revision"]["draft"]["dialogue_segments"],
            proposed["pending_revision"]["draft"]["dialogue_segments"],
        )
        self.assertEqual(
            applied["current_revision"]["draft"]["visual_brief"],
            current_draft["visual_brief"],
        )
        self.assertIsNone(applied["pending_revision"])
        source = next(row for row in self.revisions if row["id"] == source_pending_id)
        self.assertEqual(source["status"], "superseded")
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(self.revisions), 3)

    def test_partial_track_requiring_new_duration_must_include_meta(self):
        def longer_generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            draft = copy.deepcopy(payload["current_draft"])
            draft["title"] = "更长的建议稿"
            draft["target_duration"] = 20
            draft["visual_beats"][-1]["end"] = 20
            return {
                "response_type": "proposal",
                "reply": "我把收尾画面延长了。",
                "change_summary": "画面延长到新总时长。",
                "proposal": draft,
            }

        self.service.ai_generator = longer_generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="longer_visual_proposal_01",
            content="把收尾画面延长一点",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        before = copy.deepcopy(self.revisions)

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.apply_proposal(
                user_id=1,
                session_id=1,
                request_id="longer_visual_partial_bad",
                revision_id=proposed["pending_revision"]["id"],
                base_revision=1,
                session_version=3,
                sections=["visual"],
            )

        self.assertEqual(raised.exception.code, "partial_apply_requires_meta")
        self.assertEqual(raised.exception.status, 422)
        self.assertEqual(self.revisions, before)
        live = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(
            live["pending_revision"]["id"],
            proposed["pending_revision"]["id"],
        )

    def test_apply_with_confirmation_short_phrase_persists_real_chat_messages(self):
        self.service.ai_generator = self.proposal_generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="confirm_phrase_proposal_01",
            content="开头更直接一点",
            base_revision=1,
            session_version=1,
        )
        applied = self.service.apply_proposal(
            user_id=1,
            session_id=1,
            request_id="confirm_phrase_apply_01",
            revision_id=proposed["pending_revision"]["id"],
            base_revision=1,
            session_version=3,
            confirmation_message="好，就这样",
            client_message_id="confirm_phrase_client_01",
        )
        replay = self.service.apply_proposal(
            user_id=1,
            session_id=1,
            request_id="confirm_phrase_apply_01",
            revision_id=proposed["pending_revision"]["id"],
            base_revision=1,
            session_version=3,
            confirmation_message="好，就这样",
            client_message_id="confirm_phrase_client_01",
        )

        self.assertEqual(
            applied["confirmation_user_message"]["kind"], "confirmation"
        )
        self.assertEqual(
            applied["confirmation_user_message"]["content"], "好，就这样"
        )
        self.assertEqual(applied["assistant_message"]["kind"], "sync_confirmation")
        self.assertEqual(applied["assistant_message"]["content"], "已同步到左侧")
        listed = self.service.list_messages(user_id=1, session_id=1, limit=20)
        self.assertEqual(
            [row["kind"] for row in listed["messages"][-2:]],
            ["confirmation", "sync_confirmation"],
        )
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len([
            row for row in self.messages
            if row.get("client_message_id") == "confirm_phrase_client_01"
        ]), 1)

    def test_confirmation_whitelist_matches_frontend_after_punctuation_normalization(self):
        accepted = (
            "按 这个，改！",
            "就按（这个）改。",
            "全 部 应 用！",
        )
        for index, phrase in enumerate(accepted, 1):
            with self.subTest(phrase=phrase):
                service = GroupBuyCocreateService(
                    ai_generator=self.proposal_generator
                )
                service.create_session(
                    user_id=1,
                    confirmation=copy.deepcopy(self.confirmation),
                    request_id=f"normalized_confirm_create_{index:02d}",
                )
                proposed = service.send_message(
                    user_id=1,
                    session_id=1,
                    request_id=f"normalized_confirm_proposal_{index:02d}",
                    content="把开头改直接一点",
                    base_revision=1,
                    session_version=1,
                )
                applied = service.apply_proposal(
                    user_id=1,
                    session_id=1,
                    request_id=f"normalized_confirm_apply_{index:02d}",
                    revision_id=proposed["pending_revision"]["id"],
                    base_revision=1,
                    session_version=3,
                    confirmation_message=phrase,
                    client_message_id=f"normalized_confirm_client_{index:02d}",
                )
                self.assertEqual(
                    applied["confirmation_user_message"]["content"],
                    phrase.strip(),
                )
                self.assertEqual(
                    applied["assistant_message"]["content"],
                    "已同步到左侧",
                )

    def test_confirmation_whitelist_rejects_containing_or_negated_phrases(self):
        self.service.ai_generator = self.proposal_generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="strict_confirmation_proposal",
            content="先给一版建议",
            base_revision=1,
            session_version=1,
        )
        pending_id = proposed["pending_revision"]["id"]

        for index, phrase in enumerate((
            "好，就这样，顺便把价格改成88元",
            "先别全部应用",
            "按这个改吗？",
            "不按这个改",
        ), 1):
            with self.subTest(phrase=phrase):
                with self.assertRaises(GroupBuyCocreateError) as raised:
                    self.service.apply_proposal(
                        user_id=1,
                        session_id=1,
                        request_id=f"strict_confirmation_reject_{index:02d}",
                        revision_id=pending_id,
                        base_revision=1,
                        session_version=3,
                        confirmation_message=phrase,
                    )
                self.assertEqual(
                    raised.exception.code, "confirmation_message_invalid"
                )
                live = self.service.get_session(user_id=1, session_id=1)
                self.assertEqual(live["pending_revision"]["id"], pending_id)
                self.assertEqual(live["session"]["current_revision"], 1)

    def test_apply_rejects_non_confirmation_text_and_invalid_sections_atomically(self):
        self.service.ai_generator = self.proposal_generator
        self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="invalid_apply_input_proposal",
            content="先给一版建议",
            base_revision=1,
            session_version=1,
        )
        pending_id = proposed["pending_revision"]["id"]
        for request_id, kwargs, expected_code in (
            (
                "invalid_confirmation_apply",
                {"confirmation_message": "我再想想，也许就这样"},
                "confirmation_message_invalid",
            ),
            (
                "invalid_sections_apply",
                {"sections": ["dialogue", "unknown"]},
                "apply_sections_invalid",
            ),
        ):
            with self.subTest(expected_code=expected_code):
                with self.assertRaises(GroupBuyCocreateError) as raised:
                    self.service.apply_proposal(
                        user_id=1,
                        session_id=1,
                        request_id=request_id,
                        revision_id=pending_id,
                        base_revision=1,
                        session_version=3,
                        **kwargs,
                    )
                self.assertEqual(raised.exception.code, expected_code)
                live = self.service.get_session(user_id=1, session_id=1)
                self.assertEqual(live["pending_revision"]["id"], pending_id)
                self.assertEqual(live["session"]["current_revision"], 1)

    def test_manual_save_creates_applied_version_and_supersedes_pending(self):
        self.service.ai_generator = self.proposal_generator
        created = self.create()
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="rewrite_before_manual",
            content="先给一个修改方向",
            base_revision=1,
            session_version=1,
        )
        manual = copy.deepcopy(created["current_revision"]["draft"])
        manual["dialogue_segments"][2]["exact_text"] = (
            "如果正合适，可以按页面说明预约到店。"
        )

        result = self.service.save_manual_draft(
            user_id=1,
            session_id=1,
            request_id="manual_draft_save_01",
            draft=manual,
            base_revision=1,
            session_version=3,
        )

        self.assertEqual(result["current_revision"]["source"], "manual_edit")
        self.assertEqual(result["current_revision"]["status"], "applied")
        self.assertIsNone(result["pending_revision"])
        old_pending = next(
            row for row in self.revisions
            if row["id"] == proposed["pending_revision"]["id"]
        )
        self.assertEqual(old_pending["status"], "superseded")

    def test_pending_draft_edit_is_copy_on_write_and_refreshable(self):
        self.service.ai_generator = self.proposal_generator
        created = self.create("pending_edit_create_001")
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_edit_proposal_001",
            content="先给我一版新稿",
            base_revision=1,
            session_version=1,
        )
        current_before = copy.deepcopy(proposed["current_revision"])
        source_pending = copy.deepcopy(proposed["pending_revision"])
        edited = copy.deepcopy(source_pending["draft"])
        edited["title"] = "我调整过的 AI 新稿"
        edited["dialogue_segments"][0]["exact_text"] = (
            "肩颈容易紧，可以先看看这项已经确认的到店服务。"
        )

        saved = self.service.save_pending_draft(
            user_id=1,
            session_id=1,
            request_id="pending_edit_save_001",
            revision_id=source_pending["id"],
            draft=edited,
            base_revision=1,
            session_version=proposed["session"]["session_version"],
            expected_pending_hash=source_pending["draft_hash"],
        )
        replay = self.service.save_pending_draft(
            user_id=1,
            session_id=1,
            request_id="pending_edit_save_001",
            revision_id=source_pending["id"],
            draft=edited,
            base_revision=1,
            session_version=proposed["session"]["session_version"],
            expected_pending_hash=source_pending["draft_hash"],
        )

        self.assertFalse(saved["unchanged"])
        self.assertNotEqual(
            saved["pending_revision"]["id"], source_pending["id"]
        )
        self.assertEqual(
            saved["pending_revision"]["source"], "manual_pending_edit"
        )
        self.assertEqual(
            saved["pending_revision"]["source_revision_id"],
            source_pending["id"],
        )
        self.assertEqual(saved["replaced_revision_id"], source_pending["id"])
        self.assertEqual(saved["current_revision"], current_before)
        self.assertEqual(saved["session"]["current_revision"], 1)
        self.assertEqual(
            saved["session"]["session_version"],
            proposed["session"]["session_version"] + 1,
        )
        old_pending = next(
            row for row in self.revisions if row["id"] == source_pending["id"]
        )
        self.assertEqual(old_pending["status"], "superseded")
        refreshed = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(
            refreshed["pending_revision"]["id"],
            saved["pending_revision"]["id"],
        )
        self.assertEqual(
            refreshed["pending_revision"]["draft"]["title"],
            "我调整过的 AI 新稿",
        )
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(self.revisions), 3)
        self.assertEqual(self.service.creation_runs, [])

        unchanged = self.service.save_pending_draft(
            user_id=1,
            session_id=1,
            request_id="pending_edit_unchanged_001",
            revision_id=saved["pending_revision"]["id"],
            draft=copy.deepcopy(saved["pending_revision"]["draft"]),
            base_revision=1,
            session_version=saved["session"]["session_version"],
            expected_pending_hash=saved["pending_revision"]["draft_hash"],
        )
        self.assertTrue(unchanged["unchanged"])
        self.assertEqual(
            unchanged["session"]["session_version"],
            saved["session"]["session_version"],
        )
        self.assertEqual(len(self.revisions), 3)

    def test_pending_draft_edit_rejects_stale_hash_and_session_atomically(self):
        self.service.ai_generator = self.proposal_generator
        self.create("pending_conflict_create_001")
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_conflict_proposal_001",
            content="先给我一版新稿",
            base_revision=1,
            session_version=1,
        )
        pending = proposed["pending_revision"]
        edited = copy.deepcopy(pending["draft"])
        edited["title"] = "不应保存的修改"
        before = self.service._state()

        with self.assertRaises(GroupBuyCocreateError) as wrong_hash:
            self.service.save_pending_draft(
                user_id=1,
                session_id=1,
                request_id="pending_conflict_hash_001",
                revision_id=pending["id"],
                draft=edited,
                base_revision=1,
                session_version=proposed["session"]["session_version"],
                expected_pending_hash="0" * 64,
            )
        self.assertEqual(
            wrong_hash.exception.code, "pending_draft_hash_conflict"
        )
        self.assertEqual(self.service._state(), before)

        with self.assertRaises(GroupBuyCocreateError) as stale_session:
            self.service.save_pending_draft(
                user_id=1,
                session_id=1,
                request_id="pending_conflict_version_001",
                revision_id=pending["id"],
                draft=edited,
                base_revision=1,
                session_version=(
                    proposed["session"]["session_version"] - 1
                ),
                expected_pending_hash=pending["draft_hash"],
            )
        self.assertEqual(
            stale_session.exception.code, "session_version_conflict"
        )
        self.assertEqual(self.service._state(), before)

        incomplete = copy.deepcopy(edited)
        incomplete.pop("visual_beats")
        with self.assertRaises(GroupBuyCocreateError) as missing_track:
            self.service.save_pending_draft(
                user_id=1,
                session_id=1,
                request_id="pending_conflict_incomplete_001",
                revision_id=pending["id"],
                draft=incomplete,
                base_revision=1,
                session_version=proposed["session"]["session_version"],
                expected_pending_hash=pending["draft_hash"],
            )
        self.assertEqual(
            missing_track.exception.code, "pending_draft_incomplete"
        )
        self.assertEqual(self.service._state(), before)

    def test_edited_pending_is_next_ai_working_baseline_and_can_be_applied(self):
        captured = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            captured.append(copy.deepcopy(payload))
            if len(captured) == 1:
                draft = copy.deepcopy(payload["current_draft"])
                draft["title"] = "延长版 AI 建议稿"
                draft["target_duration"] = 25
                draft["visual_beats"][-1]["end"] = 25
                draft["dialogue_segments"][-1].update({
                    "end": 25,
                    "exact_text": (
                        draft["dialogue_segments"][-1]["exact_text"]
                        + "觉得合适，再按页面说明预约到店。"
                    ),
                })
                return {
                    "response_type": "proposal",
                    "reply": "我把完整新稿延长到了25秒。",
                    "change_summary": "延长到25秒",
                    "proposal": draft,
                }
            return {
                "response_type": "discussion",
                "reply": "我会继续以你刚刚调整的新稿为基础。",
            }

        self.service.ai_generator = generator
        created = self.create("pending_working_create_001")
        current_before = copy.deepcopy(created["current_revision"])
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_working_proposal_001",
            content="把整版延长到25秒",
            base_revision=1,
            session_version=1,
        )
        edited = copy.deepcopy(proposed["pending_revision"]["draft"])
        edited["title"] = "我手动调整后的延长新稿"
        saved = self.service.save_pending_draft(
            user_id=1,
            session_id=1,
            request_id="pending_working_save_001",
            revision_id=proposed["pending_revision"]["id"],
            draft=edited,
            base_revision=1,
            session_version=proposed["session"]["session_version"],
            expected_pending_hash=proposed["pending_revision"]["draft_hash"],
        )

        discussed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_working_discuss_001",
            content="这版的开头你怎么看",
            action="auto",
            base_revision=1,
            session_version=saved["session"]["session_version"],
        )

        self.assertEqual(len(captured), 2)
        self.assertEqual(
            captured[1]["pending_draft"]["title"],
            "我手动调整后的延长新稿",
        )
        self.assertEqual(
            captured[1]["working_draft"]["title"],
            "我手动调整后的延长新稿",
        )
        self.assertEqual(
            captured[1]["speech_budget"]["target_duration_seconds"], 25
        )
        self.assertEqual(discussed["current_revision"], current_before)
        self.assertEqual(
            discussed["pending_revision"]["id"],
            saved["pending_revision"]["id"],
        )

        applied = self.service.apply_proposal(
            user_id=1,
            session_id=1,
            request_id="pending_working_apply_001",
            revision_id=saved["pending_revision"]["id"],
            base_revision=1,
            session_version=discussed["session"]["session_version"],
        )
        self.assertEqual(
            applied["current_revision"]["id"],
            saved["pending_revision"]["id"],
        )
        self.assertEqual(
            applied["current_revision"]["draft"]["target_duration"], 25
        )
        self.assertIsNone(applied["pending_revision"])
        self.assertEqual(self.service.creation_runs, [])

    def test_discard_pending_is_persistent_cas_safe_and_idempotent(self):
        self.service.ai_generator = self.proposal_generator
        created = self.create("pending_discard_create_001")
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_discard_proposal_001",
            content="先给我一版新稿",
            base_revision=1,
            session_version=1,
        )
        pending = proposed["pending_revision"]
        discarded = self.service.discard_pending_proposal(
            user_id=1,
            session_id=1,
            request_id="pending_discard_action_001",
            revision_id=pending["id"],
            base_revision=1,
            session_version=proposed["session"]["session_version"],
            expected_pending_hash=pending["draft_hash"],
        )
        replay = self.service.discard_pending_proposal(
            user_id=1,
            session_id=1,
            request_id="pending_discard_action_001",
            revision_id=pending["id"],
            base_revision=1,
            session_version=proposed["session"]["session_version"],
            expected_pending_hash=pending["draft_hash"],
        )

        self.assertTrue(discarded["discarded"])
        self.assertEqual(
            discarded["discarded_revision"]["status"], "discarded"
        )
        self.assertIsNone(discarded["pending_revision"])
        self.assertEqual(
            discarded["current_revision"], created["current_revision"]
        )
        self.assertIsNone(
            self.service.get_session(user_id=1, session_id=1)[
                "pending_revision"
            ]
        )
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(self.service.creation_runs, [])

    def test_late_ai_result_cannot_replace_a_manually_edited_pending(self):
        holder = {}

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            if not holder.get("seeded"):
                holder["seeded"] = True
                return self.proposal_generator(payload)
            latest = holder["service"].get_session(
                user_id=1, session_id=1
            )
            edited = copy.deepcopy(latest["pending_revision"]["draft"])
            edited["title"] = "AI 返回前我已经保存的新稿"
            saved = holder["service"].save_pending_draft(
                user_id=1,
                session_id=1,
                request_id="pending_race_save_001",
                revision_id=latest["pending_revision"]["id"],
                draft=edited,
                base_revision=1,
                session_version=latest["session"]["session_version"],
                expected_pending_hash=latest["pending_revision"][
                    "draft_hash"
                ],
            )
            holder["saved"] = saved
            proposal = copy.deepcopy(payload["working_draft"])
            proposal["title"] = "迟到的 AI 结果"
            return {
                "response_type": "proposal",
                "reply": "我又给了一版建议。",
                "change_summary": "迟到建议",
                "proposal": proposal,
            }

        self.service.ai_generator = generator
        holder["service"] = self.service
        created = self.create("pending_race_create_001")
        proposed = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_race_seed_001",
            content="先给我一版新稿",
            base_revision=1,
            session_version=1,
        )
        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="pending_race_ai_001",
            content="再调整一下开头",
            base_revision=1,
            session_version=proposed["session"]["session_version"],
        )

        self.assertTrue(result["stale"])
        self.assertEqual(result["proposal"]["status"], "stale")
        self.assertEqual(
            result["pending_revision"]["id"],
            holder["saved"]["pending_revision"]["id"],
        )
        self.assertEqual(
            result["pending_revision"]["draft"]["title"],
            "AI 返回前我已经保存的新稿",
        )
        self.assertEqual(
            result["current_revision"]["id"],
            created["current_revision"]["id"],
        )
        self.assertEqual(self.service.creation_runs, [])

    def test_manual_save_can_legitimately_shorten_script_structure(self):
        created = self.create()
        manual = copy.deepcopy(created["current_revision"]["draft"])
        manual["dialogue_segments"] = [
            {
                "segment_id": "direct_single_take",
                "exact_text": "想找肩颈推拿，可以先看看这项已确认的团购服务。",
            }
        ]
        result = self.service.save_manual_draft(
            user_id=1,
            session_id=1,
            request_id="manual_short_script_01",
            draft=manual,
            base_revision=1,
            session_version=1,
        )
        self.assertEqual(
            len(result["current_revision"]["draft"]["dialogue_segments"]),
            1,
        )

    def test_manual_autosave_same_content_is_a_noop(self):
        created = self.create()
        result = self.service.save_manual_draft(
            user_id=1,
            session_id=1,
            request_id="manual_unchanged_save",
            draft=copy.deepcopy(created["current_revision"]["draft"]),
            base_revision=1,
            session_version=1,
        )
        self.assertTrue(result["unchanged"])
        self.assertEqual(result["session"]["session_version"], 1)
        self.assertEqual(len(self.revisions), 1)

    def test_ai_result_becomes_stale_when_manual_edit_wins_during_model_call(self):
        holder = {}

        def racing_generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            latest = holder["service"].get_session(user_id=1, session_id=1)
            manual = copy.deepcopy(latest["current_revision"]["draft"])
            manual["dialogue_segments"][1]["exact_text"] = (
                "这项服务内容来自已经确认的团购详情。"
            )
            holder["service"].save_manual_draft(
                user_id=1,
                session_id=1,
                request_id="racing_manual_save",
                draft=manual,
                base_revision=1,
                session_version=2,
            )
            result = self.proposal_generator(payload)
            return result

        self.service.ai_generator = racing_generator
        holder["service"] = self.service
        self.create()

        result = self.service.send_message(
            user_id=1,
            session_id=1,
            request_id="racing_ai_message",
            content="请再改一下开头",
            base_revision=1,
            session_version=1,
        )

        self.assertTrue(result["stale"])
        self.assertEqual(result["proposal"]["status"], "stale")
        self.assertIsNone(result["pending_revision"])
        self.assertEqual(result["current_revision"]["source"], "manual_edit")

    def test_unconfirmed_numeric_fact_is_rejected_without_pending_proposal(self):
        def unsafe_generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            draft = copy.deepcopy(payload["current_draft"])
            draft["dialogue_segments"][0]["exact_text"] = "今天到店只要88元。"
            return {"reply": "修改好了", "proposal": draft}

        self.service.ai_generator = unsafe_generator
        self.create()

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="unsafe_numeric_msg",
                content="价格写得更便宜",
                base_revision=1,
                session_version=1,
            )
        self.assertEqual(raised.exception.code, "unconfirmed_measured_fact")
        current = self.service.get_session(user_id=1, session_id=1)
        self.assertIsNone(current["pending_revision"])
        self.assertEqual(current["session"]["current_revision"], 1)

    def test_medical_or_absolute_claim_is_rejected_without_proposal(self):
        def unsafe_generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            draft = copy.deepcopy(payload["current_draft"])
            draft["dialogue_segments"][0]["exact_text"] = (
                "保证见效，彻底治愈肩颈问题。"
            )
            return {"reply": "修改好了", "proposal": draft}

        self.service.ai_generator = unsafe_generator
        self.create()
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.send_message(
                user_id=1,
                session_id=1,
                request_id="unsafe_medical_msg",
                content="把效果说绝对一点",
                base_revision=1,
                session_version=1,
            )
        self.assertEqual(raised.exception.code, "unsafe_script_claim")
        self.assertEqual(raised.exception.status, 422)
        current = self.service.get_session(user_id=1, session_id=1)
        self.assertIsNone(current["pending_revision"])
        self.assertEqual(len(self.revisions), 1)

    def test_confirm_returns_only_handoff_after_rechecking_live_facts(self):
        created = self.create()
        revision = created["current_revision"]

        result = self.service.confirm_for_handoff(
            user_id=1,
            session_id=1,
            request_id="confirm_handoff_001",
            revision=1,
            draft_hash=revision["draft_hash"],
            session_version=1,
            current_store=copy.deepcopy(self.store),
            current_offer=copy.deepcopy(self.offer),
        )

        self.assertEqual(result["session"]["state"], "handoff_ready")
        self.assertEqual(result["current_revision"]["status"], "confirmed")
        self.assertEqual(result["handoff"]["source_type"], "group_buy_workspace")
        self.assertEqual(result["handoff"]["group_buy_mode"], "ai_co_create")
        self.assertEqual(result["handoff"]["script_hash"], revision["draft_hash"])
        self.assertNotIn("creation_run_id", result["handoff"])
        self.assertNotIn("job_id", result["handoff"])
        refreshed = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(
            refreshed["handoff"]["script_revision_id"], revision["id"]
        )

    def test_confirm_blocks_changed_offer_version_or_fact_digest(self):
        created = self.create()
        revision = created["current_revision"]
        changed_offer = {**self.offer, "version": 4, "deal_price": "109元"}

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.confirm_for_handoff(
                user_id=1,
                session_id=1,
                request_id="confirm_changed_fact",
                revision=1,
                draft_hash=revision["draft_hash"],
                session_version=1,
                current_store=self.store,
                current_offer=changed_offer,
            )
        self.assertEqual(raised.exception.code, "facts_need_reconfirmation")
        self.assertEqual(self.sessions[0]["state"], "active")

        changed_store = {**self.store, "description": "门店介绍已更新"}
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.confirm_for_handoff(
                user_id=1,
                session_id=1,
                request_id="confirm_changed_store",
                revision=1,
                draft_hash=revision["draft_hash"],
                session_version=1,
                current_store=changed_store,
                current_offer=self.offer,
            )
        self.assertEqual(raised.exception.code, "facts_need_reconfirmation")

    def test_confirm_and_cancel_are_idempotent_and_terminal(self):
        created = self.create()
        revision = created["current_revision"]
        first = self.service.confirm_for_handoff(
            user_id=1,
            session_id=1,
            request_id="same_confirm_req",
            revision=1,
            draft_hash=revision["draft_hash"],
            session_version=1,
            current_store=self.store,
            current_offer=self.offer,
        )
        replay = self.service.confirm_for_handoff(
            user_id=1,
            session_id=1,
            request_id="same_confirm_req",
            revision=1,
            draft_hash=revision["draft_hash"],
            session_version=1,
            current_store=self.store,
            current_offer=self.offer,
        )
        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])

        other = GroupBuyCocreateService(
            sessions=[], messages=[], revisions=[]
        )
        other.create_session(
            user_id=1,
            confirmation=self.confirmation,
            request_id="cancel_create_req",
        )
        cancelled = other.cancel_session(
            user_id=1,
            session_id=1,
            request_id="cancel_session_req",
            session_version=1,
        )
        replay = other.cancel_session(
            user_id=1,
            session_id=1,
            request_id="cancel_session_req",
            session_version=1,
        )
        self.assertEqual(cancelled["session"]["state"], "cancelled")
        self.assertTrue(replay["idempotent_replay"])
        with self.assertRaises(GroupBuyCocreateError) as raised:
            other.send_message(
                user_id=1,
                session_id=1,
                request_id="message_after_cancel",
                content="继续修改脚本",
                base_revision=1,
                session_version=2,
            )
        self.assertEqual(raised.exception.code, "session_cancelled")

    def test_cancel_handoff_ready_without_creation_run_is_soft_and_cas_safe(self):
        created = self.create("cancel_ready_create_001")
        current = created["current_revision"]
        ready = self.service.confirm_for_handoff(
            user_id=1,
            session_id=created["session"]["id"],
            request_id="cancel_ready_confirm_001",
            revision=current["revision"],
            draft_hash=current["draft_hash"],
            session_version=created["session"]["session_version"],
            current_store=self.store,
            current_offer=self.offer,
        )

        with self.assertRaises(GroupBuyCocreateError) as stale:
            self.service.cancel_session(
                user_id=1,
                session_id=created["session"]["id"],
                request_id="cancel_ready_stale_001",
                session_version=created["session"]["session_version"],
            )
        self.assertEqual(stale.exception.code, "session_version_conflict")
        self.assertEqual(
            self.service.get_session(
                user_id=1, session_id=created["session"]["id"]
            )["session"]["state"],
            "handoff_ready",
        )

        cancelled = self.service.cancel_session(
            user_id=1,
            session_id=created["session"]["id"],
            request_id="cancel_ready_valid_001",
            session_version=ready["session"]["session_version"],
        )

        self.assertEqual(cancelled["session"]["state"], "cancelled")
        self.assertTrue(cancelled["session"]["cancelled_at"])
        self.assertIsNone(cancelled["handoff"])
        self.assertEqual(len(self.sessions), 1)
        self.assertEqual(len(self.revisions), 1)

    def test_cancel_rejects_direct_or_reverse_creation_run_and_handed_off(self):
        created = self.create("cancel_linked_create_001")
        session = self.sessions[0]

        with self.assertRaises(GroupBuyCocreateError) as outsider:
            self.service.cancel_session(
                user_id=2,
                session_id=session["id"],
                request_id="cancel_linked_owner_001",
                session_version=session["session_version"],
            )
        self.assertEqual(outsider.exception.code, "session_not_found")

        session["creation_run_id"] = 701
        with self.assertRaises(GroupBuyCocreateError) as direct:
            self.service.cancel_session(
                user_id=1,
                session_id=session["id"],
                request_id="cancel_linked_direct_001",
                session_version=session["session_version"],
            )
        self.assertEqual(direct.exception.code, "creation_run_already_created")
        self.assertEqual(direct.exception.details["creation_run_id"], 701)
        self.assertEqual(direct.exception.details["action"], "stop_creation_run")

        session["creation_run_id"] = None
        self.service.creation_runs.append({
            "id": 702,
            "user_id": 1,
            "group_buy_cocreate_session_id": session["id"],
            "status": "success",
        })
        with self.assertRaises(GroupBuyCocreateError) as reverse:
            self.service.cancel_session(
                user_id=1,
                session_id=session["id"],
                request_id="cancel_linked_reverse_001",
                session_version=session["session_version"],
            )
        self.assertEqual(reverse.exception.code, "creation_run_already_created")
        self.assertEqual(reverse.exception.details["creation_run_id"], 702)

        self.service.creation_runs.clear()
        session["state"] = "handed_off"
        with self.assertRaises(GroupBuyCocreateError) as handed_off:
            self.service.cancel_session(
                user_id=1,
                session_id=session["id"],
                request_id="cancel_linked_handoff_001",
                session_version=session["session_version"],
            )
        self.assertEqual(
            handed_off.exception.code, "creation_run_already_created"
        )

    def test_cancel_terminalizes_waiting_chat_operations(self):
        for status in ("queued", "retrying", "cancel_requested"):
            with self.subTest(status=status):
                service = GroupBuyCocreateService(
                    sessions=[], messages=[], revisions=[]
                )
                created = service.create_session(
                    user_id=1,
                    confirmation=self.confirmation,
                    request_id=f"cancel_{status}_create_001",
                )
                accepted = service.enqueue_message(
                    user_id=1,
                    session_id=created["session"]["id"],
                    request_id=f"cancel_{status}_message_001",
                    content="请帮我重新整理这一版脚本",
                    base_revision=created["session"]["current_revision"],
                    session_version=created["session"]["session_version"],
                    dispatch=False,
                )
                operation = service.sessions[0]["operations"][-1]
                operation["status"] = status
                cancelled = service.cancel_session(
                    user_id=1,
                    session_id=created["session"]["id"],
                    request_id=f"cancel_{status}_session_001",
                    session_version=accepted["session"]["session_version"],
                )
                self.assertEqual(cancelled["session"]["state"], "cancelled")
                self.assertEqual(operation["status"], "cancelled")
                self.assertIsNone(cancelled["active_chat_operation"])

    def test_cancelled_session_drops_late_ai_result(self):
        entered = threading.Event()
        release = threading.Event()

        def blocking_generator(payload):
            entered.set()
            release.wait(timeout=2)
            return {
                "response_type": "proposal",
                "reply": "这条迟到的建议不应写回已取消会话。",
                "change_summary": "迟到建议",
                "proposal": copy.deepcopy(payload["current_draft"]),
            }

        service = GroupBuyCocreateService(
            sessions=[], messages=[], revisions=[]
        )
        created = service.create_session(
            user_id=1,
            confirmation=self.confirmation,
            request_id="cancel_running_create_001",
        )
        service.ai_generator = blocking_generator
        accepted = service.enqueue_message(
            user_id=1,
            session_id=created["session"]["id"],
            request_id="cancel_running_message_001",
            content="请生成一版会被取消的修改建议",
            base_revision=created["session"]["current_revision"],
            session_version=created["session"]["session_version"],
            dispatch=False,
        )
        result = []
        worker = threading.Thread(
            target=lambda: result.append(service.run_chat_operation(
                user_id=1,
                session_id=created["session"]["id"],
                request_id="cancel_running_message_001",
            ))
        )
        worker.start()
        self.assertTrue(entered.wait(timeout=1))

        cancelled = service.cancel_session(
            user_id=1,
            session_id=created["session"]["id"],
            request_id="cancel_running_session_001",
            session_version=accepted["session"]["session_version"],
        )
        self.assertEqual(cancelled["session"]["state"], "cancelled")
        self.assertEqual(
            cancelled["active_chat_operation"]["status"],
            "cancel_requested",
        )

        release.set()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        live = service.get_session(
            user_id=1, session_id=created["session"]["id"]
        )
        operation = service.sessions[0]["operations"][-2]
        self.assertEqual(live["session"]["state"], "cancelled")
        self.assertEqual(operation["status"], "cancelled")
        self.assertIsNone(live["active_chat_operation"])
        self.assertEqual(len(service.revisions), 1)
        self.assertFalse(any(
            message.get("role") == "assistant"
            and message.get("request_id") == "cancel_running_message_001"
            for message in service.messages
        ))
        self.assertEqual(result[0]["operation"]["status"], "cancelled")

    def test_mark_handed_off_binds_existing_run_and_is_terminal(self):
        created = self.create()
        revision = created["current_revision"]
        ready = self.service.confirm_for_handoff(
            user_id=1,
            session_id=1,
            request_id="confirm_before_mark",
            revision=1,
            draft_hash=revision["draft_hash"],
            session_version=1,
            current_store=self.store,
            current_offer=self.offer,
        )
        result = self.service.mark_handed_off(
            user_id=1,
            session_id=1,
            request_id="mark_handed_off_req",
            creation_run_id=900,
            session_version=ready["session"]["session_version"],
        )
        replay = self.service.mark_handed_off(
            user_id=1,
            session_id=1,
            request_id="mark_handed_off_req",
            creation_run_id=900,
            session_version=ready["session"]["session_version"],
        )
        self.assertEqual(result["session"]["state"], "handed_off")
        self.assertEqual(result["session"]["creation_run_id"], 900)
        self.assertTrue(replay["idempotent_replay"])
        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.cancel_session(
                user_id=1,
                session_id=1,
                request_id="cancel_after_handoff",
                session_version=result["session"]["session_version"],
            )
        self.assertEqual(
            raised.exception.code, "creation_run_already_created"
        )

    def test_persist_callback_is_injectable_and_failure_rolls_back(self):
        persisted = []
        service = GroupBuyCocreateService(
            sessions=[],
            messages=[],
            revisions=[],
            persist=lambda state: persisted.append(copy.deepcopy(state)),
        )
        service.create_session(
            user_id=1,
            confirmation=self.confirmation,
            request_id="persist_callback_ok",
        )
        self.assertEqual(len(persisted), 1)
        self.assertEqual(len(persisted[0]["sessions"]), 1)

        failing_sessions = []
        failing_messages = []
        failing_revisions = []
        failing = GroupBuyCocreateService(
            sessions=failing_sessions,
            messages=failing_messages,
            revisions=failing_revisions,
            persist=lambda _state: (_ for _ in ()).throw(RuntimeError("disk full")),
        )
        with self.assertRaises(GroupBuyCocreateError) as raised:
            failing.create_session(
                user_id=1,
                confirmation=self.confirmation,
                request_id="persist_callback_fail",
            )
        self.assertEqual(raised.exception.code, "persistence_failed")
        self.assertEqual(failing_sessions, [])
        self.assertEqual(failing_messages, [])
        self.assertEqual(failing_revisions, [])

    def test_async_message_is_durable_before_worker_and_idempotent(self):
        self.create("async_durable_create")
        self.service.ai_generator = lambda payload: {
            **self.proposal_generator(payload),
            "response_type": "proposal",
        }
        tasks = []
        self.service.submit_fn = tasks.append

        accepted = self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="async_durable_message",
            client_message_id="async_durable_client",
            content="请把开头写得更直接",
            action="auto",
            base_revision=1,
            session_version=1,
        )

        self.assertEqual(accepted["operation"]["status"], "queued")
        self.assertEqual(
            accepted["active_chat_operation"]["request_id"],
            "async_durable_message",
        )
        self.assertEqual(len(tasks), 1)
        self.assertEqual(
            [row["role"] for row in self.messages], ["assistant", "user"]
        )

        replay = self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="async_durable_message",
            client_message_id="async_durable_client",
            content="请把开头写得更直接",
            action="auto",
            base_revision=1,
            session_version=1,
        )
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(tasks), 1)
        self.assertEqual(len(self.messages), 2)
        with self.assertRaises(GroupBuyCocreateError) as conflicted:
            self.service.enqueue_message(
                user_id=1,
                session_id=1,
                request_id="async_durable_message",
                client_message_id="async_durable_client",
                content="同一个请求编号但内容不同",
                action="auto",
                base_revision=1,
                session_version=1,
            )
        self.assertEqual(conflicted.exception.code, "idempotency_conflict")

        tasks[0]()
        live = self.service.get_session(user_id=1, session_id=1)
        self.assertIsNone(live["active_chat_operation"])
        self.assertEqual(live["latest_chat_operation"]["status"], "succeeded")
        self.assertEqual(live["latest_chat_operation"]["attempt"], 1)
        self.assertIsNotNone(live["pending_revision"])
        self.assertEqual(
            [row["role"] for row in self.messages],
            ["assistant", "user", "assistant"],
        )

    def test_recoverable_failure_retries_then_succeeds(self):
        self.create("async_retry_create")
        calls = []
        seen_statuses = []

        def generator(payload):
            calls.append(payload["action"])
            if len(calls) == 1:
                raise LLMCallError(
                    "AI 服务响应超时，可稍后重试",
                    "timeout",
                    True,
                    {"provider_request_id": "private"},
                )
            return {
                **self.proposal_generator(payload),
                "response_type": "proposal",
            }

        self.service.ai_generator = generator
        self.service.sleep_fn = lambda _delay: seen_statuses.append(
            self.service.get_session(user_id=1, session_id=1)[
                "active_chat_operation"
            ]["status_message"]
        )
        accepted = self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="async_retry_message",
            client_message_id="async_retry_client",
            content="请继续调整完整脚本",
            action="auto",
            base_revision=1,
            session_version=1,
            dispatch=False,
        )
        result = self.service.run_chat_operation(
            user_id=1,
            session_id=1,
            request_id=accepted["operation"]["request_id"],
        )

        self.assertEqual(calls, ["auto", "auto"])
        self.assertIn("正在加速请求（1/2）", seen_statuses[0])
        self.assertEqual(result["operation"]["status"], "succeeded")
        self.assertEqual(result["operation"]["attempt"], 2)

    def test_40_second_raw_170_punctuation_is_not_counted_as_speech(self):
        current = normalize_cocreate_draft(
            deterministic_cocreate_generator({
                "action": "initial_draft",
                "locked_context": build_cocreate_locked_context(
                    self.store, self.offer
                ),
            })["draft"],
            locked_context=build_cocreate_locked_context(
                self.store, self.offer
            ),
        )
        proposal = self.forty_second_proposal(
            {"current_draft": current}, speech_units=155
        )["proposal"]

        normalized = normalize_cocreate_draft(
            proposal,
            locked_context=build_cocreate_locked_context(
                self.store, self.offer
            ),
        )

        raw_length = sum(
            len(row["exact_text"])
            for row in normalized["dialogue_segments"]
        )
        self.assertEqual(raw_length, 170)
        self.assertEqual(normalized["target_duration"], 40)

    def test_domain_too_long_retry_gets_safe_context_then_succeeds(self):
        calls = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            calls.append(copy.deepcopy(payload))
            return self.forty_second_proposal(
                payload,
                speech_units=165 if len(calls) == 1 else 155,
            )

        service = GroupBuyCocreateService(
            ai_generator=generator,
            chat_max_attempts=3,
        )
        created = service.create_session(
            user_id=1,
            confirmation=copy.deepcopy(self.confirmation),
            request_id="repair_length_create",
        )
        current_hash = created["current_revision"]["draft_hash"]

        result = service.send_message(
            user_id=1,
            session_id=1,
            request_id="repair_length_message",
            content="调整到40秒，口播也自然扩写",
            action="auto",
            base_revision=1,
            session_version=1,
        )

        self.assertEqual(len(calls), 2)
        self.assertNotIn("repair_context", calls[0])
        context = calls[1]["repair_context"]
        self.assertEqual(context["code"], "script_too_long")
        self.assertEqual(context["safe_values"]["speech_units"], 165)
        self.assertEqual(context["safe_values"]["max_speech_units"], 164)
        self.assertEqual(result["operation"]["attempt"], 2)
        self.assertEqual(result["operation"]["repair_round"], 1)
        self.assertEqual(result["operation"]["retry_mode"], "repair")
        self.assertEqual(
            result["current_revision"]["draft_hash"], current_hash
        )
        self.assertIsNotNone(result["pending_revision"])

    def test_repair_turn_cannot_escape_with_discussion(self):
        calls = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            calls.append(copy.deepcopy(payload))
            if len(calls) == 1:
                return self.forty_second_proposal(
                    payload, speech_units=165
                )
            if len(calls) == 2:
                return {
                    "response_type": "discussion",
                    "reply": "我再帮你看看怎么精简。",
                }
            return self.forty_second_proposal(payload, speech_units=155)

        service = GroupBuyCocreateService(
            ai_generator=generator,
            chat_max_attempts=3,
        )
        service.create_session(
            user_id=1,
            confirmation=copy.deepcopy(self.confirmation),
            request_id="repair_escape_create",
        )

        result = service.send_message(
            user_id=1,
            session_id=1,
            request_id="repair_escape_message",
            content="调整到40秒并自然扩写口播",
            action="auto",
            base_revision=1,
            session_version=1,
        )

        self.assertEqual(len(calls), 3)
        self.assertEqual(
            calls[1]["repair_context"]["code"], "script_too_long"
        )
        self.assertEqual(
            calls[2]["repair_context"]["code"], "script_too_long"
        )
        self.assertEqual(calls[2]["repair_context"]["repair_round"], 2)
        self.assertEqual(result["operation"]["status"], "succeeded")
        self.assertEqual(result["operation"]["attempt"], 3)
        self.assertIsNotNone(result["pending_revision"])

    def test_partition_retry_receives_preferred_pause_boundaries(self):
        calls = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            calls.append(copy.deepcopy(payload))
            return self.forty_second_proposal(
                payload,
                speech_units=120 if len(calls) == 1 else 155,
                partition=len(calls) > 1,
            )

        service = GroupBuyCocreateService(
            ai_generator=generator,
            chat_max_attempts=3,
        )
        service.create_session(
            user_id=1,
            confirmation=copy.deepcopy(self.confirmation),
            request_id="repair_partition_create",
        )

        result = service.send_message(
            user_id=1,
            session_id=1,
            request_id="repair_partition_message",
            content="调整到40秒，口播和画面一起重排",
            action="auto",
            base_revision=1,
            session_version=1,
        )

        self.assertEqual(len(calls), 2)
        context = calls[1]["repair_context"]
        self.assertEqual(
            context["code"], "dialogue_generation_partition_invalid"
        )
        self.assertEqual(
            context["safe_values"][
                "preferred_pause_boundaries_seconds"
            ],
            [14, 27],
        )
        self.assertEqual(result["operation"]["status"], "succeeded")

    def test_domain_repair_stops_at_three_calls_and_exposes_safe_failure(self):
        calls = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            calls.append(copy.deepcopy(payload))
            return self.forty_second_proposal(payload, speech_units=165)

        service = GroupBuyCocreateService(
            ai_generator=generator,
            chat_max_attempts=3,
        )
        created = service.create_session(
            user_id=1,
            confirmation=copy.deepcopy(self.confirmation),
            request_id="repair_limit_create",
        )
        current_hash = created["current_revision"]["draft_hash"]
        accepted = service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="repair_limit_message",
            client_message_id="repair_limit_client",
            content="调整到40秒并自然扩写口播",
            action="auto",
            base_revision=1,
            session_version=1,
            dispatch=False,
        )

        failed = service.run_chat_operation(
            user_id=1,
            session_id=1,
            request_id=accepted["operation"]["request_id"],
        )

        self.assertEqual(len(calls), 3)
        self.assertNotIn("repair_context", calls[0])
        self.assertEqual(calls[1]["repair_context"]["repair_round"], 1)
        self.assertEqual(calls[2]["repair_context"]["repair_round"], 2)
        operation = failed["operation"]
        self.assertEqual(operation["status"], "failed")
        self.assertEqual(operation["attempt"], 3)
        self.assertEqual(operation["failure_code"], "script_too_long")
        self.assertEqual(operation["retry_mode"], "repair")
        self.assertEqual(operation["repair_round"], 2)
        self.assertEqual(
            operation["failure_details"],
            {
                "target_duration": 40,
                "playable_window_seconds": 40,
                "speech_units": 165,
                "max_speech_units": 164,
                "estimated_speech_seconds": 41,
                "max_units_per_second": 4.1,
            },
        )
        self.assertEqual(
            failed["current_revision"]["draft_hash"], current_hash
        )
        self.assertIsNone(failed["pending_revision"])

    def test_transient_retry_replays_identical_payload_without_repair(self):
        calls = []

        def generator(payload):
            if payload["action"] == "initial_draft":
                return deterministic_cocreate_generator(payload)
            calls.append(copy.deepcopy(payload))
            if len(calls) == 1:
                raise LLMCallError("暂时超时", "timeout", True, {})
            return {
                **self.proposal_generator(payload),
                "response_type": "proposal",
            }

        service = GroupBuyCocreateService(
            ai_generator=generator,
            chat_max_attempts=3,
        )
        service.create_session(
            user_id=1,
            confirmation=copy.deepcopy(self.confirmation),
            request_id="transient_payload_create",
        )
        result = service.send_message(
            user_id=1,
            session_id=1,
            request_id="transient_payload_message",
            content="把开头改得更直接一点",
            action="auto",
            base_revision=1,
            session_version=1,
        )

        self.assertEqual(calls[0], calls[1])
        self.assertNotIn("repair_context", calls[1])
        self.assertEqual(result["operation"]["attempt"], 2)
        self.assertEqual(result["operation"]["retry_mode"], "transient")

    def test_manual_retry_enriches_legacy_failure_with_budget_and_repair(self):
        self.create("legacy_retry_create")
        accepted = self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="legacy_retry_source",
            client_message_id="legacy_retry_client",
            content="调整到40秒",
            action="auto",
            base_revision=1,
            session_version=1,
            dispatch=False,
        )
        source = self.sessions[0]["operations"][-1]
        source["status"] = "failed"
        source["attempt"] = 3
        source["generator_payload"].pop("speech_budget", None)
        source["failure"] = {
            "code": "script_too_long",
            "message": "旧版长度检查失败",
            "status": 422,
            "details": {"spoken_character_count": 180},
            "error_category": "invalid_response",
            "retryable": True,
        }

        retried = self.service.retry_chat_operation(
            user_id=1,
            session_id=1,
            source_request_id=accepted["operation"]["request_id"],
            request_id="legacy_retry_repaired",
            dispatch=False,
        )
        operation = self.sessions[0]["operations"][-1]

        self.assertEqual(
            operation["generator_payload"]["speech_budget"][
                "recommended_max_speech_units"
            ],
            164,
        )
        self.assertEqual(
            operation["repair_context"]["code"], "script_too_long"
        )
        self.assertNotIn(
            "spoken_character_count",
            operation["repair_context"]["safe_values"],
        )
        self.assertEqual(retried["operation"]["failure_code"], "script_too_long")
        self.assertEqual(retried["operation"]["retry_mode"], "repair")

    def test_recoverable_failure_stops_after_three_attempts(self):
        self.create("async_retry_limit_create")
        calls = []

        def generator(_payload):
            calls.append(1)
            raise LLMCallError(
                "AI 服务暂时不可用，请稍后重试",
                "provider_unavailable",
                True,
                {},
            )

        self.service.ai_generator = generator
        accepted = self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="async_retry_limit_message",
            client_message_id="async_retry_limit_client",
            content="再生成一次完整建议",
            action="auto",
            base_revision=1,
            session_version=1,
            dispatch=False,
        )
        failed = self.service.run_chat_operation(
            user_id=1,
            session_id=1,
            request_id=accepted["operation"]["request_id"],
        )

        self.assertEqual(len(calls), 3)
        self.assertEqual(failed["operation"]["status"], "failed")
        self.assertEqual(failed["operation"]["attempt"], 3)
        self.assertEqual(
            failed["operation"]["error_category"], "provider_unavailable"
        )
        self.assertTrue(failed["operation"]["retryable"])
        self.assertIsNone(failed["pending_revision"])
        self.assertEqual(len(self.messages), 2)

    def test_busy_model_categories_map_to_bounded_retry_classes(self):
        queue_failure = _chat_failure(LLMCallError(
            "AI 生成任务较多，请稍后重试", "queue_busy", True, {}
        ))
        circuit_failure = _chat_failure(LLMCallError(
            "AI 服务暂时不可用", "circuit_open", True, {}
        ))

        self.assertEqual(queue_failure["error_category"], "rate_limited")
        self.assertTrue(queue_failure["retryable"])
        self.assertEqual(
            circuit_failure["error_category"], "provider_unavailable"
        )
        self.assertTrue(circuit_failure["retryable"])

    def test_nonrecoverable_model_error_keeps_actionable_message(self):
        self.create("async_auth_error_create")
        calls = []

        def generator(_payload):
            calls.append(1)
            raise LLMCallError(
                "文本模型配置或权限异常，请联系管理员",
                "auth_error",
                False,
                {"provider_request_id": "must-not-be-public"},
            )

        self.service.ai_generator = generator
        accepted = self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="async_auth_error_message",
            client_message_id="async_auth_error_client",
            content="请继续修改这版脚本",
            action="auto",
            base_revision=1,
            session_version=1,
            dispatch=False,
        )
        failed = self.service.run_chat_operation(
            user_id=1,
            session_id=1,
            request_id=accepted["operation"]["request_id"],
        )

        self.assertEqual(calls, [1])
        self.assertEqual(failed["operation"]["error_category"], "auth_error")
        self.assertFalse(failed["operation"]["retryable"])
        self.assertEqual(
            failed["operation"]["status_message"],
            "文本模型配置或权限异常，请联系管理员",
        )
        self.assertNotIn("provider_request_id", str(failed["operation"]))

    def test_unexpected_worker_error_is_terminalized(self):
        self.create("async_worker_error_create")
        tasks = []
        self.service.submit_fn = tasks.append
        self.service.ai_generator = lambda _payload: (_ for _ in ()).throw(
            LLMCallError("暂时超时", "timeout", True, {})
        )
        self.service.retry_delay_fn = lambda _attempt: (_ for _ in ()).throw(
            RuntimeError("unexpected scheduler failure")
        )
        self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="async_worker_error_message",
            client_message_id="async_worker_error_client",
            content="请重新调整这一版",
            action="auto",
            base_revision=1,
            session_version=1,
        )

        tasks[0]()

        live = self.service.get_session(user_id=1, session_id=1)
        self.assertIsNone(live["active_chat_operation"])
        self.assertEqual(live["latest_chat_operation"]["status"], "failed")
        self.assertEqual(
            live["latest_chat_operation"]["error_category"],
            "internal_error",
        )
        self.assertTrue(live["latest_chat_operation"]["retryable"])

    def test_stop_waits_for_inflight_call_and_late_result_is_discarded(self):
        self.create("async_stop_create")
        entered = threading.Event()
        release = threading.Event()

        def blocking_generator(payload):
            entered.set()
            self.assertTrue(release.wait(2))
            return self.proposal_generator(payload)

        self.service.ai_generator = blocking_generator
        accepted = self.service.enqueue_message(
            user_id=1,
            session_id=1,
            request_id="async_stop_message",
            client_message_id="async_stop_client",
            content="帮我调整一下这版脚本",
            action="auto",
            base_revision=1,
            session_version=1,
            dispatch=False,
        )
        worker = threading.Thread(
            target=lambda: self.service.run_chat_operation(
                user_id=1,
                session_id=1,
                request_id=accepted["operation"]["request_id"],
            )
        )
        worker.start()
        self.assertTrue(entered.wait(1))

        stopped = self.service.cancel_chat_operation(
            user_id=1,
            session_id=1,
            request_id="async_stop_message",
        )
        self.assertEqual(stopped["operation"]["status"], "cancel_requested")
        self.assertEqual(
            stopped["active_chat_operation"]["status"], "cancel_requested"
        )

        with self.assertRaises(GroupBuyCocreateError) as raised:
            self.service.retry_chat_operation(
                user_id=1,
                session_id=1,
                source_request_id="async_stop_message",
                request_id="async_stop_too_early",
                dispatch=False,
            )
        self.assertEqual(
            raised.exception.code, "chat_operation_not_retryable"
        )

        release.set()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        stopped = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(
            stopped["latest_chat_operation"]["status"], "cancelled"
        )
        self.assertIsNone(stopped["active_chat_operation"])

        self.service.ai_generator = lambda payload: {
            **self.proposal_generator(payload),
            "response_type": "proposal",
        }
        retried = self.service.retry_chat_operation(
            user_id=1,
            session_id=1,
            source_request_id="async_stop_message",
            request_id="async_stop_retry_message",
            dispatch=False,
        )
        self.assertEqual(retried["operation"]["status"], "queued")
        replayed_retry = self.service.retry_chat_operation(
            user_id=1,
            session_id=1,
            source_request_id="async_stop_message",
            request_id="async_stop_retry_message",
            dispatch=False,
        )
        self.assertTrue(replayed_retry["idempotent_replay"])
        self.assertEqual(
            replayed_retry["operation"]["client_message_id"],
            "async_stop_client",
        )
        completed = self.service.run_chat_operation(
            user_id=1,
            session_id=1,
            request_id="async_stop_retry_message",
        )
        self.assertEqual(completed["operation"]["status"], "succeeded")
        live = self.service.get_session(user_id=1, session_id=1)
        self.assertEqual(live["latest_chat_operation"]["status"], "succeeded")
        self.assertEqual(len(self.revisions), 2)
        self.assertEqual(
            [row["role"] for row in self.messages],
            ["assistant", "user", "assistant"],
        )

    def test_restart_closes_legacy_and_new_active_chat_operations(self):
        sessions = [{
            "id": 1,
            "updated_at": "old",
            "operations": [
                {"action": "send_message", "status": status}
                for status in (
                    "pending", "queued", "running", "retrying",
                    "cancel_requested",
                )
            ],
        }]

        changed = mark_interrupted_cocreate_chat_operations(
            sessions, lambda: "2026-08-20T10:00:00+00:00"
        )

        self.assertTrue(changed)
        for operation in sessions[0]["operations"]:
            self.assertEqual(operation["status"], "failed")
            self.assertEqual(operation["error_category"], "interrupted")
            self.assertTrue(operation["retryable"])


if __name__ == "__main__":
    unittest.main()
