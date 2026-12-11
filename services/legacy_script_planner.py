"""Generate production-ready short-video scripts with Volcengine and safe fallbacks."""

import json
import re

from services.text_model_client import chat_json, config as llm_config


DURATION_SHOT_COUNTS = {10: 1, 20: 3, 30: 4, 40: 5}


def _extract_json(text):
    text = str(text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    if not text.startswith("{"):
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            text = match.group(0)
    return json.loads(text)


def _split_text(text, count):
    text = re.sub(r"\s+", "", str(text or "").strip())
    parts = [x for x in re.split(r"(?<=[。！？!?；;])", text) if x]
    if len(parts) >= count:
        groups = [[] for _ in range(count)]
        sizes = [0] * count
        for part in parts:
            index = min(range(count), key=lambda x: sizes[x])
            groups[index].append(part)
            sizes[index] += len(part)
        return ["".join(x) for x in groups]
    width = max(1, (len(text) + count - 1) // count)
    return [text[i * width:(i + 1) * width] for i in range(count)]


def _fallback_content(template, store, brief, target_duration):
    project = store.get("main_project") or "护理项目"
    store_name = store.get("name") or "本店"
    if target_duration == 10:
        source = brief.strip() or template.get("script_text", "")
        dialogue = source[:40] or f"很多人只看项目名称，其实适合自己的节奏更重要。欢迎来{store_name}了解。"
        return {
            "title": f"{project}常见误区",
            "script_text": dialogue,
            "shots": [{
                "dialogue": dialogue,
                "shot_type": "门店服务环境中景缓慢推进到人物近景",
                "character_action": "人物进行轻量服务动作后自然看向镜头",
                "visual_prompt": "真实门店服务现场，单人自然讲解，镜头稳定缓慢推进",
            }],
        }
    shot_count = DURATION_SHOT_COUNTS.get(target_duration, 4)
    source = brief.strip() or template.get("script_text", "")
    default_lines = [
        f"很多人选择{project}时，只看项目名称和价格。",
        "但每个人的状态不同，适合的护理节奏也不一样。",
        "先了解需求，再决定服务内容，体验会更踏实。",
        f"把{project}放回真实需求里，选择才更清楚。",
        f"如果你还拿不准，欢迎来{store_name}当面咨询。",
    ]
    if len(source) >= 60:
        base = _split_text(source, shot_count)
    else:
        indexes = {3: [0, 2, 4], 4: [0, 1, 2, 4], 5: [0, 1, 2, 3, 4]}.get(shot_count, [0, 1, 2, 4])
        base = [default_lines[index] for index in indexes]
    shot_specs = [
        ("人物近景钩子", "人物看向镜头提出常见误区"),
        ("服务环境中景", "人物边整理用品边解释原因"),
        ("护理细节特写", "展示规范服务细节并补充建议"),
        ("人物与产品关系中景", "人物用一个清楚动作说明选择依据"),
        ("人物与门店环境中景", "人物自然收束并邀请到店咨询"),
    ]
    spec_indexes = {3: [0, 2, 4], 4: [0, 1, 2, 4], 5: [0, 1, 2, 3, 4]}.get(shot_count, [0, 1, 2, 4])
    selected_specs = [shot_specs[index] for index in spec_indexes]
    return {
        "title": f"{project}选择建议",
        "script_text": "".join(base),
        "shots": [
            {
                "dialogue": base[index][:32],
                "shot_type": selected_specs[index][0],
                "character_action": selected_specs[index][1],
                "visual_prompt": "真实门店商业短视频，单人出镜，光线自然，动作克制",
            }
            for index in range(shot_count)
        ],
    }


def _call_text_model(template, store, brief, target_duration):
    api_key = llm_config()["api_key"]
    if not api_key:
        raise RuntimeError("未配置火山文本模型 API Key")
    shot_count = DURATION_SHOT_COUNTS.get(target_duration, 4)
    per_shot_chars = 40 if shot_count == 1 else 30
    prompt = f"""
请为实体门店生成一条可直接交给视频模型执行的中文竖屏短视频脚本。

门店：{store.get('name', '本店')}
行业：{store.get('industry', template.get('industry', '美业'))}
主推项目：{store.get('main_project', '')}
门店简介：{store.get('description', '')}
模板名称：{template.get('title', '')}
模板类型：{template.get('video_type', '')}
参考文案或创作要求：{brief or template.get('script_text', '')}
目标时长：{target_duration} 秒
镜头数量：严格 {shot_count} 个

要求：
1. 前两秒必须有明确问题或反常识钩子。
2. 每镜台词不超过 {per_shot_chars} 个中文字，使用自然口语短句。
3. 不承诺疗效，不使用“根治、永久、百分百、无副作用、立即见效”。
4. 只安排一个主要出镜人物，门店场景真实自然。
5. 最后一镜自然邀请咨询，避免强迫购买。
6. visual_prompt 只描述画面、景别、运镜和光线，不包含字幕文字。

只返回 JSON：
{{
  "title": "视频标题",
  "script_text": "完整口播",
  "shots": [
    {{"dialogue":"本镜台词","shot_type":"景别和运镜","character_action":"人物动作","visual_prompt":"画面提示词"}}
  ]
}}
""".strip()
    messages = [
            {"role": "system", "content": "你是实体门店短视频编导，只输出严格 JSON。"},
            {"role": "user", "content": prompt},
    ]
    content, _ = chat_json(messages, max_tokens=1400, temperature=0.65)
    return _extract_json(content)


def generate_script_content(template, store, brief, target_duration):
    target_duration = int(target_duration)
    if target_duration not in DURATION_SHOT_COUNTS:
        target_duration = 30
    warning = None
    try:
        content = _call_text_model(template, store, brief, target_duration)
        source = "volcengine"
    except Exception as exc:
        content = _fallback_content(template, store, brief, target_duration)
        source = "fallback"
        warning = str(exc)[:300]
    expected = DURATION_SHOT_COUNTS[target_duration]
    shots = content.get("shots") if isinstance(content, dict) else None
    if not isinstance(shots, list) or len(shots) != expected:
        content = _fallback_content(template, store, brief, target_duration)
        source = "fallback"
        warning = warning or "火山文本模型返回的镜头数量不符合要求"
    for shot in content["shots"]:
        for key in ("dialogue", "shot_type", "character_action", "visual_prompt"):
            shot[key] = str(shot.get(key, "")).strip()
    content["script_text"] = "".join(x["dialogue"] for x in content["shots"])
    return content, source, warning
