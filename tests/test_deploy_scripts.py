"""Phase 6 部署脚本 / CI 的纯逻辑单元测试。

所有测试都不执行 .bat、不联网、不探测硬件、不安装依赖；
只校验档位映射、探针清单完整性与脚本中的关键 guard 字符串。
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str, relative_path: str) -> ModuleType:
    """从 scripts/ 加载模块（该目录不是 Python 包）。"""
    path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载模块: {path}")
    module = importlib.util.module_from_spec(spec)
    # dataclasses 在定义类时会按 __module__ 回查 sys.modules，必须先注册。
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class HardwareProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.hw = load_script("detect_hardware", "scripts/detect_hardware.py")

    def test_profile_fallback_when_ram_unknown(self) -> None:
        self.assertEqual(self.hw.recommend_profile(0).name, "MINIMAL")

    def test_profile_mapping(self) -> None:
        cases = [
            ((8, 0, False, 100), "MINIMAL"),
            ((16, 0, False, 100), "SMALL_4BIT_SEQUENTIAL"),
            ((32, 0, False, 100), "MEDIUM_4BIT"),
            ((64, 16, True, 100), "LARGE_GPU"),
            ((16, 8, True, 100), "SMALL_4BIT_SEQUENTIAL"),  # VRAM 不足 16GB 不放大模型
            ((32, 16, False, 100), "MEDIUM_4BIT"),          # 无 GPU 不放大模型
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(self.hw.recommend_profile(*args).name, expected)

    def test_low_disk_downgrades_profile(self) -> None:
        profile = self.hw.recommend_profile(ram_gb=32, disk_free_gb=20)
        self.assertEqual(profile.name, "MINIMAL")

    def test_profiles_are_conservative(self) -> None:
        profiles = [
            self.hw.PROFILE_MINIMAL, self.hw.PROFILE_SMALL,
            self.hw.PROFILE_MEDIUM, self.hw.PROFILE_LARGE,
        ]
        for profile in profiles:
            with self.subTest(profile=profile.name):
                self.assertEqual(profile.quant, "Q4_K_M")
                self.assertGreaterEqual(profile.concurrent_models, 1)
                self.assertLessEqual(profile.concurrent_models, 2)

    def test_import_has_no_hardware_side_effects(self) -> None:
        # 模块只定义函数/常量；未在 import 时产生 HardwareReport。
        self.assertFalse(hasattr(self.hw, "REPORT"))

    def test_recommended_tags_come_from_env_example(self) -> None:
        """安装建议以 .env.example 为单一来源，且不含不存在的自定义量化后缀。"""
        tags = self.hw.recommended_tags_from_env_example()
        self.assertEqual(len(tags), 5)
        self.assertTrue(all(key.startswith("OLLAMA_MODEL_") for key in tags))
        self.assertEqual(len(set(tags.values())), 5)
        for value in tags.values():
            self.assertNotIn("q4_K_M", value)
            self.assertNotIn("instruct-", value)

    def test_minimal_profile_recommends_3b_tags(self) -> None:
        """档位判定为 MINIMAL 时不能仍推荐标准档 7b/9b 模型。"""
        standard = self.hw.recommended_tags_from_env_example()
        minimal = self.hw.recommended_tags("MINIMAL")

        self.assertEqual(len(minimal), 5)
        self.assertEqual(set(minimal), set(standard))  # 槽位集合不变
        self.assertEqual(len(set(minimal.values())), 5)  # 仍是 5 个不同家族
        self.assertNotEqual(minimal, standard)
        self.assertEqual(minimal["OLLAMA_MODEL_QWEN"], "qwen2.5:3b")
        self.assertEqual(minimal["OLLAMA_MODEL_DEEPSEEK_R1"], "deepseek-r1:1.5b")
        self.assertEqual(minimal["OLLAMA_MODEL_LLAMA"], "llama3.2:3b")
        self.assertEqual(minimal["OLLAMA_MODEL_GEMMA"], "gemma2:2b")
        for value in minimal.values():
            self.assertNotIn("q4_K_M", value)
            self.assertNotIn("instruct-", value)

    def test_non_minimal_profile_keeps_standard_tags(self) -> None:
        """非 MINIMAL 档位仍以 .env.example 标准档为单一来源。"""
        standard = self.hw.recommended_tags_from_env_example()
        self.assertEqual(self.hw.recommended_tags("SMALL_4BIT_SEQUENTIAL"), standard)
        self.assertEqual(self.hw.recommended_tags("MEDIUM_4BIT"), standard)
        self.assertEqual(self.hw.recommended_tags(None), standard)

    def test_minimal_tags_are_comments_not_active_config(self) -> None:
        """MINIMAL 注释块不能被解析成当前生效的 .env.example 配置。"""
        active = self.hw.recommended_tags_from_env_example()
        self.assertEqual(len(active), 5)
        self.assertNotIn("qwen2.5:3b", active.values())


class ProbeManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.probe = load_script("probe_sources", "scripts/probe_sources.py")

    def test_all_exchanges_present_and_disabled(self) -> None:
        expected = {
            "OKX", "Coinbase", "Kraken", "Binance", "Luno",
            "Hata", "Coinhako", "Independent Reserve", "MX Global",
        }
        ids = {item.source_id for item in self.probe.EXCHANGES}
        self.assertEqual(ids, expected)
        for item in self.probe.EXCHANGES:
            with self.subTest(source=item.source_id):
                self.assertEqual(item.status, self.probe.ProbeStatus.UNVERIFIED)
                self.assertFalse(item.enabled)

    def test_auxiliary_sources_present(self) -> None:
        ids = {item.source_id for item in self.probe.AUXILIARY_SOURCES}
        self.assertIn("CoinGecko", ids)
        self.assertIn("FRED", ids)
        self.assertIn("MAS", ids)
        self.assertIn("BNM", ids)
        self.assertIn("Securities Commission Malaysia", ids)
        self.assertIn("FX Rate", ids)

    def test_manifest_has_no_fabricated_urls_or_results(self) -> None:
        manifest = self.probe.build_probe_manifest()
        self.assertGreaterEqual(len(manifest), 18)
        for item in manifest:
            with self.subTest(source=item["source_id"]):
                self.assertEqual(item["status"], "UNVERIFIED")
                self.assertFalse(item["enabled"])
                for value in item.values():
                    if isinstance(value, str):
                        self.assertNotIn("http://", value)
                        self.assertNotIn("https://", value)

    def test_judge_requires_full_evidence(self) -> None:
        item = self.probe.EXCHANGES[0]
        self.assertEqual(self.probe.judge(item, None), self.probe.ProbeStatus.UNVERIFIED)
        obs = self.probe.ProbeObservation(source_id=item.source_id)
        self.assertEqual(self.probe.judge(item, obs), self.probe.ProbeStatus.UNAVAILABLE)
        complete = self.probe.ProbeObservation(
            source_id=item.source_id, reachable=True, region_permitted=True,
            offset_ok=True, heartbeat_24h_rate=1.0, ws_connected=True,
            rate_limit_observed=True, verified_by="target-pc-operator",
        )
        self.assertEqual(self.probe.judge(item, complete), self.probe.ProbeStatus.VERIFIED)
        # 缺失人工签署时不得通过。
        complete.verified_by = ""
        self.assertEqual(self.probe.judge(item, complete), self.probe.ProbeStatus.UNVERIFIED)

    def test_unknown_api_marks_unsupported(self) -> None:
        hata = next(i for i in self.probe.EXCHANGES if i.source_id == "Hata")
        self.assertIsNone(hata.time_endpoint_candidate)
        obs = self.probe.ProbeObservation(source_id="Hata", reachable=True)
        self.assertEqual(self.probe.judge(hata, obs), self.probe.ProbeStatus.UNSUPPORTED)


class ScriptAndWorkflowGuardTests(unittest.TestCase):
    def test_all_windows_scripts_exist(self) -> None:
        for name in ("install.bat", "start.bat", "stop.bat", "update.bat", "uninstall.bat"):
            with self.subTest(script=name):
                self.assertTrue((ROOT / name).is_file(), f"缺少脚本 {name}")

    def _read(self, name: str) -> str:
        return (ROOT / name).read_text(encoding="utf-8")

    def test_install_guard_strings(self) -> None:
        content = self._read("install.bat")
        for guard in ("@echo off", "setlocal", "exit /b", "python -m venv", "pip install",
                      "ollama pull", "LIVE_TRADING_ENABLED=false", "detect_hardware.py"):
            with self.subTest(guard=guard):
                self.assertIn(guard, content)
        self.assertNotIn("ollama pull qwen", content.lower())  # 不自动指定/下载大模型

    def test_start_stop_update_uninstall_guards(self) -> None:
        start = self._read("start.bat")
        self.assertIn('".venv\\Scripts\\python.exe" -m uvicorn backend.app.main:app', start)
        self.assertIn("--hostname 127.0.0.1 --port 3000", start)
        self.assertIn("127.0.0.1:8000", start)
        self.assertIn("Live", start)

        stop = self._read("stop.bat")
        self.assertIn("KILL_SWITCH_URL", stop)
        self.assertIn("taskkill /PID", stop)
        self.assertIn("netstat", stop)
        self.assertIn("端点", stop)  # 明确标注端点未实现

        update = self._read("update.bat")
        self.assertIn("pg_dump", update)
        self.assertIn("git pull --ff-only", update)
        self.assertIn("backups", update)
        self.assertIn("禁止跳过备份", update)

        uninstall = self._read("uninstall.bat")
        self.assertIn("UNINSTALL", uninstall)
        self.assertIn("rmdir /S /Q", uninstall)
        self.assertIn("保留", uninstall)

    def test_release_workflow_guards(self) -> None:
        workflow = self._read(".github/workflows/release.yml")
        for token in (
            "NightbrewSetup.exe", "SHA256", "pyinstaller", "iscc",
            "softprops/action-gh-release", "No API keys", "tags:",
        ):
            with self.subTest(token=token):
                self.assertIn(token, workflow)
        self.assertNotIn("api_key:", workflow.lower())
        self.assertNotIn("secrets.LIVE", workflow)

    def test_deployment_doc_lists_unverified_items(self) -> None:
        doc = self._read("docs/DEPLOYMENT.md")
        self.assertIn("未验证事项", doc)
        self.assertIn("OPA", doc)
        self.assertIn("止损", doc)
        self.assertIn("Kill Switch", doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
