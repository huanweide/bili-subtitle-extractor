#!/usr/bin/env python3
"""
web_app.py 单元测试与本地 HTTP 集成测试（零网络、零第三方依赖）。

运行方式：
    python tests/test_web_app.py
"""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web_app  # noqa: E402

SAMPLE_FULL_URL = (
    "https://www.bilibili.com/video/BV1xx411c7mD/"
    "?trackid=demo_track_0.router.000&vd_source=00000000000000000000000000000000"
)


class TestParseVideoInput(unittest.TestCase):
    def test_sample_full_tracking_url(self):
        res = web_app.parse_video_input(SAMPLE_FULL_URL)
        self.assertEqual(res["bvid"], "BV1xx411c7mD")
        self.assertEqual(res["input_type"], "url")
        self.assertIsNone(res["page"])
        self.assertEqual(res["canonical_url"], "https://www.bilibili.com/video/BV1xx411c7mD")

    def test_full_url_with_page_param(self):
        url = "https://www.bilibili.com/video/BV1xx411c7mD/?p=3&vd_source=demo"
        res = web_app.parse_video_input(url)
        self.assertEqual(res["bvid"], "BV1xx411c7mD")
        self.assertEqual(res["input_type"], "url")
        self.assertEqual(res["page"], 3)

    def test_plain_bvid(self):
        res = web_app.parse_video_input("  BV1xx411c7mD  ")
        self.assertEqual(res["bvid"], "BV1xx411c7mD")
        self.assertEqual(res["input_type"], "bvid")
        self.assertIsNone(res["page"])

    def test_free_text_containing_bvid(self):
        res = web_app.parse_video_input("推荐看看这个视频 BV1xx411c7mD 很不错")
        self.assertEqual(res["bvid"], "BV1xx411c7mD")
        self.assertEqual(res["input_type"], "text")

    def test_invalid_inputs_raise(self):
        bad_inputs = [
            "",
            "   ",
            "https://www.bilibili.com/",
            "https://b23.tv/abcdefg",
            "BV12345",
            "BV1xx411c7mDExtra",
        ]
        for raw in bad_inputs:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    web_app.parse_video_input(raw)


class TestOutputSecurityAndHistory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_selected_dir_token_lifecycle(self):
        for bad in (None, "", "   ", "nonexistent-token"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    web_app.resolve_selected_dir(bad)

        token = web_app.register_selected_dir(self.base)
        self.assertEqual(web_app.resolve_selected_dir(token), self.base.resolve())
        self.assertEqual(web_app.display_folder_name(self.base), self.base.name)

    def test_tk_pick_script_compiles(self):
        compile(web_app._TK_PICK_SCRIPT, "<tk_pick>", "exec")

    def test_safe_resolve_rejects_traversal(self):
        for bad in ("", ".", "..", "../secret", "a/b", "a\\b", ".cache", ".cache/foo", "Demo_season1/.hidden", "Demo_season1/ep/extra"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    web_app.safe_resolve_output_folder(self.base, bad)

    def test_nested_season_history_resolve_and_download(self):
        season_dir = self.base / "示例合集_season123"
        ep_dir = season_dir / "01_BV1xx411c7mD_p1_第一集"
        ep_dir.mkdir(parents=True)
        (ep_dir / "subtitle.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n合集内容\n", encoding="utf-8")
        (ep_dir / "subtitle.txt").write_text("合集内容", encoding="utf-8")
        (ep_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "bvid": "BV1xx411c7mD",
                    "title": "第一集",
                    "author": "UP",
                    "page": 1,
                    "source": "bilibili_subtitle",
                    "season": {"id": 123, "title": "示例合集", "index": 1, "episode_count": 2},
                    "output_dir": str(ep_dir),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        rel = "示例合集_season123/01_BV1xx411c7mD_p1_第一集"
        self.assertEqual(web_app.safe_resolve_output_folder(self.base, rel), ep_dir.resolve())

        items = web_app.list_history(self.base)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["folder_name"], rel)
        self.assertEqual(items[0]["season"]["id"], 123)

        detail = web_app.read_result_folder(ep_dir, base_dir=self.base)
        self.assertEqual(detail["folder_name"], rel)
        self.assertNotIn("output_dir", detail["metadata"])

    def test_history_and_read_folder_hides_absolute_path(self):
        folder = self.base / "BV1xx411c7mD_p1_测试"
        folder.mkdir()
        (folder / "subtitle.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n", encoding="utf-8")
        (folder / "subtitle.txt").write_text("你好", encoding="utf-8")
        (folder / "metadata.json").write_text(
            json.dumps(
                {
                    "bvid": "BV1xx411c7mD",
                    "title": "测试",
                    "author": "UP",
                    "page": 1,
                    "source": "bilibili_subtitle",
                    "output_dir": str(folder),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        # 隐藏目录应被忽略
        (self.base / ".cache").mkdir()

        items = web_app.list_history(self.base)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["bvid"], "BV1xx411c7mD")

        detail = web_app.read_result_folder(folder)
        self.assertEqual(detail["txt"], "你好")
        self.assertIn("00:00:00,000", detail["srt"])
        self.assertTrue(detail["has_srt"])
        self.assertTrue(detail["has_txt"])
        self.assertNotIn("output_dir", detail)
        self.assertNotIn("output_dir", detail["metadata"])

    def test_delete_history_item_and_cache_cleanup(self):
        folder = self.base / "BV1xx411c7mD_p1_删除测试"
        folder.mkdir()
        (folder / "subtitle.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n", encoding="utf-8")
        (folder / "subtitle.txt").write_text("你好", encoding="utf-8")
        (folder / "metadata.json").write_text(
            json.dumps(
                {
                    "bvid": "BV1xx411c7mD",
                    "cid": 123456,
                    "title": "删除测试",
                    "page": 1,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cache_dir = self.base / ".cache"
        cache_dir.mkdir()
        matching_cache = cache_dir / "BV1xx411c7mD_123456.json"
        matching_cache.write_text(
            json.dumps({"output_dir": str(folder.resolve())}, ensure_ascii=False),
            encoding="utf-8",
        )

        # 不得删除缺少 metadata.json 的目录
        other_dir = self.base / "plain_dir"
        other_dir.mkdir()
        with self.assertRaises(FileNotFoundError):
            web_app.delete_history_item(self.base, "plain_dir")
        self.assertTrue(other_dir.is_dir())

        # 删除正常目录并清理匹配缓存
        deleted = web_app.delete_history_item(self.base, folder.name)
        self.assertEqual(deleted["folder_name"], folder.name)
        self.assertFalse(folder.exists())
        self.assertFalse(matching_cache.exists())
        self.assertEqual(web_app.list_history(self.base), [])

        # 合集目录：删空后自动清理空合集目录，但若存在 season_manifest.json 则保留父目录
        season_dir = self.base / "示例合集_season888"
        ep_dir = season_dir / "01_BV1xx411c7mD_p1_第一集"
        ep_dir.mkdir(parents=True)
        (ep_dir / "metadata.json").write_text(
            json.dumps({"bvid": "BV1xx411c7mD", "cid": 222, "title": "第一集", "page": 1}),
            encoding="utf-8",
        )
        # 无 manifest 时应移除空合集目录
        rel = f"{season_dir.name}/{ep_dir.name}"
        deleted_ep = web_app.delete_history_item(self.base, rel)
        self.assertEqual(deleted_ep["folder_name"], rel)
        self.assertFalse(ep_dir.exists())
        self.assertFalse(season_dir.exists())

        # 有 manifest 时保留合集目录与 manifest
        ep_dir.mkdir(parents=True)
        (ep_dir / "metadata.json").write_text(
            json.dumps({"bvid": "BV1xx411c7mD", "cid": 333, "title": "第一集", "page": 1}),
            encoding="utf-8",
        )
        manifest = season_dir / "season_manifest.json"
        manifest.write_text("{}", encoding="utf-8")
        web_app.delete_history_item(self.base, rel)
        self.assertFalse(ep_dir.exists())
        self.assertTrue(manifest.is_file())


class TestRunExtractionMocked(unittest.TestCase):
    def test_extract_and_cache_hit_and_missing_folder_refetch(self):
        fake_info = {
            "bvid": "BV1xx411c7mD",
            "aid": 12345,
            "title": "测试视频",
            "author": "测试UP",
            "duration": 60,
            "pages": [{"page": 1, "cid": 999, "part": "第一讲", "duration": 60}],
        }
        fake_subs = [{"lan": "ai-zh", "lan_doc": "中文（自动生成）", "subtitle_url": "//example.com/sub.json"}]
        fake_body = [{"from": 0.0, "to": 2.0, "content": "欢迎收看"}]

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            with (
                mock.patch("web_app.be.fetch_video_info", return_value=fake_info),
                mock.patch("web_app.be.fetch_subtitle_list", return_value=fake_subs),
                mock.patch("web_app.be.download_subtitle_json", return_value=("欢迎收看", fake_body)) as dl_mock,
            ):
                # 首次提取
                res1 = web_app.run_extraction(SAMPLE_FULL_URL, output_dir=out_dir, page=1, use_cache=True)
                self.assertEqual(len(res1["results"]), 1)
                self.assertFalse(res1["results"][0]["cached"])
                self.assertEqual(res1["results"][0]["txt"], "欢迎收看")
                self.assertNotIn("output_root", res1)
                self.assertNotIn("output_dir", res1["results"][0])
                self.assertEqual(dl_mock.call_count, 1)

                # 第二次命中缓存，不应再次下载字幕
                res2 = web_app.run_extraction("BV1xx411c7mD", output_dir=out_dir, page=1, use_cache=True)
                self.assertTrue(res2["results"][0]["cached"])
                self.assertEqual(res2["results"][0]["txt"], "欢迎收看")
                self.assertEqual(dl_mock.call_count, 1)

                # 删除已落盘目录后，缓存应自动失效并重新提取
                folder = out_dir / res1["results"][0]["folder_name"]
                for f in folder.iterdir():
                    f.unlink()
                folder.rmdir()

                res3 = web_app.run_extraction("BV1xx411c7mD", output_dir=out_dir, page=1, use_cache=True)
                self.assertFalse(res3["results"][0]["cached"])
                self.assertEqual(dl_mock.call_count, 2)

    def test_no_subtitle_without_asr_key_raises_value_error(self):
        fake_info = {
            "bvid": "BV1xx411c7mD",
            "aid": 1,
            "title": "无字幕视频",
            "author": "UP",
            "duration": 10,
            "pages": [{"page": 1, "cid": 111, "part": "P1", "duration": 10}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch("web_app.be.fetch_video_info", return_value=fake_info),
                mock.patch("web_app.be.fetch_subtitle_list", return_value=[]),
                mock.patch("web_app.be.check_faster_whisper", return_value=False),
            ):
                with self.assertRaises(ValueError):
                    web_app.run_extraction("BV1xx411c7mD", output_dir=Path(tmp), page=1, asr_key="")

    def test_no_subtitle_uses_faster_whisper_with_exact_timestamps(self):
        fake_info = {
            "bvid": "BV1xx411c7mD",
            "aid": 1,
            "title": "本地ASR视频",
            "author": "UP",
            "duration": 10,
            "pages": [{"page": 1, "cid": 111, "part": "P1", "duration": 10}],
        }

        def fake_download(_url, output_path, ssl_verify=True, proxy=None):
            Path(output_path).write_bytes(b"fake-m4a")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            with (
                mock.patch("web_app.be.fetch_video_info", return_value=fake_info),
                mock.patch("web_app.be.fetch_subtitle_list", return_value=[]),
                mock.patch("web_app.be.check_faster_whisper", return_value=True),
                mock.patch("web_app.be.fetch_audio_url", return_value={"url": "https://example.com/a.m4a"}),
                mock.patch("web_app.be.download_audio_direct", side_effect=fake_download),
                mock.patch(
                    "web_app.be.transcribe_faster_whisper",
                    return_value=("测试本地转写", [{"start": 1.0, "end": 3.25, "text": "测试本地转写"}], {"language": "zh"}),
                ) as fw_mock,
            ):
                res = web_app.run_extraction(
                    "BV1xx411c7mD",
                    output_dir=out_dir,
                    page=1,
                    asr_provider="auto",
                    asr_model="medium",
                )

            self.assertEqual(fw_mock.call_count, 1)
            self.assertEqual(fw_mock.call_args.kwargs["model_name"], "medium")
            item = res["results"][0]
            self.assertEqual(item["metadata"]["source"], "asr_faster_whisper")
            self.assertEqual(item["metadata"]["timestamp_mode"], "exact")
            self.assertEqual(item["metadata"]["asr_model"], "medium")
            self.assertIsInstance(res["elapsed_seconds"], float)
            self.assertIsInstance(item["metadata"]["elapsed_seconds"], float)
            self.assertIn("download_seconds", item["metadata"]["timing"])
            self.assertIn("asr_seconds", item["metadata"]["timing"])
            self.assertIn("00:00:01,000 --> 00:00:03,250", item["srt"])
            self.assertFalse((out_dir / ".temp" / "BV1xx411c7mD_p1.m4a").exists())

    def test_explicit_faster_whisper_missing_raises_before_download(self):
        fake_info = {
            "bvid": "BV1xx411c7mD",
            "aid": 1,
            "title": "无字幕视频",
            "author": "UP",
            "duration": 10,
            "pages": [{"page": 1, "cid": 111, "part": "P1", "duration": 10}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch("web_app.be.fetch_video_info", return_value=fake_info),
                mock.patch("web_app.be.fetch_subtitle_list", return_value=[]),
                mock.patch("web_app.be.check_faster_whisper", return_value=False),
                mock.patch("web_app.be.fetch_audio_url") as audio_mock,
            ):
                with self.assertRaises(ValueError) as ctx:
                    web_app.run_extraction(
                        "BV1xx411c7mD",
                        output_dir=Path(tmp),
                        page=1,
                        asr_provider="faster-whisper",
                    )
                self.assertIn("pip install faster-whisper", str(ctx.exception))
                audio_mock.assert_not_called()


class TestHttpServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp.name)
        folder = self.out_dir / "BV1xx411c7mD_p1_Demo"
        folder.mkdir()
        (folder / "subtitle.txt").write_text("测试文本", encoding="utf-8")
        (folder / "subtitle.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n测试文本\n", encoding="utf-8")
        (folder / "metadata.json").write_text(
            json.dumps({"bvid": "BV1xx411c7mD", "title": "Demo", "author": "UP", "page": 1, "source": "bilibili_subtitle"}),
            encoding="utf-8",
        )

        self.server = web_app.create_server(host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.folder_token = web_app.register_selected_dir(self.out_dir)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        extra_headers: dict | None = None,
    ):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_static_assets(self):
        for path, ctype in [("/", "text/html"), ("/styles.css", "text/css"), ("/app.js", "application/javascript")]:
            status, headers, body = self._request("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(ctype, headers.get("Content-Type", ""))
            self.assertTrue(len(body) > 0)

        # 防止静态路径穿越
        status, _, _ = self._request("GET", "/../bili_subtitle_extractor.py")
        self.assertEqual(status, 404)

    def test_config_endpoint_hides_paths_and_secrets(self):
        status, _, body = self._request("GET", "/api/config")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertIn("version", data)
        self.assertIn("ytdlp_available", data)
        self.assertIn("faster_whisper_available", data)
        self.assertIn("local_asr_install_state", data)
        self.assertIn("default_local_asr_model", data)
        self.assertIsInstance(data.get("local_asr_models"), list)
        model_values = [item["value"] for item in data["local_asr_models"]]
        self.assertIn("small", model_values)
        self.assertIn("large-v3-turbo", model_values)
        self.assertIsInstance(data.get("local_asr_languages"), list)
        lang_values = [item["value"] for item in data["local_asr_languages"]]
        self.assertIn("zh-hans", lang_values)
        self.assertIn("zh-hant", lang_values)
        self.assertEqual(data["default_asr_provider"], "faster-whisper")
        self.assertEqual(data["default_local_asr_model"], "small")
        self.assertEqual(data["default_local_asr_device"], "cuda")
        self.assertEqual(data["default_local_asr_compute_type"], "float16")
        self.assertEqual(data["default_local_asr_language"], "zh-hans")
        self.assertFalse(data["default_local_asr_vad_filter"])
        self.assertEqual(data["default_local_asr_batch_size"], 4)
        self.assertIn(8, [item["value"] for item in data["local_asr_batch_sizes"]])
        self.assertEqual(data["default_local_asr_beam_size"], 5)
        self.assertEqual(data["default_prefetch"], 2)
        self.assertIn(0, [item["value"] for item in data["prefetch_options"]])
        self.assertNotIn("default_output_dir", data)
        self.assertNotIn("SILICONFLOW_API_KEY", data)
        self.assertNotIn("BILI_ASR_MODEL_DIR", data)

    def test_local_asr_status_and_install_endpoints(self):
        with mock.patch("web_app.be.check_faster_whisper", return_value=False) as check_mock:
            status, _, body = self._request("GET", "/api/local-asr/status?refresh=1")
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertTrue(data["ok"])
            self.assertFalse(data["installed"])
            check_mock.assert_called_with(force_refresh=True)

        # 跨源请求必须被拒绝
        status, _, body = self._request(
            "POST",
            "/api/local-asr/install",
            {},
            extra_headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertFalse(json.loads(body)["ok"])

        # 非法代理必须被拒绝
        status, _, body = self._request(
            "POST",
            "/api/local-asr/install",
            {"proxy": "--index-url=https://evil.example"},
        )
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(body)["ok"])

        # 已安装 -> 200
        with mock.patch(
            "web_app.start_local_asr_install",
            return_value=("already_installed", {"installed": True, "state": "installed", "message": "ok", "error": "", "logs": []}),
        ):
            status, _, body = self._request("POST", "/api/local-asr/install", {})
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["already_installed"])

        # 安装中 -> 409
        with mock.patch(
            "web_app.start_local_asr_install",
            return_value=("busy", {"installed": False, "state": "installing", "message": "busy", "error": "", "logs": []}),
        ):
            status, _, body = self._request("POST", "/api/local-asr/install", {})
            self.assertEqual(status, 409)
            self.assertFalse(json.loads(body)["ok"])

        # 启动安装 -> 202
        with mock.patch(
            "web_app.start_local_asr_install",
            return_value=("started", {"installed": False, "state": "installing", "message": "go", "error": "", "logs": []}),
        ):
            status, _, body = self._request("POST", "/api/local-asr/install", {})
            self.assertEqual(status, 202)
            self.assertTrue(json.loads(body)["started"])

        # 卸载：跨源 -> 403
        status, _, body = self._request(
            "POST",
            "/api/local-asr/uninstall",
            {},
            extra_headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertFalse(json.loads(body)["ok"])

        # 卸载：未安装 -> 200
        with mock.patch(
            "web_app.start_local_asr_uninstall",
            return_value=("already_uninstalled", {"installed": False, "state": "idle", "message": "ok", "error": "", "logs": []}),
        ):
            status, _, body = self._request("POST", "/api/local-asr/uninstall", {})
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["already_uninstalled"])

        # 卸载：忙碌 -> 409
        with mock.patch(
            "web_app.start_local_asr_uninstall",
            return_value=("busy", {"installed": True, "state": "uninstalling", "message": "busy", "error": "", "logs": []}),
        ):
            status, _, body = self._request("POST", "/api/local-asr/uninstall", {})
            self.assertEqual(status, 409)
            self.assertFalse(json.loads(body)["ok"])

        # 卸载：启动 -> 202
        with mock.patch(
            "web_app.start_local_asr_uninstall",
            return_value=("started", {"installed": True, "state": "uninstalling", "message": "go", "error": "", "logs": []}),
        ):
            status, _, body = self._request("POST", "/api/local-asr/uninstall", {})
            self.assertEqual(status, 202)
            self.assertTrue(json.loads(body)["started"])

    def test_extract_bvid_endpoint(self):
        status, _, body = self._request("POST", "/api/extract-bvid", {"input": SAMPLE_FULL_URL})
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["bvid"], "BV1xx411c7mD")
        self.assertEqual(data["input_type"], "url")

        status, _, body = self._request("POST", "/api/extract-bvid", {"input": "invalid-input"})
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(body)["ok"])

    def test_select_folder_endpoint(self):
        with mock.patch("web_app.pick_output_folder", return_value=self.out_dir):
            status, _, body = self._request("POST", "/api/select-folder", {})
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertTrue(data["ok"])
            self.assertFalse(data["cancelled"])
            self.assertEqual(data["folder_name"], self.out_dir.name)
            self.assertTrue(data["folder_token"])
            self.assertNotIn(str(self.out_dir), body.decode("utf-8"))

        with mock.patch("web_app.pick_output_folder", return_value=None):
            status, _, body = self._request("POST", "/api/select-folder", {})
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["cancelled"])

        with mock.patch("web_app.pick_output_folder", side_effect=RuntimeError("FOLDER_PICKER_BUSY")):
            status, _, body = self._request("POST", "/api/select-folder", {})
            self.assertEqual(status, 409)
            self.assertFalse(json.loads(body)["ok"])

        with mock.patch("web_app.pick_output_folder", side_effect=RuntimeError("picker failed")):
            status, _, body = self._request("POST", "/api/select-folder", {})
            self.assertEqual(status, 500)
            self.assertFalse(json.loads(body)["ok"])

    def test_extract_requires_folder_token_and_valid_input(self):
        status, _, body = self._request("POST", "/api/extract", {"input": "BV1xx411c7mD"})
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(body)["ok"])

        status, _, body = self._request("POST", "/api/extract", {"input": "BV1xx411c7mD", "folder_token": "bad-token"})
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(body)["ok"])

        status, _, body = self._request(
            "POST", "/api/extract", {"input": "no-bv-here", "folder_token": self.folder_token}
        )
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(body)["ok"])

        for bad_opts in (
            {"asr_batch_size": 0},
            {"asr_batch_size": 999},
            {"asr_beam_size": 0},
            {"prefetch": -1},
            {"prefetch": 20},
        ):
            with self.subTest(bad_opts=bad_opts):
                status, _, body = self._request(
                    "POST",
                    "/api/extract",
                    {"input": "BV1xx411c7mD", "folder_token": self.folder_token, **bad_opts},
                )
                self.assertEqual(status, 400)
                self.assertFalse(json.loads(body)["ok"])

    def test_extract_endpoint_routes_local_model_safely(self):
        # faster-whisper 模式优先使用 asr_local_model
        with mock.patch("web_app.run_extraction", return_value={"results": [], "logs": []}) as run_mock:
            status, _, _ = self._request(
                "POST",
                "/api/extract",
                {
                    "input": "BV1xx411c7mD",
                    "folder_token": self.folder_token,
                    "asr_provider": "faster-whisper",
                    "asr_model": "",
                    "asr_local_model": "large-v3-turbo",
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(run_mock.call_args.kwargs["asr_model"], "large-v3-turbo")

        # auto 模式且有硅基流动 Key 时，不得把 asr_local_model 误传给硅基流动
        with mock.patch("web_app.run_extraction", return_value={"results": [], "logs": []}) as run_mock:
            status, _, _ = self._request(
                "POST",
                "/api/extract",
                {
                    "input": "BV1xx411c7mD",
                    "folder_token": self.folder_token,
                    "asr_provider": "auto",
                    "asr_key": "sk-demo",
                    "asr_model": "",
                    "asr_local_model": "large-v3-turbo",
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(run_mock.call_args.kwargs["asr_model"], "")

        # auto 模式且无 Key 时，使用 asr_local_model
        with mock.patch.dict(os.environ, {"SILICONFLOW_API_KEY": ""}, clear=False):
            with mock.patch("web_app.run_extraction", return_value={"results": [], "logs": []}) as run_mock:
                status, _, _ = self._request(
                    "POST",
                    "/api/extract",
                    {
                        "input": "BV1xx411c7mD",
                        "folder_token": self.folder_token,
                        "asr_provider": "auto",
                        "asr_key": "",
                        "asr_model": "",
                        "asr_local_model": "medium",
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(run_mock.call_args.kwargs["asr_model"], "medium")

    def test_history_and_download_require_folder_token(self):
        status, _, _ = self._request("GET", "/api/history")
        self.assertEqual(status, 400)

        tok_q = urllib.parse.quote(self.folder_token)
        status, _, body = self._request("GET", f"/api/history?folder_token={tok_q}")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertNotIn("output_root", payload)
        items = payload["items"]
        self.assertEqual(len(items), 1)
        folder = urllib.parse.quote(items[0]["folder_name"])

        status, _, _ = self._request("GET", f"/api/history/item?folder={folder}")
        self.assertEqual(status, 400)

        status, _, _ = self._request("GET", f"/api/download?folder={folder}&file=subtitle.txt")
        self.assertEqual(status, 400)

        status, headers, body = self._request(
            "GET", f"/api/download?folder_token={tok_q}&folder={folder}&file=subtitle.txt"
        )
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertEqual(body.decode("utf-8"), "测试文本")

        status, _, _ = self._request(
            "GET", f"/api/download?folder_token={tok_q}&folder={folder}&file=secret.env"
        )
        self.assertEqual(status, 400)

        status, _, _ = self._request(
            "GET", f"/api/download?folder_token={tok_q}&folder=..&file=subtitle.txt"
        )
        self.assertEqual(status, 400)

    def test_delete_history_endpoint(self):
        # 跨源拒绝
        status, _, body = self._request(
            "POST",
            "/api/history/delete",
            {"folder_token": self.folder_token, "folder": "BV1xx411c7mD_p1_Demo"},
            extra_headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403)
        self.assertFalse(json.loads(body)["ok"])

        # 缺少 folder_token -> 400
        status, _, _ = self._request("POST", "/api/history/delete", {"folder": "BV1xx411c7mD_p1_Demo"})
        self.assertEqual(status, 400)

        # 路径穿越 -> 400
        status, _, _ = self._request(
            "POST",
            "/api/history/delete",
            {"folder_token": self.folder_token, "folder": "../secret"},
        )
        self.assertEqual(status, 400)

        # 正常删除 -> 200 且历史列表为空
        status, _, body = self._request(
            "POST",
            "/api/history/delete",
            {"folder_token": self.folder_token, "folder": "BV1xx411c7mD_p1_Demo"},
        )
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["deleted"]["folder_name"], "BV1xx411c7mD_p1_Demo")
        self.assertFalse((self.out_dir / "BV1xx411c7mD_p1_Demo").exists())

        # 再次删除 -> 404
        status, _, _ = self._request(
            "POST",
            "/api/history/delete",
            {"folder_token": self.folder_token, "folder": "BV1xx411c7mD_p1_Demo"},
        )
        self.assertEqual(status, 404)

        tok_q = urllib.parse.quote(self.folder_token)
        status, _, body = self._request("GET", f"/api/history?folder_token={tok_q}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["items"], [])


class TestLocalAsrInstallHelpers(unittest.TestCase):
    def setUp(self):
        self.orig_status = dict(web_app._LOCAL_ASR_STATUS)
        self.orig_logs = list(web_app._LOCAL_ASR_LOGS)
        web_app._LOCAL_ASR_STATUS.update({
            "state": "idle",
            "message": "",
            "error": "",
            "started_at": None,
            "finished_at": None,
        })
        web_app._LOCAL_ASR_LOGS.clear()

    def tearDown(self):
        web_app._LOCAL_ASR_STATUS.clear()
        web_app._LOCAL_ASR_STATUS.update(self.orig_status)
        web_app._LOCAL_ASR_LOGS.clear()
        web_app._LOCAL_ASR_LOGS.extend(self.orig_logs)

    def test_sanitize_and_validate_proxy(self):
        sample = f"Installing into {sys.prefix}\\Lib\\site-packages"
        sanitized = web_app._sanitize_install_line(sample)
        self.assertNotIn(sys.prefix, sanitized)
        self.assertIn("<env>", sanitized)

        self.assertEqual(web_app._validate_pip_proxy("http://127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertIsNone(web_app._validate_pip_proxy("   "))
        for bad in ("--extra-index-url", "ftp://127.0.0.1:21", "http://127.0.0.1:7890 --upgrade"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    web_app._validate_pip_proxy(bad)

        cmd = web_app._build_local_asr_install_cmd("http://127.0.0.1:7890")
        self.assertEqual(cmd[0], sys.executable)
        self.assertIn("faster-whisper", cmd)
        self.assertIn("--proxy", cmd)

    def test_install_worker_success_updates_status_and_sanitizes_logs(self):
        class FakeProc:
            def __init__(self, lines, returncode):
                self.stdout = iter(lines)
                self._returncode = returncode

            def wait(self, timeout=None):
                return self._returncode

            def poll(self):
                return self._returncode

        fake_proc = FakeProc([f"Successfully installed in {sys.prefix}\n"], 0)
        with (
            mock.patch("web_app.subprocess.Popen", return_value=fake_proc),
            mock.patch("web_app.be.check_faster_whisper", return_value=True),
        ):
            web_app._run_local_asr_install_worker([sys.executable, "-m", "pip", "install", "faster-whisper"])
            status = web_app.get_local_asr_status(refresh=False)

        self.assertEqual(status["state"], "installed")
        self.assertTrue(status["installed"])
        joined = "\n".join(status["logs"])
        self.assertNotIn(sys.prefix, joined)
        self.assertIn("<env>", joined)

    def test_install_worker_reports_missing_pip(self):
        class FakeProc:
            stdout = iter(["No module named pip\n"])

            def wait(self, timeout=None):
                return 1

            def poll(self):
                return 1

        with mock.patch("web_app.subprocess.Popen", return_value=FakeProc()):
            web_app._run_local_asr_install_worker([sys.executable, "-m", "pip", "install", "faster-whisper"])

        status = web_app.get_local_asr_status(refresh=False)
        self.assertEqual(status["state"], "error")
        self.assertIn("ensurepip", status["error"])

    def test_plan_local_asr_install_fallbacks(self):
        installer, cmd, extra_env = web_app._plan_local_asr_install(
            "http://127.0.0.1:7890",
            has_pip=True,
            uv_bin="/usr/bin/uv",
            has_ensurepip=True,
        )
        self.assertEqual(installer, "pip")
        self.assertEqual(cmd[0], sys.executable)
        self.assertEqual(extra_env, {})

        installer, cmd, extra_env = web_app._plan_local_asr_install(
            "http://127.0.0.1:7890",
            has_pip=False,
            uv_bin="D:/tools/uv/uv.exe",
            has_ensurepip=True,
        )
        self.assertEqual(installer, "uv")
        self.assertEqual(cmd[:5], ["D:/tools/uv/uv.exe", "pip", "install", "--python", sys.executable])
        self.assertEqual(cmd[-1], "faster-whisper")
        self.assertEqual(extra_env["HTTP_PROXY"], "http://127.0.0.1:7890")
        self.assertEqual(extra_env["HTTPS_PROXY"], "http://127.0.0.1:7890")

        installer, cmd, extra_env = web_app._plan_local_asr_install(
            None,
            has_pip=False,
            uv_bin="",
            has_ensurepip=True,
        )
        self.assertEqual(installer, "ensurepip+pip")
        self.assertEqual(cmd[0], sys.executable)
        self.assertEqual(extra_env, {})

        with self.assertRaises(RuntimeError):
            web_app._plan_local_asr_install(
                None,
                has_pip=False,
                uv_bin="",
                has_ensurepip=False,
            )

    def test_install_worker_bootstraps_ensurepip_before_pip(self):
        calls = []

        class FakeProc:
            def __init__(self, lines, returncode=0):
                self.stdout = iter(lines)
                self._returncode = returncode

            def wait(self, timeout=None):
                return self._returncode

            def poll(self):
                return self._returncode

        def fake_popen(cmd, **kwargs):
            calls.append(cmd)
            if "ensurepip" in cmd:
                return FakeProc(["Installing pip\n"], 0)
            return FakeProc(["Successfully installed faster-whisper\n"], 0)

        with (
            mock.patch("web_app.subprocess.Popen", side_effect=fake_popen),
            mock.patch("web_app.be.check_faster_whisper", return_value=True),
        ):
            web_app._run_local_asr_install_worker(
                [sys.executable, "-m", "pip", "install", "faster-whisper"],
                installer="ensurepip+pip",
            )
            status = web_app.get_local_asr_status(refresh=False)

        self.assertEqual(len(calls), 2)
        self.assertIn("ensurepip", calls[0])
        self.assertIn("faster-whisper", calls[1])
        self.assertEqual(status["state"], "installed")
        self.assertTrue(status["installed"])

    def test_plan_and_worker_uninstall_local_asr(self):
        uninstaller, cmd = web_app._plan_local_asr_uninstall(has_pip=True, uv_bin="D:/tools/uv/uv.exe")
        self.assertEqual(uninstaller, "pip")
        self.assertEqual(cmd[:5], [sys.executable, "-m", "pip", "uninstall", "-y"])
        self.assertEqual(cmd[-1], "faster-whisper")

        uninstaller, cmd = web_app._plan_local_asr_uninstall(has_pip=False, uv_bin="D:/tools/uv/uv.exe")
        self.assertEqual(uninstaller, "uv")
        self.assertEqual(cmd, ["D:/tools/uv/uv.exe", "pip", "uninstall", "--python", sys.executable, "faster-whisper"])

        with self.assertRaises(RuntimeError):
            web_app._plan_local_asr_uninstall(has_pip=False, uv_bin="")

        class FakeProc:
            stdout = iter([f"Uninstalled faster-whisper from {sys.prefix}\n"])

            def wait(self, timeout=None):
                return 0

            def poll(self):
                return 0

        with (
            mock.patch("web_app.subprocess.Popen", return_value=FakeProc()),
            mock.patch("web_app.be.clear_whisper_models", return_value=1) as clear_mock,
            mock.patch("web_app.be.check_faster_whisper", return_value=False),
        ):
            web_app._run_local_asr_uninstall_worker(cmd, uninstaller="uv")
            status = web_app.get_local_asr_status(refresh=False)

        clear_mock.assert_called_once()
        self.assertEqual(status["state"], "idle")
        self.assertFalse(status["installed"])
        joined = "\n".join(status["logs"])
        self.assertNotIn(sys.prefix, joined)
        self.assertIn("已释放 1 个已加载模型实例", joined)


class TestSeasonExtractionWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp.name)
        self.server = web_app.create_server(host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.folder_token = web_app.register_selected_dir(self.out_dir)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        with web_app._SEASON_JOBS_LOCK:
            self.orig_jobs = dict(web_app._SEASON_JOBS)
            web_app._SEASON_JOBS.clear()

    def tearDown(self):
        with web_app._SEASON_JOBS_LOCK:
            web_app._SEASON_JOBS.clear()
            web_app._SEASON_JOBS.update(self.orig_jobs)
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def _request(self, method: str, path: str, payload: dict | None = None, extra_headers: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def _sample_season(self):
        return {
            "id": 555,
            "title": "合集测试",
            "mid": 9,
            "intro": "",
            "episode_count": 2,
            "sections": [{"id": 1, "title": "正片", "type": 1, "episode_count": 2}],
            "episodes": [
                {
                    "index": 1,
                    "bvid": "BV1aa411c7m1",
                    "aid": 1,
                    "cid": 101,
                    "title": "第一集",
                    "duration": 60,
                    "section_id": 1,
                    "section_title": "正片",
                    "videos": 1,
                    "is_multi_page": False,
                },
                {
                    "index": 2,
                    "bvid": "BV1bb411c7m2",
                    "aid": 2,
                    "cid": 102,
                    "title": "第二集",
                    "duration": 80,
                    "section_id": 1,
                    "section_title": "正片",
                    "videos": 1,
                    "is_multi_page": False,
                },
            ],
        }

    def test_query_video_details_returns_season_without_probing_other_episodes(self):
        season = self._sample_season()
        fake_info = {
            "bvid": "BV1aa411c7m1",
            "aid": 1,
            "title": "第一集",
            "author": "UP",
            "duration": 60,
            "pages": [{"page": 1, "cid": 101, "part": "P1", "duration": 60}],
            "season": season,
        }
        with (
            mock.patch("web_app.be.fetch_video_info", return_value=fake_info),
            mock.patch("web_app.be.fetch_subtitle_list", return_value=[]) as sub_mock,
        ):
            res = web_app.query_video_details("BV1aa411c7m1")
        self.assertEqual(sub_mock.call_count, 1)
        self.assertEqual(res["video"]["season"]["id"], 555)

    def test_season_endpoints_validation_and_background_execution(self):
        # 跨源拒绝
        status, _, _ = self._request(
            "POST",
            "/api/season/extract",
            {"input": "BV1aa411c7m1", "folder_token": self.folder_token},
            extra_headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403)

        # 未知任务 -> 404
        status, _, _ = self._request("GET", "/api/season/status?job_id=missing")
        self.assertEqual(status, 404)

        # 缺少 folder_token -> 400
        status, _, _ = self._request("POST", "/api/season/extract", {"input": "BV1aa411c7m1"})
        self.assertEqual(status, 400)

        # 非合集视频 -> 400
        no_season = {
            "bvid": "BV1aa411c7m1",
            "aid": 1,
            "title": "单视频",
            "author": "UP",
            "duration": 60,
            "pages": [{"page": 1, "cid": 101, "part": "P1", "duration": 60}],
            "season": None,
        }
        with mock.patch("web_app.be.fetch_video_info", return_value=no_season):
            status, _, body = self._request(
                "POST",
                "/api/season/extract",
                {"input": "BV1aa411c7m1", "folder_token": self.folder_token},
            )
            self.assertEqual(status, 400)
            self.assertIn("合集", json.loads(body)["error"])

        # 正常合集后台任务（1 成功 + 1 失败），并校验下载嵌套文件
        season = self._sample_season()
        seed_info = {
            "bvid": "BV1aa411c7m1",
            "aid": 1,
            "title": "第一集",
            "author": "UP",
            "duration": 60,
            "pages": [{"page": 1, "cid": 101, "part": "第一集", "duration": 60}],
            "season": season,
        }

        def fake_fetch_info(bvid, ssl_verify=True, proxy=None):
            if bvid == "BV1bb411c7m2":
                raise RuntimeError("视频已失效")
            return seed_info

        with (
            mock.patch("web_app.be.fetch_video_info", side_effect=fake_fetch_info),
            mock.patch(
                "web_app.be.fetch_subtitle_list",
                return_value=[{"lan": "ai-zh", "lan_doc": "中文（自动生成）", "subtitle_url": "//example.com/s.json"}],
            ),
            mock.patch(
                "web_app.be.download_subtitle_json",
                return_value=("合集字幕正文", [{"from": 0.0, "to": 1.0, "content": "合集字幕正文"}]),
            ),
        ):
            status, _, body = self._request(
                "POST",
                "/api/season/extract",
                {
                    "input": "BV1aa411c7m1",
                    "folder_token": self.folder_token,
                    "episodes": [1, 2],
                    "page_mode": "1",
                },
            )
            self.assertEqual(status, 202)
            job_id = json.loads(body)["job_id"]

            snap = None
            for _ in range(50):
                st, _, sbody = self._request("GET", f"/api/season/status?job_id={urllib.parse.quote(job_id)}")
                self.assertEqual(st, 200)
                snap = json.loads(sbody)
                if snap["state"] != "running":
                    break
                threading.Event().wait(0.05)

        self.assertIsNotNone(snap)
        self.assertEqual(snap["state"], "completed")
        self.assertEqual(snap["succeeded"], 1)
        self.assertEqual(snap["failed"], 1)
        self.assertEqual(len(snap["results"]), 1)
        folder_rel = snap["results"][0]["folder_name"]
        self.assertEqual(folder_rel, "合集测试_season555/01_BV1aa411c7m1_p1_第一集")
        self.assertNotIn(str(self.out_dir), json.dumps(snap, ensure_ascii=False))

        # 通过 /api/download 下载嵌套目录里的字幕
        tok_q = urllib.parse.quote(self.folder_token)
        folder_q = urllib.parse.quote(folder_rel)
        dl_status, dl_headers, dl_body = self._request(
            "GET",
            f"/api/download?folder_token={tok_q}&folder={folder_q}&file=subtitle.txt",
        )
        self.assertEqual(dl_status, 200)
        self.assertEqual(dl_body.decode("utf-8"), "合集字幕正文")
        self.assertNotIn("%2F", dl_headers.get("Content-Disposition", ""))
        self.assertTrue((self.out_dir / "合集测试_season555" / "season_manifest.json").is_file())

    def test_season_web_worker_prefetches_while_transcribing(self):
        season = self._sample_season()
        info_map = {
            "BV1aa411c7m1": {
                "bvid": "BV1aa411c7m1",
                "aid": 1,
                "title": "第一集",
                "author": "UP",
                "duration": 60,
                "pages": [{"page": 1, "cid": 101, "part": "第一集", "duration": 60}],
                "season": season,
            },
            "BV1bb411c7m2": {
                "bvid": "BV1bb411c7m2",
                "aid": 2,
                "title": "第二集",
                "author": "UP",
                "duration": 80,
                "pages": [{"page": 1, "cid": 102, "part": "第二集", "duration": 80}],
                "season": season,
            },
        }
        asr1_started = threading.Event()
        dl2_done = threading.Event()

        def fake_dl(_url, output_path, ssl_verify=True, proxy=None):
            if "02_BV1bb411c7m2" in output_path:
                self.assertTrue(asr1_started.wait(timeout=3.0))
                Path(output_path).write_bytes(b"fake2")
                dl2_done.set()
                return
            Path(output_path).write_bytes(b"fake1")

        def fake_asr(audio_path, **kwargs):
            self.assertEqual(kwargs.get("batch_size"), 8)
            self.assertEqual(kwargs.get("beam_size"), 2)
            if "01_BV1aa411c7m1" in audio_path:
                asr1_started.set()
                self.assertTrue(dl2_done.wait(timeout=3.0))
                return "第一集", [{"start": 0.0, "end": 1.0, "text": "第一集"}], {"language": "zh", "batch_size": 8}
            return "第二集", [{"start": 0.0, "end": 1.0, "text": "第二集"}], {"language": "zh", "batch_size": 8}

        with (
            mock.patch("web_app.be.fetch_video_info", side_effect=lambda bv, **_kw: info_map[bv]),
            mock.patch("web_app.be.fetch_subtitle_list", return_value=[]),
            mock.patch("web_app.be.check_faster_whisper", return_value=True),
            mock.patch("web_app.be.fetch_audio_url", return_value={"url": "https://example.com/a.m4a"}),
            mock.patch("web_app.be.download_audio_direct", side_effect=fake_dl),
            mock.patch("web_app.be.transcribe_faster_whisper", side_effect=fake_asr),
        ):
            status, _, body = self._request(
                "POST",
                "/api/season/extract",
                {
                    "input": "BV1aa411c7m1",
                    "folder_token": self.folder_token,
                    "episodes": [1, 2],
                    "page_mode": "1",
                    "asr_provider": "faster-whisper",
                    "asr_batch_size": 8,
                    "asr_beam_size": 2,
                    "prefetch": 2,
                },
            )
            self.assertEqual(status, 202)
            job_id = json.loads(body)["job_id"]

            snap = None
            for _ in range(100):
                st, _, sbody = self._request("GET", f"/api/season/status?job_id={urllib.parse.quote(job_id)}")
                self.assertEqual(st, 200)
                snap = json.loads(sbody)
                if snap["state"] != "running":
                    break
                threading.Event().wait(0.05)

        self.assertTrue(dl2_done.is_set())
        self.assertEqual(snap["state"], "completed")
        self.assertEqual(snap["succeeded"], 2)
        self.assertEqual(snap["failed"], 0)
        self.assertTrue(any("[预下载]" in line for line in snap["logs"]))
        self.assertEqual(snap["results"][0]["metadata"]["asr_batch_size"], 8)
        temp_dir = self.out_dir / ".temp"
        if temp_dir.is_dir():
            self.assertEqual(list(temp_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
