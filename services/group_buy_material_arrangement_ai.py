"""Narrow text-model adapter for group-buy material recommendations."""

from __future__ import annotations

import json

from services.text_model_client import config as text_model_config


_SYSTEM_PROMPT = """你是本地生活短视频的素材编排助手。画面时间轴、口播时间轴和技术生成分段均已确认。你只能从每个片段给出的候选场景 ID 中选择一张主场景，并用一句短理由说明。

硬规则：
1. 每个 segment_index 必须且只能返回一次；不得新增、删除或改写片段。
2. recommended_scene_asset_id 必须来自该片段 candidate_scenes 的 id；允许多个片段复用同一 ID。
3. 只能根据 visual_summary、素材 name 和 scene_role 判断；你没有看到图片内容，理由不得声称分析过画面像素、构图、人物外貌或装修质量。
4. 一个生成片段只能有一张主场景。若系统标注 mixed_scene_conflict，理由必须提醒用户确认取舍，不得声称一张图能完整覆盖多个空间。
5. 不判断哪个人物更上镜，不改人物与声音安排，不新增任何门店、服务或价格事实。
6. 只返回 JSON：{"segments":[{"segment_index":1,"recommended_scene_asset_id":123,"reason":"..."}]}。
"""


def generate_group_buy_material_arrangement(payload, *, chat_json_fn):
    response = chat_json_fn(
        [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    payload or {},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        ],
        max_tokens=1000,
        temperature=0.1,
        thinking_type="disabled",
        total_timeout_seconds=15,
        max_attempts=1,
    )
    content = response[0] if isinstance(response, tuple) else response
    if isinstance(content, dict):
        result = content
    else:
        raw = str(content or "").strip()
        if raw.startswith("```"):
            lines = raw.splitlines()
            raw = "\n".join(lines[1:-1]).strip() if len(lines) > 2 else ""
        result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("material arrangement response must be an object")
    return result


def build_group_buy_material_arrangement_planner(*, chat_json_fn):
    if not text_model_config().get("api_key"):
        return None

    def planner(payload):
        return generate_group_buy_material_arrangement(
            payload,
            chat_json_fn=chat_json_fn,
        )

    return planner

