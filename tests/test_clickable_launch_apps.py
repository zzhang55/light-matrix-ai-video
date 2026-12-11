import plistlib
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ClickableLaunchAppsTests(unittest.TestCase):
    def test_version_file_is_the_launcher_version_source(self):
        version = (ROOT / "VERSION").read_text("utf-8").strip()
        launcher = (ROOT / "OPEN.command").read_text("utf-8")
        server = (ROOT / "server.py").read_text("utf-8")

        self.assertRegex(version, r"^\d{4}\.\d{2}\.\d{2}\.\d+$")
        self.assertIn('version_file="$PWD/VERSION"', launcher)
        self.assertIn('expected_app_version="$(', launcher)
        self.assertNotIn('expected_app_version="2026.', launcher)
        self.assertIn('VERSION_FILE = ROOT / "VERSION"', server)
        self.assertIn('APP_VERSION = VERSION_FILE.read_text', server)
        self.assertIsNone(re.search(r'APP_VERSION\s*=\s*"\d{4}\.', server))

    def test_start_app_executes_current_v2_launcher_in_terminal(self):
        wrapper = (
            ROOT / "OPEN.app" / "Contents" / "MacOS" / "LightMatrixStart"
        ).read_text("utf-8")

        self.assertIn('ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"', wrapper)
        self.assertIn('"$ROOT/OPEN.command"', wrapper)
        self.assertIn(": # light-matrix-shell-ready", wrapper)
        self.assertIn("linefeed & launcherCommand", wrapper)
        self.assertIn("do script launchCommand", wrapper)
        self.assertNotIn("status=$?", wrapper)

    def test_start_launcher_opens_versioned_group_buy_page(self):
        launcher = (ROOT / "OPEN.command").read_text("utf-8")

        self.assertIn("光影矩阵 V2", launcher)
        self.assertIn("launch_id=", launcher)
        self.assertIn(
            "/react/group-buy?entry=launcher&app_version=${expected_app_version}"
            "&launch_id=${launch_id}",
            launcher,
        )

    def test_merchant_default_route_is_group_buy(self):
        app = (
            ROOT / "frontend" / "src" / "app" / "App.tsx"
        ).read_text("utf-8")

        self.assertIn(
            "role === 'debugger' ? 'debug' : 'group-buy'",
            app,
        )
        self.assertEqual(
            app.count("Navigate to={`/${defaultPage(me.user.role)}`} replace"),
            2,
        )

    def test_start_launcher_reports_the_conflicting_project_path(self):
        launcher = (ROOT / "OPEN.command").read_text("utf-8")

        self.assertIn("process_working_directory", launcher)
        self.assertIn("检测到另一套光影矩阵正在占用 8787 端口", launcher)
        self.assertIn("冲突项目位置：${conflict_project_path}", launcher)

    def test_start_launcher_does_not_open_a_public_tunnel_by_default(self):
        launcher = (ROOT / "OPEN.command").read_text("utf-8")

        self.assertIn('asset_storage_provider="local_only"', launcher)
        self.assertIn("本机安全模式", launcher)
        self.assertNotIn(
            'else\n    asset_storage_provider="local_tunnel"\n  fi',
            launcher,
        )
        self.assertIn(
            '"configured": true, "ready": true',
            launcher,
        )

    def test_start_and_close_apps_have_unique_v2_identity(self):
        with (
            ROOT / "OPEN.app" / "Contents" / "Info.plist"
        ).open("rb") as plist_file:
            start_info = plistlib.load(plist_file)
        with (
            ROOT / "QUIT.app" / "Contents" / "Info.plist"
        ).open("rb") as plist_file:
            close_info = plistlib.load(plist_file)

        self.assertEqual(start_info["CFBundleDisplayName"], "OPEN")
        self.assertEqual(start_info["CFBundleName"], "OPEN")
        self.assertEqual(start_info["CFBundleIdentifier"], "com.lightmatrix.v2.launcher")
        self.assertEqual(close_info["CFBundleDisplayName"], "QUIT")
        self.assertEqual(close_info["CFBundleName"], "QUIT")
        self.assertEqual(close_info["CFBundleIdentifier"], "com.lightmatrix.v2.stopper")
        self.assertNotEqual(
            start_info["CFBundleIdentifier"],
            close_info["CFBundleIdentifier"],
        )

    def test_close_app_uses_the_paired_v2_close_launcher(self):
        wrapper = (
            ROOT / "QUIT.app" / "Contents" / "MacOS" / "LightMatrixStop"
        ).read_text("utf-8")

        self.assertIn('"$ROOT/QUIT.command"', wrapper)
        self.assertNotIn("关闭后台.command", wrapper)
        self.assertNotIn("status=$?", wrapper)

    def test_cancelled_run_is_not_restored_into_a_dead_end(self):
        hook = (
            ROOT / "frontend" / "src" / "features" / "creation" / "useCreationRun.ts"
        ).read_text("utf-8")
        page = (
            ROOT / "frontend" / "src" / "pages" / "CampaignCreatePage.tsx"
        ).read_text("utf-8")

        self.assertIn("const discardCancelledRun", hook)
        self.assertIn(
            "['cancelled', 'canceled'].includes(candidate.status.toLowerCase())",
            hook,
        )
        self.assertIn("!storedRecoveryIsTerminal", hook)
        self.assertIn("isCreationRunFailedStatus(run.status)", page)
        self.assertNotIn("isLauncherEntry", page)
        self.assertIn("已找到上次记录", page)
        self.assertIn("结束这次，重新生成", page)

    def test_creation_page_defers_presenter_to_script_material_selection(self):
        page = (
            ROOT / "frontend" / "src" / "pages" / "CampaignCreatePage.tsx"
        ).read_text("utf-8")
        production = (
            ROOT / "frontend" / "src" / "pages" / "ProductionPage.tsx"
        ).read_text("utf-8")

        self.assertIn("content_mode: 'boss_talk'", page)
        self.assertIn("groupBuyMode === 'massage_template'", page)
        self.assertIn("presenter_mode: 'own'", page)
        self.assertNotIn("presenter_profile_id:", page)
        self.assertIn("person_asset_id: requestedPersonAssetId", page)
        self.assertIn("asset_bindings: bindings.map", production)
        self.assertIn("requirement_id: binding.requirementId", production)
        self.assertNotIn("content_mode: 'auto'", page)

    def test_creation_progress_polling_cannot_reuse_a_stale_response(self):
        hook = (
            ROOT / "frontend" / "src" / "features" / "creation" / "useCreationRun.ts"
        ).read_text("utf-8")
        server = (ROOT / "server.py").read_text("utf-8")

        self.assertIn("{ signal, cache: 'no-store' }", hook)
        self.assertIn("const pollingRunKey = (", hook)
        self.assertIn("isCreationRunActive(run)", hook)
        self.assertIn("run?.scriptSlots.some", hook)
        self.assertIn("if (!pollingRunKey) return", hook)
        self.assertIn("void refreshRun()", hook)
        self.assertIn("[pollingRunKey, refreshRun]", hook)
        self.assertIn(
            'self.send_header("Cache-Control", "private, no-store")',
            server,
        )

    def test_merchant_ui_exposes_one_v2_workflow_without_legacy_routes(self):
        app = (
            ROOT / "frontend" / "src" / "app" / "App.tsx"
        ).read_text("utf-8")

        self.assertIn(
            "merchant: ['group-buy', 'create', 'script', 'templates', 'assets', 'jobs', 'store']",
            app,
        )
        self.assertIn('path="group-buy"', app)
        self.assertIn('path="assets"', app)
        self.assertIn('path="script"', app)
        self.assertIn('path="create/scripts"', app)
        self.assertIn('path="create/production"', app)
        self.assertIn('path="templates/use"', app)
        self.assertIn('path="templates/scripts"', app)
        self.assertIn('path="templates/production"', app)
        self.assertNotIn('path="dashboard"', app)
        self.assertNotIn('path="ideas"', app)
        self.assertNotIn('path="create/legacy"', app)
        self.assertNotIn("AppearancePicker", app)

    def test_person_assets_and_verification_remain_reachable_from_store_settings(self):
        store_page = (
            ROOT / "frontend" / "src" / "pages" / "StorePage.tsx"
        ).read_text("utf-8")
        assets_page = (
            ROOT / "frontend" / "src" / "pages" / "AssetsPage.tsx"
        ).read_text("utf-8")

        self.assertIn("withReturnTo('/assets?kind=person', storePagePath)", store_page)
        self.assertIn("safeCreationReturnTo(requestedReturn)", store_page)
        self.assertIn("人物认证也在这里办理", store_page)
        self.assertIn("/api/portrait-verifications", assets_page)
        self.assertIn("asset.is_platform_asset", assets_page)


if __name__ == "__main__":
    unittest.main()
