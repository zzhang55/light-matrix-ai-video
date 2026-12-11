import base64
import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z3F8AAAAASUVORK5CYII="
)


class GroupBuyCocreateApiTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.store = next(
            item for item in server.DB["stores"]
            if item["user_id"] == self.user["id"]
        )
        self.store.update({
            "name": "光谷舒缓馆",
            "industry": "养生馆",
            "city": "武汉",
            "main_project": "肩颈舒缓",
            "description": "光谷附近的真实到店服务空间",
        })
        self.offer = {
            "id": server.next_id(server.DB["store_offers"]),
            "store_id": self.store["id"],
            "name": "肩颈舒缓到店团购",
            "source_text": "肩颈舒缓到店团购，具体内容以团购详情为准",
            "service_items": ["肩颈舒缓"],
            "platforms": ["douyin"],
            "version": 1,
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["store_offers"].append(self.offer)
        self.handler = server._InternalWorkflowHandler(self.user)

    def create_session(self, request_id="cocreate_session_001"):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=server.deterministic_cocreate_generator,
            ),
        ):
            return self.handler.api_post(
                "/api/group-buy/co-creation-sessions",
                {
                    "store_id": self.store["id"],
                    "offer_id": self.offer["id"],
                    "expected_offer_version": 1,
                    "request_id": request_id,
                    "initial_message": "我没想法，先帮我写一版",
                },
            )

    def post_chat_and_complete(self, path, body, *, raise_on_failure=True):
        """Keep legacy assertions focused on the completed worker result."""

        with patch.object(
            server, "_submit_group_buy_cocreate_chat_operation", lambda _fn: None
        ):
            accepted = self.handler.api_post(path, body)
        return server.create_group_buy_cocreate_service().run_chat_operation(
            user_id=self.user["id"],
            session_id=accepted["session"]["id"],
            request_id=accepted["operation"]["request_id"],
            raise_on_failure=raise_on_failure,
        )

    def confirm_script(self, created, request_id="cocreate_confirm_001"):
        current = created["current_revision"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner", return_value=None,
            ),
        ):
            return self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{created['session']['id']}/confirm-script"
                ),
                {
                    "request_id": request_id,
                    "revision": current["revision"],
                    "draft_hash": current["draft_hash"],
                    "session_version": created["session"]["session_version"],
                },
            )

    def confirm_director(
        self,
        confirmed_script,
        request_id="director_confirm_001",
    ):
        director = confirmed_script["director_plan"]
        execution = confirmed_script["execution_plan"]
        person = next(
            (
                item for item in server.DB["assets"]
                if item.get("store_id") == self.store["id"]
                and item.get("name") == "共创测试店长"
            ),
            None,
        )
        if not person:
            person = {
                "id": server.next_id(server.DB["assets"]),
                "store_id": self.store["id"],
                "kind": "person",
                "name": "共创测试店长",
                "url": "/data/uploads/cocreate-presenter.png",
                "status": "normal",
                "consent_checked": True,
                "volcengine_asset_id": "asset-cocreate-presenter",
                "is_platform_asset": True,
                "asset_origin": "volcengine_official_virtual",
                "created_at": server.now(),
            }
            server.DB["assets"].append(person)
        scene = next(
            (
                item for item in server.DB["assets"]
                if item.get("store_id") == self.store["id"]
                and item.get("name") == "共创测试护理室"
            ),
            None,
        )
        if not scene:
            scene = {
                "id": server.next_id(server.DB["assets"]),
                "store_id": self.store["id"],
                "kind": "scene",
                "name": "共创测试护理室",
                "url": "/data/uploads/cocreate-room.png",
                "status": "normal",
                "scene_role": "service_room",
                "volcengine_asset_id": "asset-cocreate-room",
                "created_at": server.now(),
            }
            server.DB["assets"].append(scene)
        else:
            scene.setdefault("volcengine_asset_id", "asset-cocreate-room")
        voice = next(
            (
                item for item in server.DB["voice_assets"]
                if item.get("store_id") == self.store["id"]
                and item.get("name") == "共创测试声音"
            ),
            None,
        )
        if not voice:
            voice = {
                "id": server.next_id(server.DB["voice_assets"]),
                "user_id": self.user["id"],
                "store_id": self.store["id"],
                "name": "共创测试声音",
                "purpose": "voice_style",
                "mime_type": "audio/mpeg",
                "extension": "mp3",
                "size_bytes": 1024,
                "fingerprint": "a" * 64,
                "consent_confirmed": True,
                "storage_status": "ready",
                "storage_key": "test/cocreate-voice.mp3",
                "status": "active",
                "created_at": server.now(),
                "updated_at": server.now(),
            }
            server.DB["voice_assets"].append(voice)
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner", return_value=None,
            ),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            quoted = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed_script['session']['id']}"
                    "/production/quote"
                ),
                {
                    "request_id": f"{request_id}_quote",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "material_selection": {
                        "person_asset_id": person["id"],
                        "voice_asset_id": voice["id"],
                        "bindings": [{
                            "requirement_id": "store_scene",
                            "asset_id": scene["id"],
                        }],
                    },
                },
            )
            return self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed_script['session']['id']}"
                    "/director-plan/confirm"
                ),
                {
                    "request_id": request_id,
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "max_video_coin_cost": execution["estimated_coin_cost"],
                    "quote_hash": quoted["quote"]["quote_hash"],
                },
            )

    def test_create_is_durable_but_does_not_enter_video_chain(self):
        created = self.create_session()

        self.assertEqual(created["session"]["state"], "active")
        self.assertEqual(created["current_revision"]["status"], "applied")
        self.assertEqual(len(server.DB["group_buy_cocreate_sessions"]), 1)
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["ad_ideas"], [])
        self.assertEqual(server.DB["ad_previews"], [])
        self.assertEqual(server.DB["video_plans"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_owner_and_offer_version_are_enforced(self):
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                "/api/group-buy/co-creation-sessions",
                {
                    "store_id": self.store["id"],
                    "offer_id": self.offer["id"],
                    "expected_offer_version": 2,
                    "request_id": "cocreate_bad_version_001",
                },
            )
        self.assertEqual(raised.exception.code, "offer_version_conflict")
        self.assertEqual(server.DB["group_buy_cocreate_sessions"], [])

        outsider = next(
            item for item in server.DB["users"] if item["account"] == "admin"
        )
        with self.assertRaises(server.CreationRunStageError) as forbidden:
            server._InternalWorkflowHandler(outsider).api_get(
                "/api/group-buy/co-creation-sessions/1", {}
            )
        self.assertIn("仅商家", str(forbidden.exception))

    def test_unfinished_session_list_is_owned_sorted_and_excludes_runs(self):
        ready = self.create_session("unfinished_api_ready_001")
        linked = self.create_session("unfinished_api_linked_001")
        draft = self.create_session("unfinished_api_draft_001")
        sessions = server.DB["group_buy_cocreate_sessions"]
        by_id = {item["id"]: item for item in sessions}
        by_id[ready["session"]["id"]].update({
            "state": "handoff_ready",
            "updated_at": "2026-08-12T08:03:00+00:00",
        })
        by_id[linked["session"]["id"]]["updated_at"] = (
            "2026-08-12T08:04:00+00:00"
        )
        by_id[draft["session"]["id"]]["updated_at"] = (
            "2026-08-12T08:02:00+00:00"
        )
        server.DB["creation_runs"].append({
            "id": 701,
            "user_id": self.user["id"],
            "group_buy_cocreate_session_id": linked["session"]["id"],
        })
        before = {
            key: copy.deepcopy(server.DB[key])
            for key in (
                "group_buy_cocreate_sessions",
                "group_buy_cocreate_messages",
                "group_buy_cocreate_revisions",
                "creation_runs",
                "jobs",
            )
        }

        result = self.handler.api_get(
            "/api/group-buy/co-creation-sessions",
            {"unfinished": ["1"], "limit": ["20"]},
        )

        self.assertEqual(
            [item["id"] for item in result["items"]],
            [ready["session"]["id"], draft["session"]["id"]],
        )
        self.assertEqual(result["items"][0]["display_status"], "awaiting_materials")
        self.assertEqual(result["items"][0]["action_label"], "继续选择素材")
        self.assertEqual(result["items"][0]["store_id"], self.store["id"])
        self.assertEqual(result["items"][0]["offer_id"], self.offer["id"])
        self.assertEqual(
            result["items"][0]["session_version"],
            ready["session"]["session_version"],
        )
        for key, snapshot in before.items():
            self.assertEqual(server.DB[key], snapshot)

        outsider = {
            **self.user,
            "id": 880,
            "account": "othermerchant",
            "role": "merchant",
        }
        server.DB["users"].append(outsider)
        outsider_result = server._InternalWorkflowHandler(outsider).api_get(
            "/api/group-buy/co-creation-sessions",
            {"unfinished": ["1"]},
        )
        self.assertEqual(outsider_result["items"], [])

        admin = next(
            item for item in server.DB["users"] if item["role"] == "admin"
        )
        with self.assertRaises(server.CreationRunStageError) as forbidden:
            server._InternalWorkflowHandler(admin).api_get(
                "/api/group-buy/co-creation-sessions",
                {"unfinished": ["1"]},
            )
        self.assertEqual(forbidden.exception.status, 403)

    def test_unfinished_session_list_validates_limit(self):
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_get(
                "/api/group-buy/co-creation-sessions",
                {"unfinished": ["1"], "limit": ["101"]},
            )
        self.assertEqual(raised.exception.code, "session_limit_invalid")

    def test_cancel_handoff_ready_requires_version_and_is_idempotent(self):
        created = self.create_session("cancel_api_create_001")
        ready = self.confirm_script(
            created, request_id="cancel_api_confirm_001"
        )
        path = (
            "/api/group-buy/co-creation-sessions/"
            f"{created['session']['id']}/cancel"
        )

        with self.assertRaises(server.CreationRunStageError) as missing:
            self.handler.api_post(path, {
                "request_id": "cancel_api_missing_version_001",
            })
        self.assertEqual(missing.exception.status, 400)
        self.assertEqual(missing.exception.code, "version_required")

        payload = {
            "request_id": "cancel_api_valid_001",
            "session_version": ready["session"]["session_version"],
        }
        with patch.object(server, "save_db", lambda db: None):
            cancelled = self.handler.api_post(path, payload)
            replay = self.handler.api_post(path, payload)

        self.assertEqual(cancelled["session"]["state"], "cancelled")
        self.assertFalse(cancelled["already_cancelled"])
        self.assertTrue(replay["idempotent_replay"])
        unfinished = self.handler.api_get(
            "/api/group-buy/co-creation-sessions", {"unfinished": ["1"]}
        )
        self.assertNotIn(
            created["session"]["id"],
            [item["id"] for item in unfinished["items"]],
        )

    def test_cancel_rejects_reverse_creation_run_and_other_owner(self):
        created = self.create_session("cancel_api_linked_create_001")
        session = created["session"]
        path = (
            "/api/group-buy/co-creation-sessions/"
            f"{session['id']}/cancel"
        )
        server.DB["creation_runs"].append({
            "id": 811,
            "user_id": self.user["id"],
            "group_buy_cocreate_session_id": session["id"],
            "status": "success",
        })

        with self.assertRaises(server.CreationRunStageError) as linked:
            self.handler.api_post(path, {
                "request_id": "cancel_api_linked_run_001",
                "session_version": session["session_version"],
            })
        self.assertEqual(linked.exception.status, 409)
        self.assertEqual(
            linked.exception.code, "creation_run_already_created"
        )
        self.assertEqual(
            linked.exception.payload["details"]["creation_run_id"], 811
        )
        self.assertEqual(
            server.DB["group_buy_cocreate_sessions"][0]["state"], "active"
        )

        outsider = {
            **self.user,
            "id": 881,
            "account": "cancelothermerchant",
            "role": "merchant",
        }
        server.DB["users"].append(outsider)
        with self.assertRaises(server.CreationRunStageError) as forbidden:
            server._InternalWorkflowHandler(outsider).api_post(path, {
                "request_id": "cancel_api_other_owner_001",
                "session_version": session["session_version"],
            })
        self.assertEqual(forbidden.exception.status, 404)
        self.assertEqual(forbidden.exception.code, "session_not_found")

    def test_ai_proposal_never_overwrites_until_applied(self):
        created = self.create_session()
        session = created["session"]
        current = created["current_revision"]

        def proposal_generator(payload):
            return {
                "response_type": "proposal",
                "reply": "我整理了一版完整建议。",
                "change_summary": "开头更直接",
                "proposal": copy.deepcopy(payload["current_draft"]),
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=proposal_generator,
            ),
        ):
            replied = self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "cocreate_message_001",
                    "client_message_id": "cocreate_client_001",
                    "content": "开头再直接一点",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                    "action": "rewrite",
                },
            )
        self.assertEqual(
            replied["current_revision"]["id"], current["id"]
        )
        self.assertEqual(replied["pending_revision"]["status"], "pending")
        self.assertEqual(server.DB["creation_runs"], [])

        with patch.object(server, "save_db", lambda db: None):
            applied = self.handler.api_post(
                (
                    f"/api/group-buy/co-creation-sessions/{session['id']}"
                    f"/revisions/{replied['pending_revision']['id']}/apply"
                ),
                {
                    "request_id": "cocreate_apply_001",
                    "base_revision": current["revision"],
                    "session_version": replied["session"]["session_version"],
                },
            )
        self.assertEqual(
            applied["current_revision"]["id"],
            replied["pending_revision"]["id"],
        )
        self.assertIsNone(applied["pending_revision"])
        self.assertEqual(
            applied["applied_sections"],
            ["dialogue", "visual", "meta"],
        )
        self.assertIsNone(applied["confirmation_user_message"])
        self.assertIsNone(applied["assistant_message"])

    def test_pending_draft_route_saves_working_copy_then_applies_without_video_side_effects(self):
        created = self.create_session("pending_route_create_001")
        session = created["session"]
        current = copy.deepcopy(created["current_revision"])

        def proposal_generator(payload):
            draft = copy.deepcopy(payload["current_draft"])
            draft["title"] = "AI 给出的待确认新稿"
            return {
                "response_type": "proposal",
                "reply": "我给出了一份完整新稿。",
                "change_summary": "形成待确认新稿",
                "proposal": draft,
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=proposal_generator,
            ),
        ):
            proposed = self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "pending_route_proposal_001",
                    "client_message_id": "pending_route_client_001",
                    "content": "先给我一份可以比较的新稿",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                },
            )

        source_pending = proposed["pending_revision"]
        edited = copy.deepcopy(source_pending["draft"])
        edited["title"] = "商家调整后的待确认新稿"
        balance_before = self.user["coin_balance"]
        side_effect_counts = {
            key: len(server.DB[key])
            for key in ("creation_runs", "video_plans", "jobs")
        }
        save_path = (
            f"/api/group-buy/co-creation-sessions/{session['id']}"
            f"/revisions/{source_pending['id']}/draft"
        )
        with (
            patch.object(server, "save_db", lambda db: None),
            self.assertRaises(server.CreationRunStageError) as mismatch,
        ):
            self.handler.api_put(save_path, {
                "request_id": "pending_route_mismatch_001",
                "revision_id": source_pending["id"] + 1,
                "draft": edited,
                "base_revision": current["revision"],
                "session_version": proposed["session"]["session_version"],
                "expected_pending_hash": source_pending["draft_hash"],
            })
        self.assertEqual(mismatch.exception.code, "revision_id_mismatch")
        with patch.object(server, "save_db", lambda db: None):
            saved = self.handler.api_put(save_path, {
                "request_id": "pending_route_save_001",
                "draft": edited,
                "base_revision": current["revision"],
                "session_version": proposed["session"]["session_version"],
                "expected_pending_hash": source_pending["draft_hash"],
            })

        self.assertEqual(saved["current_revision"], current)
        self.assertFalse(saved["unchanged"])
        self.assertNotEqual(
            saved["pending_revision"]["id"], source_pending["id"]
        )
        self.assertEqual(
            saved["pending_revision"]["source"], "manual_pending_edit"
        )
        restored = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{session['id']}", {}
        )
        self.assertEqual(
            restored["pending_revision"]["id"],
            saved["pending_revision"]["id"],
        )
        self.assertEqual(
            restored["pending_revision"]["draft"]["title"],
            "商家调整后的待确认新稿",
        )

        with patch.object(server, "save_db", lambda db: None):
            applied = self.handler.api_post(
                (
                    f"/api/group-buy/co-creation-sessions/{session['id']}"
                    f"/revisions/{saved['pending_revision']['id']}/apply"
                ),
                {
                    "request_id": "pending_route_apply_001",
                    "base_revision": current["revision"],
                    "session_version": saved["session"]["session_version"],
                },
            )
        self.assertEqual(
            applied["current_revision"]["id"],
            saved["pending_revision"]["id"],
        )
        self.assertIsNone(applied["pending_revision"])
        self.assertEqual(self.user["coin_balance"], balance_before)
        self.assertEqual(
            {
                key: len(server.DB[key])
                for key in ("creation_runs", "video_plans", "jobs")
            },
            side_effect_counts,
        )

    def test_discard_pending_route_is_hash_safe_persistent_and_idempotent(self):
        created = self.create_session("discard_route_create_001")
        session = created["session"]
        current = copy.deepcopy(created["current_revision"])

        def proposal_generator(payload):
            draft = copy.deepcopy(payload["current_draft"])
            draft["title"] = "准备放弃的 AI 新稿"
            return {
                "response_type": "proposal",
                "reply": "这份新稿等待确认。",
                "change_summary": "待确认新稿",
                "proposal": draft,
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=proposal_generator,
            ),
        ):
            proposed = self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "discard_route_proposal_001",
                    "client_message_id": "discard_route_client_001",
                    "content": "先给我一份新稿再决定",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                },
            )

        pending = proposed["pending_revision"]
        path = (
            f"/api/group-buy/co-creation-sessions/{session['id']}"
            f"/revisions/{pending['id']}/discard"
        )
        before = copy.deepcopy({
            "sessions": server.DB["group_buy_cocreate_sessions"],
            "revisions": server.DB["group_buy_cocreate_revisions"],
        })
        with (
            patch.object(server, "save_db", lambda db: None),
            self.assertRaises(server.CreationRunStageError) as wrong_hash,
        ):
            self.handler.api_post(path, {
                "request_id": "discard_route_bad_hash_001",
                "base_revision": current["revision"],
                "session_version": proposed["session"]["session_version"],
                "expected_pending_hash": "0" * 64,
            })
        self.assertEqual(
            wrong_hash.exception.code, "pending_draft_hash_conflict"
        )
        self.assertEqual(
            {
                "sessions": server.DB["group_buy_cocreate_sessions"],
                "revisions": server.DB["group_buy_cocreate_revisions"],
            },
            before,
        )

        payload = {
            "request_id": "discard_route_action_001",
            "base_revision": current["revision"],
            "session_version": proposed["session"]["session_version"],
            "expected_pending_hash": pending["draft_hash"],
        }
        balance_before = self.user["coin_balance"]
        with patch.object(server, "save_db", lambda db: None):
            discarded = self.handler.api_post(path, payload)
            replay = self.handler.api_post(path, payload)

        self.assertTrue(discarded["discarded"])
        self.assertEqual(
            discarded["discarded_revision"]["status"], "discarded"
        )
        self.assertEqual(discarded["current_revision"], current)
        self.assertIsNone(discarded["pending_revision"])
        self.assertTrue(replay["idempotent_replay"])
        restored = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{session['id']}", {}
        )
        self.assertIsNone(restored["pending_revision"])
        self.assertEqual(restored["current_revision"], current)
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(self.user["coin_balance"], balance_before)

    def test_auto_discussion_is_real_chat_and_does_not_create_pending(self):
        created = self.create_session("cocreate_auto_discussion_001")
        session = created["session"]
        current = created["current_revision"]

        def discussion_generator(payload):
            self.assertEqual(payload["action"], "auto")
            return {
                "response_type": "discussion",
                "reply": "现在最值得先聊清楚的是开头要抓哪类顾客。",
                # Even an over-eager model payload must not become a revision
                # when it classified the turn as discussion.
                "proposal": copy.deepcopy(payload["current_draft"]),
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=discussion_generator,
            ),
        ):
            replied = self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "cocreate_auto_discuss_msg_001",
                    "client_message_id": "cocreate_auto_discuss_client_001",
                    "content": "你觉得现在最该先改哪里？",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                },
            )

        self.assertEqual(replied["response_type"], "discussion")
        self.assertEqual(replied["assistant_message"]["kind"], "discussion")
        self.assertIsNone(replied["pending_revision"])
        self.assertIsNone(replied["proposal"])
        self.assertEqual(replied["current_revision"]["id"], current["id"])
        self.assertEqual(len(server.DB["group_buy_cocreate_revisions"]), 1)

    def test_auto_proposal_stays_pending_until_selected_track_is_applied(self):
        created = self.create_session("cocreate_auto_partial_001")
        session = created["session"]
        current = created["current_revision"]
        original = copy.deepcopy(current["draft"])
        suggested_dialogue = "上班肩颈容易紧，可以先了解这次到店团购。"
        suggested_visual = "镜头先落在安静整洁的真实门店入口"

        def proposal_generator(payload):
            self.assertEqual(payload["action"], "auto")
            draft = copy.deepcopy(payload["current_draft"])
            draft["title"] = "更直接的肩颈开场"
            draft["dialogue_segments"][0]["exact_text"] = suggested_dialogue
            draft["visual_beats"][0]["visual"] = suggested_visual
            return {
                "response_type": "proposal",
                "reply": "我整理了口播、画面和标题三处建议，你可以只同步需要的部分。",
                "change_summary": "开头更直接，并调整第一镜与标题",
                "proposal": draft,
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=proposal_generator,
            ),
        ):
            proposed = self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "cocreate_auto_proposal_msg_001",
                    "client_message_id": "cocreate_auto_proposal_client_001",
                    "content": "口播开头直接一点，第一镜也安静一点",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                },
            )

        self.assertEqual(proposed["assistant_message"]["kind"], "proposal")
        self.assertEqual(proposed["current_revision"]["id"], current["id"])
        self.assertEqual(
            proposed["current_revision"]["draft"], original
        )
        self.assertEqual(
            proposed["pending_revision"]["draft"]["visual_beats"][0]["visual"],
            suggested_visual,
        )

        with patch.object(server, "save_db", lambda db: None):
            applied = self.handler.api_post(
                (
                    f"/api/group-buy/co-creation-sessions/{session['id']}"
                    f"/revisions/{proposed['pending_revision']['id']}/apply"
                ),
                {
                    "request_id": "cocreate_partial_apply_001",
                    "base_revision": current["revision"],
                    "session_version": proposed["session"]["session_version"],
                    "sections": ["dialogue", "dialogue"],
                    "confirmation_message": "好，就这样",
                    "client_message_id": "cocreate_confirmation_client_001",
                },
            )

        applied_draft = applied["current_revision"]["draft"]
        self.assertEqual(applied["applied_sections"], ["dialogue"])
        self.assertEqual(
            applied_draft["dialogue_segments"][0]["exact_text"],
            suggested_dialogue,
        )
        self.assertEqual(applied_draft["visual_beats"], original["visual_beats"])
        self.assertEqual(applied_draft["visual_brief"], original["visual_brief"])
        self.assertEqual(applied_draft["title"], original["title"])
        self.assertIsNone(applied["pending_revision"])
        self.assertEqual(
            applied["confirmation_user_message"]["content"], "好，就这样"
        )
        self.assertEqual(
            applied["assistant_message"]["kind"], "sync_confirmation"
        )
        self.assertEqual(
            applied["assistant_message"]["content"], "已同步到左侧"
        )

        refreshed_messages = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
            {},
        )["items"]
        self.assertTrue(any(
            row.get("kind") == "confirmation"
            and row.get("content") == "好，就这样"
            for row in refreshed_messages
        ))
        self.assertTrue(any(
            row.get("kind") == "sync_confirmation"
            and row.get("content") == "已同步到左侧"
            for row in refreshed_messages
        ))

    def test_empty_sections_keeps_legacy_full_apply_behavior(self):
        created = self.create_session("cocreate_empty_sections_001")
        session = created["session"]
        current = created["current_revision"]

        def proposal_generator(payload):
            draft = copy.deepcopy(payload["current_draft"])
            draft["title"] = "整稿同步兼容测试"
            draft["dialogue_segments"][0]["exact_text"] = (
                "想找靠谱的肩颈舒缓，可以先看看这次到店团购。"
            )
            return {
                "response_type": "proposal",
                "reply": "这是一版完整建议。",
                "change_summary": "整稿兼容建议",
                "proposal": draft,
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=proposal_generator,
            ),
        ):
            proposed = self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "cocreate_empty_sections_msg_001",
                    "client_message_id": "cocreate_empty_sections_client_001",
                    "content": "请给我一版完整建议",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                },
            )

        with patch.object(server, "save_db", lambda db: None):
            applied = self.handler.api_post(
                (
                    f"/api/group-buy/co-creation-sessions/{session['id']}"
                    f"/revisions/{proposed['pending_revision']['id']}/apply"
                ),
                {
                    "request_id": "cocreate_empty_sections_apply_001",
                    "base_revision": current["revision"],
                    "session_version": proposed["session"]["session_version"],
                    "sections": [],
                },
            )

        self.assertEqual(
            applied["current_revision"]["id"],
            proposed["pending_revision"]["id"],
        )
        self.assertEqual(
            applied["applied_sections"], ["dialogue", "visual", "meta"]
        )
        self.assertEqual(
            applied["current_revision"]["draft"]["title"],
            "整稿同步兼容测试",
        )

    def test_failed_auto_turn_preserves_current_applied_script(self):
        created = self.create_session("cocreate_auto_failure_001")
        session = created["session"]
        current = copy.deepcopy(created["current_revision"])

        def failing_generator(payload):
            self.assertEqual(payload["action"], "auto")
            raise RuntimeError("provider unavailable")

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=failing_generator,
            ),
            self.assertRaises(server.GroupBuyCocreateError) as raised,
        ):
            self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "cocreate_auto_failure_msg_001",
                    "client_message_id": "cocreate_auto_failure_client_001",
                    "content": "帮我看看这一版还能怎么改",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                },
            )

        self.assertEqual(raised.exception.status, 503)
        self.assertEqual(raised.exception.code, "ai_generation_failed")
        refreshed = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{session['id']}", {}
        )
        self.assertEqual(refreshed["current_revision"]["id"], current["id"])
        self.assertEqual(refreshed["current_revision"]["draft"], current["draft"])
        self.assertIsNone(refreshed["pending_revision"])

    def test_async_chat_cancel_and_retry_do_not_duplicate_user_message(self):
        created = self.create_session("cocreate_async_api_create")
        session = created["session"]
        current = created["current_revision"]

        def proposal_generator(payload):
            return {
                "response_type": "proposal",
                "reply": "重试后已经整理好建议。",
                "change_summary": "异步重试建议",
                "proposal": copy.deepcopy(payload["current_draft"]),
            }

        path = (
            f"/api/group-buy/co-creation-sessions/{session['id']}/messages"
        )
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=proposal_generator,
            ),
            patch.object(
                server,
                "_submit_group_buy_cocreate_chat_operation",
                lambda _fn: None,
            ),
        ):
            accepted = self.handler.api_post(path, {
                "request_id": "cocreate_async_api_message",
                "client_message_id": "cocreate_async_api_client",
                "content": "请再整理一版完整建议",
                "base_revision": current["revision"],
                "session_version": session["session_version"],
            })
            self.assertEqual(accepted["operation"]["status"], "queued")
            self.assertEqual(
                accepted["active_chat_operation"]["status"], "queued"
            )

            cancelled = self.handler.api_post(
                (
                    f"/api/group-buy/co-creation-sessions/{session['id']}"
                    "/chat-operations/cocreate_async_api_message/cancel"
                ),
                {},
            )
            self.assertEqual(cancelled["operation"]["status"], "cancelled")
            self.assertIsNone(cancelled["active_chat_operation"])

            retried = self.handler.api_post(
                (
                    f"/api/group-buy/co-creation-sessions/{session['id']}"
                    "/chat-operations/cocreate_async_api_message/retry"
                ),
                {"request_id": "cocreate_async_api_retry"},
            )
            self.assertEqual(retried["operation"]["status"], "queued")
            self.assertEqual(
                retried["operation"]["retry_of_request_id"],
                "cocreate_async_api_message",
            )
            completed = server.create_group_buy_cocreate_service().run_chat_operation(
                user_id=self.user["id"],
                session_id=session["id"],
                request_id="cocreate_async_api_retry",
            )

        self.assertEqual(completed["operation"]["status"], "succeeded")
        roles = [
            row["role"] for row in server.DB["group_buy_cocreate_messages"]
            if row.get("session_id") == session["id"]
        ]
        self.assertEqual(roles, ["assistant", "user", "assistant"])

    def test_message_api_without_cursor_returns_latest_fifty(self):
        created = self.create_session("cocreate_recent_messages_create")
        session_id = created["session"]["id"]
        for index in range(60):
            server.DB["group_buy_cocreate_messages"].append({
                "id": server.next_id(
                    server.DB["group_buy_cocreate_messages"]
                ),
                "session_id": session_id,
                "user_id": self.user["id"],
                "request_id": f"recent_message_{index:02d}",
                "role": "assistant",
                "kind": "discussion",
                "content": f"最新历史回复 {index + 1}",
                "created_at": server.now(),
            })

        latest = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{session_id}/messages",
            {},
        )

        self.assertEqual(len(latest["messages"]), 50)
        self.assertEqual(
            latest["messages"][-1]["content"], "最新历史回复 60"
        )
        self.assertTrue(latest["has_older"])
        self.assertFalse(latest["has_more"])
        self.assertEqual(latest["items"], latest["messages"])

    def test_chat_and_apply_request_shapes_are_strictly_validated(self):
        created = self.create_session("cocreate_api_validation_001")
        session = created["session"]
        current = created["current_revision"]
        message_path = (
            f"/api/group-buy/co-creation-sessions/{session['id']}/messages"
        )
        common_message = {
            "request_id": "cocreate_api_validation_msg_001",
            "client_message_id": "cocreate_api_validation_client_001",
            "content": "先讨论一下开头",
            "base_revision": current["revision"],
            "session_version": session["session_version"],
        }

        with self.assertRaises(server.CreationRunStageError) as wrong_type:
            self.handler.api_post(message_path, {
                **common_message,
                "action": ["auto"],
            })
        self.assertEqual(wrong_type.exception.status, 400)
        self.assertEqual(
            wrong_type.exception.code, "message_action_invalid"
        )

        with self.assertRaises(server.CreationRunStageError) as unsupported:
            self.handler.api_post(message_path, {
                **common_message,
                "action": "merge",
            })
        self.assertEqual(unsupported.exception.status, 422)
        self.assertEqual(unsupported.exception.code, "message_action_invalid")

        def proposal_generator(payload):
            return {
                "response_type": "proposal",
                "reply": "给你一版建议。",
                "change_summary": "验证同步范围",
                "proposal": copy.deepcopy(payload["current_draft"]),
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=proposal_generator,
            ),
        ):
            proposed = self.post_chat_and_complete(
                message_path, common_message
            )
        apply_path = (
            f"/api/group-buy/co-creation-sessions/{session['id']}"
            f"/revisions/{proposed['pending_revision']['id']}/apply"
        )
        common_apply = {
            "request_id": "cocreate_api_validation_apply_001",
            "base_revision": current["revision"],
            "session_version": proposed["session"]["session_version"],
        }

        with self.assertRaises(server.CreationRunStageError) as bad_sections:
            self.handler.api_post(apply_path, {
                **common_apply,
                "sections": ["dialogue", "audio"],
            })
        self.assertEqual(bad_sections.exception.status, 400)
        self.assertEqual(bad_sections.exception.code, "apply_sections_invalid")

        with self.assertRaises(server.CreationRunStageError) as bad_confirmation:
            self.handler.api_post(apply_path, {
                **common_apply,
                "confirmation_message": 1,
            })
        self.assertEqual(bad_confirmation.exception.status, 400)
        self.assertEqual(
            bad_confirmation.exception.code,
            "confirmation_message_invalid",
        )

        with self.assertRaises(server.CreationRunStageError) as bad_client_id:
            self.handler.api_post(apply_path, {
                **common_apply,
                "confirmation_message": "好，就这样",
                "client_message_id": "short",
            })
        self.assertEqual(bad_client_id.exception.status, 400)
        self.assertEqual(
            bad_client_id.exception.code, "client_message_id_invalid"
        )
        refreshed = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{session['id']}", {}
        )
        self.assertEqual(refreshed["current_revision"]["id"], current["id"])
        self.assertEqual(
            refreshed["pending_revision"]["id"],
            proposed["pending_revision"]["id"],
        )

    def test_partial_apply_that_needs_new_duration_returns_422(self):
        created = self.create_session("cocreate_partial_meta_001")
        session = created["session"]
        current = copy.deepcopy(created["current_revision"])

        def longer_proposal_generator(payload):
            draft = copy.deepcopy(payload["current_draft"])
            draft["target_duration"] = 20
            draft["visual_beats"][-1]["end"] = 20
            draft["dialogue_segments"][-1]["end"] = 20
            return {
                "response_type": "proposal",
                "reply": "我把结尾放慢到 20 秒。",
                "change_summary": "延长结尾",
                "proposal": draft,
            }

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=longer_proposal_generator,
            ),
        ):
            proposed = self.post_chat_and_complete(
                f"/api/group-buy/co-creation-sessions/{session['id']}/messages",
                {
                    "request_id": "cocreate_partial_meta_msg_001",
                    "client_message_id": "cocreate_partial_meta_client_001",
                    "content": "把结尾放慢两秒",
                    "base_revision": current["revision"],
                    "session_version": session["session_version"],
                },
            )

        with (
            patch.object(server, "save_db", lambda db: None),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.handler.api_post(
                (
                    f"/api/group-buy/co-creation-sessions/{session['id']}"
                    f"/revisions/{proposed['pending_revision']['id']}/apply"
                ),
                {
                    "request_id": "cocreate_partial_meta_apply_001",
                    "base_revision": current["revision"],
                    "session_version": proposed["session"]["session_version"],
                    "sections": ["dialogue"],
                },
            )

        self.assertEqual(raised.exception.status, 422)
        self.assertEqual(
            raised.exception.code, "partial_apply_requires_meta"
        )
        refreshed = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{session['id']}", {}
        )
        self.assertEqual(refreshed["current_revision"]["id"], current["id"])
        self.assertEqual(refreshed["current_revision"]["draft"], current["draft"])
        self.assertEqual(
            refreshed["pending_revision"]["id"],
            proposed["pending_revision"]["id"],
        )

    def test_manual_draft_uses_cas_and_refresh_restores_it(self):
        created = self.create_session()
        current = created["current_revision"]
        draft = current["draft"]
        draft["dialogue_segments"][0]["exact_text"] = (
            "想找靠谱的到店服务，可以先看看光谷舒缓馆。"
        )
        with patch.object(server, "save_db", lambda db: None):
            saved = self.handler.api_put(
                f"/api/group-buy/co-creation-sessions/{created['session']['id']}/draft",
                {
                    "request_id": "cocreate_manual_001",
                    "base_revision": current["revision"],
                    "session_version": created["session"]["session_version"],
                    "draft": draft,
                },
            )
        restored = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{created['session']['id']}",
            {},
        )
        self.assertEqual(
            restored["current_revision"]["id"],
            saved["current_revision"]["id"],
        )
        self.assertEqual(
            restored["current_revision"]["draft"]["dialogue_segments"][0]["exact_text"],
            draft["dialogue_segments"][0]["exact_text"],
        )

    def test_flat_draft_api_accepts_and_restores_canonical_dual_track(self):
        created = self.create_session("cocreate_flat_dual_track_001")
        current = created["current_revision"]
        draft = current["draft"]
        with patch.object(server, "save_db", lambda db: None):
            saved = self.handler.api_put(
                f"/api/group-buy/co-creation-sessions/{created['session']['id']}/draft",
                {
                    "request_id": "cocreate_flat_dual_save_001",
                    "base_revision": current["revision"],
                    "session_version": created["session"]["session_version"],
                    "schema_version": 2,
                    "title": draft["title"],
                    "target_duration": draft["target_duration"],
                    "dialogue_segments": draft["dialogue_segments"],
                    "visual_brief": draft["visual_brief"],
                    "visual_beats": draft["visual_beats"],
                    "asset_requirements": draft["asset_requirements"],
                },
            )
        restored = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{created['session']['id']}",
            {},
        )
        self.assertEqual(
            restored["current_revision"]["draft"]["target_duration"],
            draft["target_duration"],
        )
        self.assertEqual(
            restored["current_revision"]["draft"]["visual_beats"],
            saved["current_revision"]["draft"]["visual_beats"],
        )
        self.assertEqual(
            restored["current_revision"]["draft"]["dialogue_segments"],
            saved["current_revision"]["draft"]["dialogue_segments"],
        )

    def test_unrepairable_historical_timeline_error_is_public_and_blocks_confirm(self):
        created = self.create_session("cocreate_bad_history_001")
        revision = server.DB["group_buy_cocreate_revisions"][0]
        revision["draft"]["schema_version"] = 2
        revision["draft"]["visual_beats"][1]["start"] += 1

        restored = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{created['session']['id']}",
            {},
        )
        error = restored["current_revision"]["timeline_upgrade_error"]
        self.assertEqual(error["error_code"], "visual_timeline_gap")
        self.assertEqual(server.DB["creation_runs"], [])

        with self.assertRaises(server.CreationRunStageError) as raised:
            self.confirm_script(
                created,
                request_id="cocreate_bad_history_confirm_001",
            )
        self.assertEqual(raised.exception.code, "visual_timeline_gap")
        self.assertEqual(server.DB["group_buy_director_plans"], [])
        self.assertEqual(server.DB["creation_runs"], [])

    def test_confirm_script_only_locks_script_and_creates_draft_director_plan(self):
        created = self.create_session()
        confirmed = self.confirm_script(created)

        self.assertEqual(confirmed["session"]["state"], "handoff_ready")
        self.assertEqual(confirmed["director_plan"]["status"], "draft")
        self.assertEqual(
            confirmed["execution_plan"]["estimated_coin_cost"],
            server.video_coin_cost_for_duration(
                confirmed["execution_plan"]["total_duration_seconds"]
            ),
        )
        self.assertEqual(
            confirmed["execution_plan"]["effective_required_asset_roles"],
            ["person", "voice", "scene"],
        )
        self.assertEqual(
            confirmed["execution_plan"]["adapter_warnings"], []
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["ad_ideas"], [])
        self.assertEqual(server.DB["ad_previews"], [])
        self.assertEqual(server.DB["video_plans"], [])
        self.assertEqual(server.DB["jobs"], [])
        self.assertIsNone(confirmed["handoff"]["creation_run_id"])

        replay = self.confirm_script(
            {
                **confirmed,
                "current_revision": created["current_revision"],
            },
            request_id="cocreate_confirm_replay_001",
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(
            replay["director_plan"]["id"], confirmed["director_plan"]["id"]
        )

    def test_process_skips_script_and_material_wait_after_final_confirmation(self):
        created = self.create_session()
        confirmed_script = self.confirm_script(
            created, request_id="cocreate_confirm_process_001"
        )
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            confirmed = self.confirm_director(
                confirmed_script,
                request_id="director_confirm_process_001",
            )
            run = server.DB["creation_runs"][0]
            statuses = []
            original_persist = server._persist_creation_run

            def record_status(target, status=None, **values):
                if status:
                    statuses.append(status)
                return original_persist(target, status, **values)

            with patch.object(server, "_persist_creation_run", record_status):
                server.process_creation_run(run["id"])

        # The provider-bound test references are deliverable, so the confirmed
        # run must proceed directly to submission instead of returning to
        # script or material selection.
        self.assertEqual(run["status"], "submitted")
        self.assertIsNone(run.get("error_message"))
        execution = confirmed_script["execution_plan"]
        self.assertEqual(run["target_duration"], execution["total_duration_seconds"])
        self.assertEqual(
            run["billing_authorization"]["max_video_coin_cost"],
            execution["estimated_coin_cost"],
        )
        script_json = run["selected_script_snapshot"]["script_json"]
        self.assertEqual(script_json["generation_mode"], "multi_clip")
        expected_draft = created["current_revision"]["draft"]
        creative_timeline = script_json["creative_timeline"]
        self.assertEqual(
            [
                (row["segment_id"], row["exact_text"], row["start"], row["end"])
                for row in creative_timeline["dialogue_segments"]
            ],
            [
                (row["segment_id"], row["exact_text"], row["start"], row["end"])
                for row in expected_draft["dialogue_segments"]
            ],
        )
        self.assertEqual(
            [
                (row["id"], row["start"], row["end"], row["visual"])
                for row in creative_timeline["visual_beats"]
            ],
            [
                (row["id"], row["start"], row["end"], row["visual"])
                for row in expected_draft["visual_beats"]
            ],
        )
        self.assertEqual(
            script_json["visual_beats"],
            creative_timeline["visual_beats"],
        )
        self.assertEqual(
            len(script_json["shots"]), execution["segment_count"]
        )
        self.assertEqual(
            sum(shot["duration"] for shot in script_json["shots"]),
            run["target_duration"],
        )
        for shot, technical in zip(
            script_json["shots"], execution["segments"], strict=True,
        ):
            self.assertEqual(
                shot["dialogue_segment_ids"],
                technical["dialogue_segment_ids"],
            )
            self.assertEqual(
                shot["visual_beat_ids"], technical["visual_beat_ids"]
            )
            self.assertEqual(shot["dialogue"], technical["dialogue"])
        self.assertEqual(
            script_json["asset_requirements"]["required_asset_roles"],
            ["person", "voice", "scene"],
        )
        self.assertNotIn("generating_scripts", statuses)
        self.assertNotIn("selecting_script", statuses)
        self.assertEqual(len(server.DB["ad_idea_batches"]), 0)
        self.assertEqual(len(server.DB["ad_previews"]), 1)
        preview = server.DB["ad_previews"][0]
        self.assertEqual(
            len((preview.get("prompt_compilation") or {}).get("requests") or []),
            execution["segment_count"],
        )
        self.assertEqual(
            preview["asset_plan"]["generation_mode"], "multi_clip"
        )
        self.assertIsNotNone(run["video_plan_id"])
        polled = self.handler.api_get(
            f"/api/group-buy/co-creation-sessions/{created['session']['id']}",
            {},
        )
        self.assertEqual(polled["handoff"]["stage"], "submitted")
        self.assertEqual(
            polled["handoff"]["creation_run_id"],
            confirmed["snapshot"]["session"]["creation_run_id"],
        )
        self.assertEqual(
            confirmed["session"]["creation_run_id"],
            confirmed["snapshot"]["session"]["creation_run_id"],
        )

    def test_director_replan_updates_plan_without_creating_run(self):
        confirmed = self.confirm_script(self.create_session())
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner", return_value=None,
            ),
        ):
            replanned = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/director-plan/replan"
                ),
                {
                    "request_id": "director_replan_api_001",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "instruction": "在完整句子处切段，结尾更从容",
                },
            )

        self.assertEqual(replanned["director_plan"]["version"], 2)
        self.assertEqual(replanned["director_plan"]["status"], "draft")
        self.assertEqual(
            replanned["execution_plan"]["effective_required_asset_roles"],
            ["person", "voice", "scene"],
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(
            replanned["snapshot"]["director_plan"]["version"], 2
        )
        self.assertEqual(replanned["session"]["id"], confirmed["session"]["id"])

        outsider = {
            **self.user,
            "id": 88,
            "account": "othermerchant",
            "role": "merchant",
        }
        server.DB["users"].append(outsider)
        with self.assertRaises(server.CreationRunStageError) as forbidden:
            server._InternalWorkflowHandler(outsider).api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/director-plan/replan"
                ),
                {
                    "request_id": "director_replan_owner_001",
                    "plan_id": director["id"],
                    "expected_version": 2,
                    "expected_plan_hash": replanned["execution_plan"]["plan_hash"],
                    "instruction": "调整分段",
                },
            )
        self.assertEqual(forbidden.exception.status, 404)

    def test_unsupported_ai_person_role_falls_back_before_user_confirmation(self):
        created = self.create_session("cocreate_identity_fallback_001")
        current = created["current_revision"]

        def unsafe_planner(payload):
            plan = payload["deterministic_plan"]
            plan["required_asset_roles"] = ["person"]
            return {"execution_plan": plan}

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_director_planner",
                return_value=unsafe_planner,
            ),
        ):
            confirmed = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{created['session']['id']}/confirm-script"
                ),
                {
                    "request_id": "cocreate_identity_confirm_001",
                    "revision": current["revision"],
                    "draft_hash": current["draft_hash"],
                    "session_version": created["session"]["session_version"],
                },
            )

        self.assertEqual(
            confirmed["director_plan"]["planner_source"], "deterministic"
        )
        self.assertEqual(
            confirmed["director_plan"]["planner_warning"],
            "ai_plan_rejected:required_asset_roles_changed",
        )
        self.assertEqual(
            confirmed["execution_plan"]["required_asset_roles"],
            ["person", "voice", "store_scene"],
        )

    def test_blocking_run_keeps_director_draft_and_returns_task_paths(self):
        confirmed = self.confirm_script(self.create_session())
        blocking = {
            "id": 901,
            "schema_version": 7,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "awaiting_materials",
            "stage_progress": {"percent": 55, "label": "等待素材"},
            "required_action": {
                "path": "/assets?kind=scene",
                "message": "请确认素材",
            },
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["creation_runs"].append(blocking)

        with self.assertRaises(server.CreationRunStageError) as raised:
            self.confirm_director(
                confirmed, request_id="director_confirm_blocked_001"
            )

        self.assertEqual(raised.exception.code, "creation_run_active")
        details = raised.exception.payload["details"]
        self.assertEqual(
            details["blocking_run"]["task_path"], "/jobs?run=901"
        )
        self.assertEqual(
            details["blocking_run"]["resume_path"], "/assets?kind=scene"
        )
        self.assertEqual(
            server.DB["group_buy_director_plans"][0]["status"], "draft"
        )
        self.assertEqual(len(server.DB["creation_runs"]), 1)

        server.DB["creation_runs"].remove(blocking)
        retried = self.confirm_director(
            confirmed, request_id="director_confirm_blocked_001"
        )
        self.assertEqual(retried["director_plan"]["status"], "confirmed")
        self.assertEqual(len(server.DB["creation_runs"]), 1)

    def test_director_cost_ceiling_is_checked_before_confirmation(self):
        confirmed = self.confirm_script(self.create_session())
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/director-plan/confirm"
                ),
                {
                    "request_id": "director_cost_too_low_001",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "max_video_coin_cost": execution["estimated_coin_cost"] - 1,
                },
            )
        self.assertEqual(raised.exception.code, "director_cost_not_authorized")
        self.assertEqual(
            server.DB["group_buy_director_plans"][0]["status"], "draft"
        )
        self.assertEqual(server.DB["creation_runs"], [])

    def test_run_creation_failure_rolls_director_confirmation_back(self):
        confirmed = self.confirm_script(self.create_session())
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "_create_group_buy_cocreate_run",
                side_effect=server.GroupBuyCocreateError(
                    "run_persistence_failed",
                    "成片任务保存失败",
                    status=500,
                ),
            ),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.confirm_director(
                confirmed,
                request_id="director_confirm_save_fail_001",
            )
        self.assertEqual(raised.exception.status, 500)
        self.assertEqual(
            server.DB["group_buy_director_plans"][0]["status"], "draft"
        )
        self.assertEqual(server.DB["creation_runs"], [])

    def test_director_40_seconds_uses_catalog_price_and_three_shots(self):
        created = self.create_session("cocreate_session_40s_001")
        current = created["current_revision"]
        draft = current["draft"]
        draft.pop("total_duration", None)
        draft["target_duration"] = 40
        visual_ranges = [(0, 10), (10, 20), (20, 30), (30, 40)]
        for beat, (start, end) in zip(draft["visual_beats"], visual_ranges):
            beat["start"], beat["end"] = start, end
        dialogue_ranges = [(0, 10), (14, 25), (30, 38)]
        for dialogue, (start, end) in zip(
            draft["dialogue_segments"], dialogue_ranges
        ):
            dialogue["start"], dialogue["end"] = start, end

        with patch.object(server, "save_db", lambda db: None):
            saved = self.handler.api_put(
                f"/api/group-buy/co-creation-sessions/{created['session']['id']}/draft",
                {
                    "request_id": "cocreate_save_40s_001",
                    "base_revision": current["revision"],
                    "session_version": created["session"]["session_version"],
                    "draft": draft,
                },
            )
        confirmed = self.confirm_script(
            saved,
            request_id="cocreate_confirm_40s_001",
        )
        self.assertEqual(confirmed["execution_plan"]["total_duration_seconds"], 40)
        self.assertEqual(
            confirmed["execution_plan"]["estimated_coin_cost"],
            server.video_coin_cost_for_duration(40),
        )

        handed_off = self.confirm_director(
            confirmed, request_id="director_confirm_40s_001"
        )
        run = server.DB["creation_runs"][0]
        shots = run["selected_script_snapshot"]["script_json"]["shots"]
        self.assertEqual(run["target_duration"], 40)
        self.assertEqual(len(shots), 3)
        self.assertEqual(sum(shot["duration"] for shot in shots), 40)
        self.assertTrue(all(4 <= shot["duration"] <= 15 for shot in shots))
        self.assertEqual(handed_off["director_plan"]["status"], "confirmed")

    def test_creation_runs_scope_all_and_production_progress_are_owner_scoped(self):
        other_store = {
            **self.store,
            "id": server.next_id(server.DB["stores"]),
            "name": "第二家门店",
        }
        server.DB["stores"].append(other_store)
        current_run = {
            "id": 911,
            "schema_version": 7,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "generating_media",
            "job_id": 921,
            "stage_progress": {"percent": 70, "label": "生成中"},
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        other_run = {
            **current_run,
            "id": 912,
            "store_id": other_store["id"],
            "job_id": None,
            "status": "awaiting_script_edit",
        }
        outsider_run = {
            **current_run,
            "id": 913,
            "user_id": 1,
            "job_id": None,
        }
        server.DB["creation_runs"].extend([
            current_run, other_run, outsider_run,
        ])
        server.DB["jobs"].append({
            "id": 921,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "template_id": 1,
            "status": "generating_shot_2",
            "shot_jobs": [
                {"order": 1, "duration": 10, "status": "success"},
                {"order": 2, "duration": 12, "status": "generating"},
                {"order": 3, "duration": 10, "status": "queued"},
            ],
            "created_at": server.now(),
        })
        stale_run = {
            **current_run,
            "id": 914,
            "job_id": 922,
        }
        server.DB["creation_runs"].append(stale_run)
        server.DB["jobs"].append({
            "id": 922,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "template_id": 1,
            "status": "success",
            "shot_jobs": [
                {"order": 1, "duration": 15, "status": "success"},
            ],
            "created_at": server.now(),
        })

        active_all = self.handler.api_get(
            "/api/creation-runs", {"scope": ["all"], "active": ["1"]}
        )
        current_only = self.handler.api_get("/api/creation-runs", {})
        all_stores = self.handler.api_get(
            "/api/creation-runs", {"scope": ["all"]}
        )
        detail = self.handler.api_get("/api/creation-runs/911", {})

        self.assertEqual(
            {row["id"] for row in current_only["items"]}, {911, 914}
        )
        self.assertEqual(
            {row["id"] for row in all_stores["items"]}, {911, 912, 914}
        )
        self.assertEqual(
            {row["id"] for row in active_all["items"]}, {911, 912}
        )
        progress = detail["production_progress"]
        self.assertEqual(set(progress), {
            "phase", "current_segment", "total_segments",
            "completed_segments", "segments", "compose_status",
        })
        self.assertTrue(all(
            set(row) == {"index", "duration_seconds", "status"}
            for row in progress["segments"]
        ))
        self.assertEqual(progress["phase"], "generating")
        self.assertEqual(progress["current_segment"], 2)
        self.assertEqual(progress["total_segments"], 3)
        self.assertEqual(progress["completed_segments"], 1)
        self.assertEqual(
            [row["status"] for row in progress["segments"]],
            ["success", "generating", "queued"],
        )

    def test_failed_and_unstarted_segments_resume_together_without_regenerating_success(self):
        job = {
            "id": 931,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "template_id": 1,
            "status": "failed",
            "shot_jobs": [
                {
                    "order": 1,
                    "duration": 10,
                    "status": "success",
                    "provider_job_id": "provider-success-1",
                    "retry_count": 0,
                },
                {
                    "order": 2,
                    "duration": 10,
                    "status": "failed",
                    "provider_job_id": "provider-failed-2",
                    "retry_count": 0,
                },
                {
                    "order": 3,
                    "duration": 10,
                    "status": "queued",
                    "retry_count": 0,
                },
            ],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server.threading, "Thread") as thread,
        ):
            self.handler.api_post(
                f"/api/video-jobs/{job['id']}/shots/2/retry", {}
            )

        self.assertEqual(job["shot_jobs"][0]["status"], "success")
        self.assertEqual(
            job["shot_jobs"][0]["provider_job_id"], "provider-success-1"
        )
        self.assertEqual(job["shot_jobs"][1]["status"], "queued")
        self.assertIsNone(job["shot_jobs"][1]["provider_job_id"])
        self.assertEqual(job["shot_jobs"][2]["status"], "queued")
        self.assertEqual(thread.call_args.kwargs["target"], server.process_job)
        self.assertEqual(thread.call_args.kwargs["args"], (job["id"],))

    def test_composition_retry_skips_all_successful_provider_segments(self):
        job = {
            "id": 932,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "template_id": 1,
            "status": "failed",
            "failure_stage": "composing",
            "plan_json": {"generation_mode": "multi_clip"},
            "started_at": server.now(),
            "shot_jobs": [
                {
                    "order": 1,
                    "duration": 10,
                    "status": "success",
                    "provider_job_id": "provider-success-1",
                    "result_url": "/data/videos/segment-1.mp4",
                    "cost": 1,
                },
                {
                    "order": 2,
                    "duration": 10,
                    "status": "success",
                    "provider_job_id": "provider-success-2",
                    "result_url": "/data/videos/segment-2.mp4",
                    "cost": 1,
                },
            ],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)
        with (
            tempfile.TemporaryDirectory() as video_dir,
            patch.object(server, "VIDEOS", Path(video_dir)),
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "generate_job_shot_once") as generate,
            patch.object(
                server,
                "compose_shots",
                return_value={"mode": "hard_concat", "source_count": 2},
            ) as compose,
            patch.object(server, "create_job_cover", return_value=None),
        ):
            server.process_job(job["id"])

        generate.assert_not_called()
        compose.assert_called_once()
        self.assertEqual(job["status"], "success")
        self.assertEqual(
            [shot["provider_job_id"] for shot in job["shot_jobs"]],
            ["provider-success-1", "provider-success-2"],
        )

    def test_assets_and_portrait_verifications_can_target_session_store(self):
        other_store = {
            **self.store,
            "id": server.next_id(server.DB["stores"]),
            "name": "旧会话门店",
        }
        server.DB["stores"].append(other_store)
        self.user["active_store_id"] = self.store["id"]
        other_asset = {
            "id": server.next_id(server.DB["assets"]),
            "store_id": other_store["id"],
            "kind": "person",
            "name": "旧会话店长",
            "url": "/data/uploads/old-session-person.png",
            "consent_checked": True,
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(other_asset)

        listed = self.handler.api_get(
            "/api/assets", {"store_id": [str(other_store["id"])]}
        )
        self.assertEqual(
            [item["id"] for item in listed["items"]], [other_asset["id"]]
        )

        with (
            tempfile.TemporaryDirectory() as upload_dir,
            patch.object(server, "UPLOADS", Path(upload_dir)),
            patch.object(server, "save_db", lambda db: None),
            patch.dict(
                os.environ,
                {"ASSET_STORAGE_PROVIDER": "local_tunnel"},
                clear=False,
            ),
        ):
            uploaded = self.handler.api_post(
                "/api/assets/scene",
                {
                    "store_id": other_store["id"],
                    "name": "旧会话护理室",
                    "scene_role": "service_room",
                    "image_data": (
                        "data:image/png;base64,"
                        + base64.b64encode(PNG_BYTES).decode("ascii")
                    ),
                },
            )
            self.assertTrue((Path(upload_dir) / Path(uploaded["url"]).name).is_file())
        self.assertEqual(uploaded["store_id"], other_store["id"])

        with patch.object(server, "save_db", lambda db: None):
            verification = self.handler.api_post(
                "/api/portrait-verifications",
                {
                    "store_id": other_store["id"],
                    "person_asset_id": other_asset["id"],
                    "subject_name": "旧会话店长",
                    "consent_confirmed": True,
                },
            )
        self.assertEqual(verification["store_id"], other_store["id"])
        verification_list = self.handler.api_get(
            "/api/portrait-verifications",
            {"store_id": [str(other_store["id"])]},
        )
        self.assertEqual(
            [item["id"] for item in verification_list["items"]],
            [verification["id"]],
        )

    def test_explicit_store_endpoints_reject_foreign_store(self):
        foreign_store = {
            **self.store,
            "id": server.next_id(server.DB["stores"]),
            "user_id": next(
                user["id"] for user in server.DB["users"]
                if user["account"] == "admin"
            ),
            "name": "其他账号门店",
        }
        server.DB["stores"].append(foreign_store)

        with self.assertRaises(server.CreationRunStageError) as assets_error:
            self.handler.api_get(
                "/api/assets", {"store_id": [str(foreign_store["id"])]}
            )
        self.assertEqual(assets_error.exception.status, 404)

        with self.assertRaises(server.CreationRunStageError) as verification_error:
            self.handler.api_get(
                "/api/portrait-verifications",
                {"store_id": [str(foreign_store["id"])]},
            )
        self.assertEqual(verification_error.exception.status, 404)

        with self.assertRaises(server.CreationRunStageError):
            self.handler.api_post(
                "/api/portrait-verifications",
                {
                    "store_id": foreign_store["id"],
                    "person_asset_id": 1,
                    "consent_confirmed": True,
                },
            )


if __name__ == "__main__":
    unittest.main()
