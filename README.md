# 光影矩阵 · 本地生活门店 AI 短视频

面向本地到店门店的 AI 短视频创作工作台。项目从门店资料、团购套餐和真实素材出发，完成脚本生成、分镜编排、视频任务与成片交付。

当前正式流程：

```text
保存一次极简门店资料
→ 围绕本次套餐生成 3 条门店引流口播
→ 商家选择 1 条
→ 自动匹配真实门店素材
→ Seedance 生成分镜
→ FFmpeg 自动剪辑并交付成片
```

产品总方案见 [`docs/01-产品与需求/本地生活门店一键创作-P0产品与开发方案.md`](docs/01-产品与需求/本地生活门店一键创作-P0产品与开发方案.md)，真实代码职责见 [`docs/00-项目总览/当前代码架构说明.md`](docs/00-项目总览/当前代码架构说明.md)。

## 公开演示（推荐）

公开演示与正常项目使用同一套页面和创作链路，只替换为虚构门店资料、隔离运行数据并自动登录；不会读取本机已有的账号、素材或密钥。

```powershell
npm --prefix frontend install
npm --prefix frontend run build
.\start-demo.ps1 -PublicDemo
```

启动后访问：<http://127.0.0.1:8787/react/group-buy>。

真实视频生成需要自行在本机 `.env` 配置模型和存储凭据；公开演示模式不会使用这些凭据。详细边界与发布前检查见 [公开发布风险清单](docs/00-项目总览/公开发布风险清单.md)。

## 本地开发与关闭

只使用当前项目目录中的：

- `OPEN.app`：打开光影矩阵 V2；
- `QUIT.app`：关闭光影矩阵 V2；
- 同名 `.command` 文件是备用入口。

启动器从根目录 [`VERSION`](VERSION) 读取唯一版本号，严格核对 8787 端口上的服务版本和项目路径。发现其他项目副本占用端口时只提示冲突路径，不会误关其他项目。

启动后打开：

```text
http://127.0.0.1:8787/react/group-buy
```

商家登录后默认进入“团购引流”；主动打开作品、素材或共创会话链接时，仍会保留对应页面。

正常本地运行使用你自己的 `.env` 与 `data/`。`.env`、运行数据、上传素材和成片均已被 Git 忽略，不能提交到公开仓库。

## 当前正式前端

- `frontend/src/pages/CampaignCreatePage.tsx`：生成脚本起点与历史任务恢复；
- `frontend/src/pages/ScriptSelectionPage.tsx`：查看并选择 3 条套餐口播；
- `frontend/src/pages/ProductionPage.tsx`：素材准备、生成与剪辑进度；
- `frontend/src/pages/StorePage.tsx`：极简门店设置和真实素材入口；
- `frontend/src/features/creation/`：CreationRun 恢复、脚本选择和三阶段进度；
- `public/react/`：前端生产构建产物，不手工编辑，也不提交到公开仓库；请通过 `npm --prefix frontend run build` 生成。

旧工作台、创意库和高级创建页面已退出前端。后端旧名称的脚本批次、预览、视频计划和 Job 仍被当前 CreationRun 复用，不能按名称当作死代码删除。

## 数据与素材

- `.env`：本机密钥和运行配置；
- `data/db.json`：账号、门店、脚本、CreationRun、视频计划、任务和计费记录；
- `data/uploads/`：本地上传素材；
- `data/videos/`：分镜和最终视频；
- `reference_videos/`：运营参考视频；
- `output/`：正式交付物；
- `tmp/`：可丢弃的分析和调试中间物。

不要移动或清空 `data/db.json`、`data/uploads/` 和 `data/videos/`。

## 素材交付

`ASSET_STORAGE_PROVIDER` 支持：

- `tos`：TOS 私有桶与临时签名地址；
- `local_tunnel`：本地素材服务 + Cloudflare Quick Tunnel；
- `local_only`：只启动本机网站，不向公网交付素材；
- `auto`：TOS 配置完整时使用 TOS，否则进入 `local_only` 安全模式。

TOS 代码与本地测试已经存在，但真实账号、桶、旧素材迁移和 Seedance 读取仍待验收。临时隧道只保留为明确启用的应急演示方式，普通双击启动不会自动开启公网通道。

## 视频生成边界

- 文本与视频供应商继续使用火山方舟 / Seedance 2.0；
- 未配置有效模型权限时，真实视频生成会被明确拦截；
- 当前没有已授权 BGM 文件库。脚本仍保留音乐情绪，但自动剪辑暂不加载背景音乐，避免在合成阶段因缺少文件失败；
- 建立受控曲目库和 `track_id → 本地文件` 解析器后，再启用自动 BGM 混音。

## 开发检查

```bash
python3 -m unittest tests.test_creation_runs
npm --prefix frontend run build
python3 -m unittest tests.test_clickable_launch_apps
```

完整项目状态、临时方案和未完成的外部验收项见 [`docs/00-项目总览/项目状态总控.md`](docs/00-项目总览/项目状态总控.md)。
