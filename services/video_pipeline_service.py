"""Video analysis, planning and FFmpeg composition helpers for the MVP."""

import json
import subprocess
import sys
from pathlib import Path

from services.edit_plan_service import (
    validate_edit_plan,
)


REFERENCE_TRANSCRIPTS = {
    "13426851628021243": (
        "你们家做的仪器是一客一换吗？我们家给你做完护理后，仪器都会换了再买新的，"
        "包括给你做脸的美容师，还有给你做护理的包房。我们家都是一客一换的。"
    )
}


def run(command, timeout=120):
    completed = subprocess.run(
        command,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    return completed.stdout


def media_metadata(path):
    raw = run([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ])
    data = json.loads(raw)
    video = next((x for x in data.get("streams", []) if x.get("codec_type") == "video"), {})
    audio = next((x for x in data.get("streams", []) if x.get("codec_type") == "audio"), {})
    return {
        "duration": round(float((data.get("format") or {}).get("duration") or 0), 2),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": video.get("avg_frame_rate") or video.get("r_frame_rate") or "",
        "video_codec": video.get("codec_name") or "",
        "audio_codec": audio.get("codec_name") or "",
        "has_audio": bool(audio),
    }


def extract_keyframes(video_path, output_dir, count=8):
    metadata = media_metadata(video_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    duration = max(metadata["duration"], 1)
    times = [duration * (i + 0.5) / count for i in range(count)]
    urls = []
    for index, timestamp in enumerate(times, 1):
        target = output_dir / f"frame-{index:02d}.jpg"
        run([
            "ffmpeg", "-v", "error", "-y", "-ss", f"{timestamp:.3f}",
            "-i", str(video_path), "-frames:v", "1", "-vf", "scale=360:-2",
            str(target),
        ])
        urls.append(target.name)
    audio_path = output_dir / "audio.wav"
    try:
        run([
            "ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-vn",
            "-ac", "1", "-ar", "16000", str(audio_path),
        ])
    except subprocess.CalledProcessError:
        audio_path = None
    return metadata, urls, audio_path


def generate_video_cover(
    video_path,
    output_path,
    *,
    width=600,
    height=800,
    seek_seconds=0.2,
    timeout=20,
):
    """Extract a centered 3:4 JPEG cover without leaving partial files."""
    video_path = Path(video_path)
    output_path = Path(output_path)
    if not video_path.is_file():
        raise FileNotFoundError(f"视频文件不存在：{video_path}")
    if width <= 0 or height <= 0:
        raise ValueError("封面尺寸必须大于 0")
    if timeout <= 0:
        raise ValueError("封面生成超时必须大于 0")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_name(
        f".{output_path.stem}.tmp{output_path.suffix}"
    )
    crop_filter = (
        f"scale={int(width)}:{int(height)}:"
        "force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={int(width)}:{int(height)},setsar=1"
    )
    attempts = [max(0.0, float(seek_seconds))]
    if attempts[0] > 0:
        attempts.append(0.0)

    last_error = None
    try:
        for timestamp in attempts:
            try:
                run([
                    "ffmpeg", "-v", "error", "-y",
                    "-ss", f"{timestamp:.3f}",
                    "-i", str(video_path),
                    "-frames:v", "1",
                    "-vf", crop_filter,
                    "-q:v", "3",
                    str(temporary_path),
                ], timeout=timeout)
                if (
                    not temporary_path.is_file()
                    or temporary_path.stat().st_size <= 0
                ):
                    raise RuntimeError("FFmpeg 未生成有效封面文件")
                temporary_path.replace(output_path)
                return output_path
            except (
                OSError,
                RuntimeError,
                subprocess.CalledProcessError,
                subprocess.TimeoutExpired,
            ) as exc:
                last_error = exc
                temporary_path.unlink(missing_ok=True)
        raise RuntimeError("无法从成片中提取封面") from last_error
    finally:
        temporary_path.unlink(missing_ok=True)


def benchmark_analysis(benchmark, video_path, frames_dir):
    metadata, frame_names, audio_path = extract_keyframes(video_path, frames_dir)
    stems = [video_path.stem, Path(benchmark.get("original_name", "")).stem]
    matched_stem = next((stem for stem in stems if stem in REFERENCE_TRANSCRIPTS), None)
    transcript = REFERENCE_TRANSCRIPTS.get(matched_stem, benchmark.get("transcript", "").strip())
    transcript_status = "reference_verified" if matched_stem else "needs_review"
    return {
        "analysis_version": 1,
        "video_type": "服务现场知识讲解",
        "story_type": "真实服务场景 + 误区提问 + 专业解释 + 到店引导",
        "hook": "用顾客经常提出的问题开场",
        "summary": "单人物、单门店场景，适合压缩为两个五秒镜头，是首版低难度模板。",
        "metadata": metadata,
        "transcript": transcript,
        "transcript_status": transcript_status,
        "operator_notes": benchmark.get("operator_notes", ""),
        "keyframes": frame_names,
        "audio_extracted": bool(audio_path),
        "required_assets": ["person", "scene"],
        "difficulty": "low",
        "shots": [
            {
                "order": 1,
                "duration": 5,
                "shot_type": "门店服务环境中景，轻微推进",
                "character_action": "技师自然整理用品或进行轻量服务动作，提出常见误区",
                "dialogue_template": "很多人以为……其实更应该先看……",
                "scene_role": "护理房或咨询区",
                "required_assets": ["person", "scene"],
            },
            {
                "order": 2,
                "duration": 5,
                "shot_type": "人物近景与服务细节，稳定镜头",
                "character_action": "人物给出一条克制建议并自然看向镜头",
                "dialogue_template": "真正重要的是……可以先到店了解自己的情况。",
                "scene_role": "同一门店空间",
                "required_assets": ["person", "scene"],
            },
        ],
        "script_rules": {
            "max_chars": 58,
            "tone": "专业、自然、可信、不过度营销",
            "ending": "邀请到店咨询，不承诺效果",
        },
        "postprocess": {
            "captions": "白字黑描边，两行以内",
            "transition": "0.2 秒柔和叠化",
            "cta": "最后 1.5 秒显示门店名称与咨询提示",
        },
        "safety": {
            "risk_level": "medical_sensitive",
            "forbidden_claims": ["根治", "永久", "百分百有效", "立即见效", "无副作用"],
        },
    }


def template_from_analysis(benchmark, analysis, template_id, timestamp):
    default_script = "很多人做护理只看项目名称，其实更重要的是先了解自己的状态。适合自己的护理节奏，才更安心。欢迎到店咨询。"
    payload = {
        "format_version": 1,
        "source_benchmark_ids": [benchmark["id"]],
        "aspect_ratio": "9:16",
        "target_duration": 10,
        "story_type": analysis["story_type"],
        "difficulty": analysis["difficulty"],
        "hook": analysis["hook"],
        "script_rules": analysis["script_rules"],
        "shots": analysis["shots"],
        "postprocess": analysis["postprocess"],
        "safety": analysis["safety"],
    }
    return {
        "id": template_id,
        "title": "服务现场拆误区",
        "industry": benchmark.get("industry") or "美业",
        "video_type": "服务讲解",
        "script_text": default_script,
        "prompt_template": "真实门店服务现场，人物自然专业，柔和室内光，中景缓慢推进，避免夸张表演",
        "risk_level": analysis["safety"]["risk_level"],
        "status": "draft",
        "version": 1,
        "source_benchmark_id": benchmark["id"],
        "template_json": payload,
        "created_at": timestamp,
        "updated_at": timestamp,
    }


def _director_reference_bindings(
    *,
    presenter_mode,
    person,
    scene,
    product,
):
    """Describe references in the exact order sent to Seedance."""
    bindings = []
    if presenter_mode in ("platform", "own") and person:
        bindings.append(
            "真实出镜人物，只约束人物身份、外貌、发型和服装"
        )
    if scene:
        bindings.append(
            "真实门店场景，只约束空间布局、光线和主要陈设"
        )
    if product:
        bindings.append(
            "真实产品或仪器，只约束外观、包装、颜色和材质"
        )
    return [
        f"图片{index}={description}"
        for index, description in enumerate(bindings, 1)
    ]


def _build_director_seedance_prompt(
    source,
    *,
    index,
    duration,
    presenter_mode,
    person,
    scene,
    product,
):
    """Compile one concise, material-grounded Seedance 2.0 director prompt.

    The locked dialogue is written once into this compiled prompt. The provider
    only appends model request parameters for this route.
    """
    bindings = _director_reference_bindings(
        presenter_mode=presenter_mode,
        person=person,
        scene=scene,
        product=product,
    )
    binding_text = "；".join(bindings) if bindings else "本段没有绑定参考图"
    visual = str(
        source.get("visual")
        or source.get("visual_prompt")
        or source.get("shot_type")
        or "真实门店空间与服务细节"
    ).strip()
    action = str(
        source.get("task_action")
        or source.get("character_action")
        or "完成一个自然、连续、可执行的主体动作"
    ).strip()
    camera = str(
        source.get("camera_plan")
        or source.get("shot_type")
        or "稳定机位，克制推进"
    ).strip()
    dialogue = str(source.get("dialogue") or "").strip()

    if presenter_mode == "none":
        subject_rule = (
            "主体只使用已绑定的产品、仪器与门店空间。"
            if product else
            "主体只使用门店空间、陈设、流程痕迹与光影，不新增产品或仪器。"
        )
        negative_rule = "不出现人物、手部、身体、人影或人体局部"
    elif presenter_mode == "generated":
        subject_rule = "只保留同一位 AI 生成的主要人物与已绑定的真实素材。"
        negative_rule = "不新增第二个主要人物"
    else:
        subject_rule = "只保留图片中已绑定的主要人物与真实素材。"
        negative_rule = "不改变人物身份，不新增额外人物"

    transition = str(source.get("transition") or "").strip().lower()
    transition_rule = {
        "hard_cut": "动作与构图自然收束，供后期直接切换",
        "cut": "动作与构图自然收束，供后期直接切换",
        "match_cut": "保持主体位置与运动方向稳定，供后期匹配切换",
        "fade": "画面自然收束，供后期柔和过渡",
        "crossfade": "画面自然收束，供后期柔和过渡",
    }.get(transition, "动作与构图自然收束，供后期衔接")
    locked_images = "、".join(
        f"图片{index}" for index in range(1, len(bindings) + 1)
    )
    continuity_basis = locked_images or "本段已确认的画面约束"

    return "\n".join([
        f"任务：生成团购引流成片的第{index}段，真实、自然、可直接拼接。",
        f"素材绑定：{binding_text}。",
        (
            f"镜头：本段0–{duration}秒为单一连续镜头；画面意图：{visual}；"
            f"主体动作：{action}；摄影：{camera}。"
        ),
        (
            f"空间与声音：{subject_rule}保留克制的真实环境声；"
            f"画外音逐字说一次，不增删、不重复：{dialogue}"
        ),
        (
            f"跨段连续性：仅以{continuity_basis}为依据，保持空间、主体外观、"
            f"光线、色调和运动方向一致；{transition_rule}。"
        ),
        (
            f"禁项：{negative_rule}；不引入未绑定素材；不生成字幕、价格、"
            "二维码、水印或可读屏幕文字；不做多镜头蒙太奇或夸张运镜。"
        ),
    ])


def build_video_plan(template, store, person, scene, generated_content, plan_id, user_id, timestamp, model_profile, target_duration=10, planner_source="fallback", planner_warning=None, product=None, presenter_mode="platform", require_product_for_no_people=True):
    presenter_mode = str(presenter_mode or "platform").strip().lower()
    if presenter_mode not in ("platform", "own", "generated", "none"):
        raise ValueError("请选择平台人物、商家真人、AI 生成人物或无人物出镜")
    if presenter_mode == "none" and require_product_for_no_people and not product:
        raise ValueError("无人物出镜必须选择产品或仪器素材")
    if presenter_mode in ("platform", "own") and not person:
        raise ValueError("请选择有效的人物素材")
    content_shots = generated_content.get("shots") or []
    target_duration = int(target_duration or 10)
    explicit_segment_plan = bool(
        content_shots and all(x.get("duration") for x in content_shots)
    )
    if (
        target_duration not in (10, 12, 15, 20, 30, 40)
        and not (
            explicit_segment_plan
            and 15 <= target_duration <= 45
        )
    ):
        target_duration = 10
    if explicit_segment_plan:
        durations = [int(x.get("duration") or 5) for x in content_shots]
    elif target_duration == 12:
        durations = [4, 4, 4]
    elif target_duration == 15:
        durations = [5, 5, 5]
    elif target_duration == 20:
        durations = [7, 7, 6]
    elif target_duration == 30:
        durations = [8, 8, 7, 7]
    elif target_duration == 40:
        durations = [8, 8, 8, 8, 8]
    else:
        durations = [10]
    if len(content_shots) != len(durations):
        raise ValueError("脚本镜头数量与目标时长不匹配")
    if any(duration < 4 or duration > 15 for duration in durations):
        raise ValueError("每个生成镜头必须在 4～15 秒之间")
    if sum(durations) != target_duration:
        if target_duration in (12, 15) or generated_content.get("content_mode"):
            raise ValueError("脚本镜头时长之和必须等于目标时长")
        # Compatibility for saved advanced-creation plans that historically
        # derived their total from the persisted shot list.
        target_duration = sum(durations)

    shots = []
    for index, duration in enumerate(durations, 1):
        source = content_shots[index - 1]
        dialogue = str(source.get("dialogue", "")).strip()
        if presenter_mode == "none":
            scene_instruction = (
                "保持产品外观、包装、颜色和材质一致。"
                if product else
                "保持空间、象征物和主要视觉关系连续。"
            )
            if scene:
                scene_instruction += "保持门店空间布局、光线和主要陈设一致。"
            prompt = (
                f"9:16 真实产品与门店展示短视频，第 {index} 镜。{source.get('shot_type', '')}。"
                f"画面动作：{source.get('task_action') or '产品保持静置，通过稳定镜头展示外观与关键细节'}。"
                f"{scene_instruction}画面要求：{source.get('visual_prompt') or source.get('visual') or ''}。"
                "口播仅作为画外音；画面中不得出现人物、真人手部或身体，也不得出现人影或人体局部。"
                "光线柔和，不生成字幕、标识、二维码或水印。"
            )
            reference_assets = (
                ([scene["id"]] if scene else [])
                + ([product["id"]] if product else [])
            )
        elif presenter_mode == "generated":
            scene_instruction = "保持同一位 AI 生成人物的外貌、发型、服装与气质连续。"
            if scene:
                scene_instruction += "保持门店空间布局、光线和主要陈设一致。"
            prompt = (
                f"9:16 真实门店短视频，第 {index} 镜。{source.get('shot_type', '')}。"
                f"人物动作：{source.get('character_action', '')}。{scene_instruction}"
                f"画面要求：{source.get('visual_prompt') or source.get('visual') or ''}。"
                "画面只出现一个主要人物，不绑定真人身份；动作自然克制，不生成字幕、标识、二维码或额外人物。"
            )
            reference_assets = ([scene["id"]] if scene else []) + ([product["id"]] if product else [])
        else:
            scene_instruction = "保持人物身份一致，门店环境可根据行业和门店资料自然生成。"
            if scene:
                scene_instruction = "保持人物身份和门店布局一致。"
            prompt = (
                f"9:16 真实门店短视频，第 {index} 镜。{source.get('shot_type', '')}。"
                f"人物动作：{source.get('character_action', '')}。{scene_instruction}"
                f"画面要求：{source.get('visual_prompt') or source.get('visual') or ''}。"
                "动作自然克制，光线柔和，不生成字幕、标识、二维码或额外人物。"
            )
            reference_assets = [person["id"]] + ([scene["id"]] if scene else []) + ([product["id"]] if product else [])

        is_director_confirmed = (
            source.get("storyboard_stage") == "director_confirmed"
        )
        if is_director_confirmed:
            prompt = _build_director_seedance_prompt(
                source,
                index=index,
                duration=duration,
                presenter_mode=presenter_mode,
                person=person,
                scene=scene,
                product=product,
            )

        shot = {
            "id": index,
            "order": index,
            "duration": duration,
            "dialogue": dialogue,
            "shot_type": source.get("shot_type", "中景"),
            "character_action": source.get("character_action", "自然讲解"),
            "prompt": prompt,
            "reference_assets": reference_assets,
        }
        if is_director_confirmed and "source_policy" in source:
            shot["source_policy"] = source.get("source_policy")
        shots.append(shot)
    unit_price = model_profile.get("unit_price_720p")
    try:
        estimated_unit_price = float(unit_price) if unit_price is not None else 0.0
    except (TypeError, ValueError):
        estimated_unit_price = 0.0
    return {
        "id": plan_id,
        "user_id": user_id,
        "store_id": store["id"],
        "template_id": template["id"],
        "template_version": template.get("version", 1),
        "presenter_mode": presenter_mode,
        "person_asset_id": person["id"] if person else None,
        "scene_asset_id": scene["id"] if scene else None,
        "product_asset_id": product["id"] if product else None,
        "title": str(generated_content.get("title", template.get("title", "短视频"))),
        "script_text": "".join(x["dialogue"] for x in shots),
        "aspect_ratio": "9:16",
        "target_duration": target_duration,
        "generation_mode": "single_clip" if len(shots) == 1 else "multi_clip",
        "shots": shots,
        "model_profile_json": model_profile,
        "planner_source": planner_source,
        "planner_warning": planner_warning,
        "estimated_cost": round(sum(durations) * estimated_unit_price, 2),
        "status": "draft",
        "created_at": timestamp,
    }


def has_audio(path):
    raw = run([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=index", "-of", "csv=p=0", str(path),
    ])
    return bool(raw.strip())


def render_caption_png(output_path, text, kind="caption"):
    script = (
        Path(__file__).resolve().parents[1]
        / "tools"
        / "render_caption.py"
    )
    run([sys.executable, str(script), str(output_path), kind, str(text)], timeout=120)


def _price_card_text(overlay):
    lines = []
    title = str(overlay.get("title") or "").strip()
    original_price = str(overlay.get("original_price") or "").strip()
    deal_price = str(overlay.get("deal_price") or "").strip()
    disclaimer = str(overlay.get("disclaimer") or "").strip()
    if title:
        lines.append(title)
    if deal_price:
        lines.append(f"团购价 {deal_price}")
    if original_price:
        lines.append(f"门市价 {original_price}")
    if disclaimer:
        lines.append(disclaimer)
    return "\n".join(lines)


def _cta_card_text(cta):
    return "\n".join(
        value for value in (
            str(cta.get("title") or "").strip(),
            str(cta.get("text") or "").strip(),
        )
        if value
    )


def _legacy_overlay_specs(output_path, shots, store_name, transition):
    specs = []
    cursor = 0.0
    for index, shot in enumerate(shots):
        dialogue = str(shot.get("dialogue") or "").strip()
        duration = float(shot.get("duration", 5))
        if dialogue:
            specs.append({
                "path": output_path.with_name(
                    f"{output_path.stem}-caption-{index + 1}.png"
                ),
                "kind": "caption",
                "text": dialogue,
                "start": cursor + 0.2,
                "end": cursor + duration - 0.2,
                "position": "(W-w)/2:H-h-105",
            })
        cursor += duration - (transition if index < len(shots) - 1 else 0)
    total_duration = cursor
    specs.append({
        "path": output_path.with_name(f"{output_path.stem}-cta.png"),
        "kind": "cta",
        "text": f"{store_name} · 欢迎预约到店咨询",
        "start": max(0.0, total_duration - 1.5),
        "end": max(0.0, total_duration - 0.06),
        "position": "(W-w)/2:H-h-42",
    })
    return specs


def _edit_overlay_specs(output_path, shots, edit_plan, transition):
    specs = []
    rows = {
        int(row.get("shot_order") or 0): row
        for row in edit_plan.get("shots") or []
    }
    cursor = 0.0
    overlay_index = 0
    for index, shot in enumerate(shots):
        order = int(shot.get("order") or shot.get("id") or index + 1)
        duration = float(shot.get("duration", 5))
        row = rows[order]
        for cue in row.get("caption_cues") or []:
            overlay_index += 1
            specs.append({
                "path": output_path.with_name(
                    f"{output_path.stem}-overlay-{overlay_index}-caption.png"
                ),
                "kind": "caption",
                "text": cue["text"],
                "start": cursor + float(cue["start"]),
                "end": cursor + float(cue["end"]),
                "position": "(W-w)/2:H-h-105",
            })
        for overlay in row.get("overlays") or []:
            if overlay.get("type") != "price":
                continue
            overlay_index += 1
            specs.append({
                "path": output_path.with_name(
                    f"{output_path.stem}-overlay-{overlay_index}-price.png"
                ),
                "kind": "price",
                "text": _price_card_text(overlay),
                "start": cursor + float(overlay["start"]),
                "end": cursor + float(overlay["end"]),
                "position": "(W-w)/2:90",
            })
        cursor += duration - (transition if index < len(shots) - 1 else 0)

    cta = edit_plan.get("cta")
    if cta:
        cta_order = int(cta["shot_order"])
        cta_cursor = 0.0
        for index, shot in enumerate(shots):
            order = int(shot.get("order") or shot.get("id") or index + 1)
            if order == cta_order:
                break
            cta_cursor += float(shot.get("duration", 5)) - transition
        overlay_index += 1
        specs.append({
            "path": output_path.with_name(
                f"{output_path.stem}-overlay-{overlay_index}-cta.png"
            ),
            "kind": "cta",
            "text": _cta_card_text(cta),
            "start": cta_cursor + float(cta["start"]),
            "end": cta_cursor + float(cta["end"]),
            "position": "(W-w)/2:70",
        })
    return specs


def compose_shots(
    shot_paths,
    shots,
    output_path,
    store_name,
    transition=0.2,
    edit_plan=None,
    bgm_path=None,
):
    if not shot_paths or len(shot_paths) != len(shots):
        raise ValueError("镜头文件数量与计划不一致")
    shot_paths = [Path(path) for path in shot_paths]
    output_path = Path(output_path)
    count = len(shots)
    if edit_plan is not None:
        validate_edit_plan(edit_plan, shots)
        transition_payload = edit_plan.get("transition") or {}
        transition_type = transition_payload.get("type")
        transition = float(transition_payload.get("duration") or 0)
        if transition_type == "cut":
            transition = 0.0
        overlay_specs = _edit_overlay_specs(
            output_path,
            shots,
            edit_plan,
            transition,
        )
    else:
        transition_type = "crossfade"
        transition = max(0.0, float(transition))
        overlay_specs = _legacy_overlay_specs(
            output_path,
            shots,
            store_name,
            transition,
        )

    total_duration = (
        sum(float(x.get("duration", 5)) for x in shots)
        - transition * (count - 1)
    )
    audio_presence = [has_audio(path) for path in shot_paths]
    audio_plan = (
        edit_plan.get("audio") or {}
        if edit_plan is not None
        else {}
    )
    bgm_track_id = str(audio_plan.get("bgm_track_id") or "").strip()
    resolved_bgm_path = Path(bgm_path) if bgm_path is not None else None
    if bgm_track_id and resolved_bgm_path is None:
        raise ValueError("已选择 BGM 曲目，但调用方没有提供受控本地文件")
    if resolved_bgm_path is not None:
        if edit_plan is None or not bgm_track_id:
            raise ValueError("BGM 文件必须绑定授权白名单曲目 ID")
        if not resolved_bgm_path.is_file():
            raise ValueError("BGM 文件不存在")

    filter_parts = []
    for index in range(count):
        duration = float(shots[index].get("duration", 5))
        if edit_plan is None:
            video_filter = (
                "scale=720:1280:force_original_aspect_ratio=increase,"
                "crop=720:1280,fps=30,setsar=1,setpts=PTS-STARTPTS"
            )
        else:
            video_filter = (
                "scale=720:1280:force_original_aspect_ratio=increase,"
                "crop=720:1280,fps=30,setsar=1,settb=AVTB,"
                "setpts=PTS-STARTPTS,"
                f"tpad=stop_mode=clone:stop_duration={duration:.3f},"
                f"trim=duration={duration:.3f},setpts=PTS-STARTPTS"
            )
        filter_parts.append(f"[{index}:v]{video_filter}[v{index}]")

        if audio_presence[index]:
            filter_parts.append(
                f"[{index}:a]aresample=48000,"
                "aformat=sample_fmts=fltp:channel_layouts=stereo,"
                "asetpts=PTS-STARTPTS,"
                f"apad=pad_dur={duration:.3f},"
                f"atrim=duration={duration:.3f},asetpts=PTS-STARTPTS[a{index}]"
            )
        else:
            filter_parts.append(
                "anullsrc=r=48000:cl=stereo,"
                f"atrim=duration={duration:.3f},"
                f"asetpts=PTS-STARTPTS[a{index}]"
            )

    video_label = "v0"
    audio_label = "a0"
    if count > 1 and transition_type == "cut":
        video_inputs = "".join(f"[v{index}]" for index in range(count))
        audio_inputs = "".join(f"[a{index}]" for index in range(count))
        filter_parts.append(
            f"{video_inputs}concat=n={count}:v=1:a=0[vconcat]"
        )
        filter_parts.append(
            f"{audio_inputs}concat=n={count}:v=0:a=1[aconcat]"
        )
        video_label = "vconcat"
        audio_label = "aconcat"
    elif count > 1:
        elapsed = float(shots[0].get("duration", 5))
        for index in range(1, count):
            video_output = f"vx{index}"
            audio_output = f"ax{index}"
            offset = elapsed - transition
            filter_parts.append(
                f"[{video_label}][v{index}]"
                f"xfade=transition=fade:duration={transition}:"
                f"offset={offset:.3f}[{video_output}]"
            )
            filter_parts.append(
                f"[{audio_label}][a{index}]"
                f"acrossfade=d={transition}:c1=tri:c2=tri[{audio_output}]"
            )
            video_label = video_output
            audio_label = audio_output
            elapsed += float(shots[index].get("duration", 5)) - transition

    for index, spec in enumerate(overlay_specs):
        input_index = count + index
        filter_parts.append(
            f"[{input_index}:v]format=rgba[overlay{index}]"
        )
        output_label = f"voverlay{index}"
        filter_parts.append(
            f"[{video_label}][overlay{index}]"
            f"overlay={spec['position']}:"
            f"enable='between(t,{float(spec['start']):.3f},"
            f"{float(spec['end']):.3f})'[{output_label}]"
        )
        video_label = output_label
    filter_parts.append(f"[{video_label}]null[vout]")

    bgm_input_index = count + len(overlay_specs)
    if resolved_bgm_path is not None:
        bgm_gain = float(audio_plan.get("bgm_gain_db", -18.0))
        ducking = audio_plan.get("ducking") or {}
        threshold = float(ducking.get("threshold", 0.03))
        ratio = float(ducking.get("ratio", 8.0))
        attack = int(ducking.get("attack_ms", 20))
        release = int(ducking.get("release_ms", 250))
        fade_out_start = max(0.0, total_duration - 0.4)
        filter_parts.append(
            f"[{bgm_input_index}:a]aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atrim=duration={total_duration:.3f},asetpts=PTS-STARTPTS,"
            f"volume={bgm_gain:.2f}dB,"
            "afade=t=in:st=0:d=0.35,"
            f"afade=t=out:st={fade_out_start:.3f}:d=0.35[bgm]"
        )
        filter_parts.append(
            f"[bgm][{audio_label}]sidechaincompress="
            f"threshold={threshold:.4f}:ratio={ratio:.2f}:"
            f"attack={attack}:release={release}[ducked]"
        )
        filter_parts.append(
            f"[{audio_label}][ducked]"
            "amix=inputs=2:duration=first:dropout_transition=0:"
            "normalize=0[amixed]"
        )
        audio_label = "amixed"

    if edit_plan is not None:
        target_lufs = float(audio_plan.get("target_lufs", -14.0))
        true_peak = float(audio_plan.get("true_peak_db", -1.5))
        filter_parts.append(
            f"[{audio_label}]loudnorm=I={target_lufs:.1f}:"
            f"TP={true_peak:.1f}:LRA=11[aout]"
        )
    else:
        filter_parts.append(f"[{audio_label}]anull[aout]")

    filters = ";".join(filter_parts)
    command = ["ffmpeg", "-v", "error", "-y"]
    for shot_path in shot_paths:
        command += ["-i", str(shot_path)]
    for spec in overlay_specs:
        command += [
            "-framerate", "30", "-loop", "1", "-i", str(spec["path"]),
        ]
    if resolved_bgm_path is not None:
        command += ["-stream_loop", "-1", "-i", str(resolved_bgm_path)]
    command += [
        "-filter_complex", filters,
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:a", "aac",
        "-ar", "48000",
        "-b:a", "160k",
    ]
    part_path = output_path.with_name(
        f"{output_path.stem}.part{output_path.suffix or '.mp4'}"
    )
    command += [
        "-t", f"{total_duration:.3f}", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(part_path),
    ]
    try:
        for spec in overlay_specs:
            render_caption_png(spec["path"], spec["text"], spec["kind"])
        run(command, timeout=180)
        if not part_path.is_file() or part_path.stat().st_size < 1024:
            raise RuntimeError("自动剪辑输出文件无效")
        metadata = media_metadata(part_path)
        if abs(float(metadata.get("duration") or 0) - total_duration) > 0.45:
            raise RuntimeError(f"成片时长异常：{metadata.get('duration')} 秒")
        if metadata.get("width") != 720 or metadata.get("height") != 1280:
            raise RuntimeError("成片尺寸不是 720×1280")
        if metadata.get("video_codec") not in (None, "", "h264"):
            raise RuntimeError("成片视频编码不是 H.264")
        if metadata.get("has_audio") is False:
            raise RuntimeError("成片缺少音轨")
        part_path.replace(output_path)
    finally:
        for spec in overlay_specs:
            spec["path"].unlink(missing_ok=True)
        part_path.unlink(missing_ok=True)
    return {
        **metadata,
        "edit_plan_version": (
            edit_plan.get("version")
            if edit_plan is not None
            else None
        ),
        "transition_type": transition_type,
        "bgm_applied": bool(resolved_bgm_path),
        "bgm_track_id": bgm_track_id or None,
    }
