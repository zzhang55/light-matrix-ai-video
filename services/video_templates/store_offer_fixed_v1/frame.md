---
colors:
  canvas: "#F4F1DE"
  ink: "#283D3B"
  paper: "#EDDDD4"
  accent: "#C44536"
  accent_dark: "#772E25"
  highlight: "#F2CC8F"
typography:
  display_family: "PingFang SC"
  display_weight: 700
  body_family: "PingFang SC"
  body_weight: 400
  meta_family: "JetBrains Mono"
  meta_weight: 700
spacing:
  safe_x: 72
  safe_top: 96
  safe_bottom: 120
components:
  corners: "20px for media windows; pills only for labels"
  border: "3px solid #283D3B"
  shadow: "10px 12px 0 #283D3B"
---

## Overview

概念角度是“推拿门店编辑部”：真实照片像刚从城市生活杂志的版面里被抽出来，票据式标签和粗线框提供可识别的模板骨架。它要让人感到温暖、放松、可信且有行动感，不做医疗机构风格、通用科技感或生成式奇观。

## The Frame

- 暖米色纸张底贯穿四个段落，照片使用饱满但自然的色彩。
- 深墨绿色负责文字、边框和结构；陶土红只用于推拿＋热敷卖点和行动按钮。
- 每帧至少有照片焦点和文字焦点，边缘用编号、短横线和时间码形成第二阅读路径。
- 照片占据画面主要面积，文字不得遮挡门头、推拿手法、热敷包主体或 CTA 安全区。

## Composition Rules

- 竖屏安全区左右各 72px，上 96px，下 120px。
- 标题不超过 12 个汉字，单行优先；卖点不超过 20 个汉字，最多两行；CTA 不超过 10 个汉字。
- 图片槽全部固定为 1080×1920 画布中的独立媒体层，使用 `object-fit: cover`，焦点由模板给定。
- 不允许用户改变时间轴、颜色、字体、转场或图层位置。

## Motion

- 节奏：真实门头钩子 → 推拿服务建立信任 → 热敷细节成为峰值 → 静稳预约 CTA。
- 每张照片只有一条受控推拉或横移；文字采用不同方向的短促进入，不叠加随机运动。
- 转场以硬切和 0.22 秒遮片为主，避免生成式溶解造成不可复现边缘。

## Do Not

- 不使用紫蓝渐变、霓虹、玻璃拟态、相同卡片网格或网页式居中堆叠。
- 不生成价格、资质、疗效、折扣或门店事实；样片文字只使用虚构的推拿＋热敷门店占位信息。
- 不出现艾灸、针灸、拔罐、明火、烟雾、艾草或其他治疗项目。
- 不使用可识别人脸或做人物身份替换；服务图中的不露脸手部属于整张图片槽内容。
