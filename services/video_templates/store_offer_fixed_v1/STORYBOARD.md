---
format: 1080x1920
duration: 15s
message: "用真实门店、推拿服务与热敷细节素材，在 15 秒内说明到店体验并引导预约"
arc: 门店识别 → 推拿服务 → 热敷细节 → 预约行动
audience: 门店周边、正在浏览本地生活内容的潜在顾客
mode: autonomous
---

## Frame 1 — 门店先被认出来

- status: outline
- src: compositions/01-storefront.html
- duration: 3.4s
- poster: 2.1s
- transition_in: cut
- scene: 满幅门店外观与门店名构成杂志封面式钩子
- motion_rules: ambient-glow-bloom, waterfall-entry
- slots: storefront_image, store_name, city_label

照片受控推近，门店名自下快速落位，编号与城市标签固定在安全区。内容变化不改变任何时间或运动参数。

## Frame 2 — 推拿手法建立信任

- status: outline
- src: compositions/02-massage.html
- duration: 3.6s
- poster: 2.0s
- transition_in: wipe
- scene: 不露脸的推拿手部在完整遮盖的顾客肩背部做稳定按压
- motion_rules: spring-pop-entrance, ambient-glow-bloom
- slots: massage_image, selling_point

推拿服务照片轻横移，短卖点在右下安全区落位；上一段陶土红遮片在 0.22 秒内完成交接。

## Frame 3 — 热敷细节峰值

- status: outline
- src: compositions/03-hot-compress.html
- duration: 4.4s
- poster: 2.5s
- transition_in: cut
- scene: 热敷毛巾或布包、项目名和陶土红卖点印章形成信息峰值
- motion_rules: spring-pop-entrance, waterfall-entry, ambient-glow-bloom
- slots: hot_compress_image, project_name, selling_point

热敷细节照片从轻微放大拉回，项目名和卖点分层出现；色块、版式、镜头时间和裁切政策固定。

## Frame 4 — 行动票券

- status: outline
- src: compositions/04-cta.html
- duration: 3.6s
- poster: 2.3s
- transition_in: cover
- scene: 固定票券式结尾卡展示门店、推拿＋热敷项目与预约按钮
- motion_rules: spring-pop-entrance, press-release-spring, ambient-glow-bloom
- slots: store_name, city_label, project_name, cta_text

CTA 做一次轻按反馈后稳定保持，最后 1.6 秒没有新信息，确保移动端阅读完整。
