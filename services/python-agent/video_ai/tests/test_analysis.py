import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from video_ai.language import describe, respond, select_frame_lines, vector_index
from video_ai.pipeline import analyze, ocr_lines
from video_ai.server import app


def cue(start, text):
    return dict(startSec=start, endSec=start + 3, kind="speech", text=text)


def tsv(*lines):
    return "\n".join(
        f"5\t1\t1\t1\t{i}\t{j}\t{j*50}\t0\t30\t20\t{score}\t{word}"
        for i, line in enumerate(lines) for j, (word, score) in enumerate(line))


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"VIDEO_AI_TOKEN": "test"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.segments = [cue(0, "第一章 Redis 缓存"), cue(101, "第二章 数据库事务")]
        self.data = {"segments": self.segments}

    def test_temporal_scope(self):
        answer = respond(self.data, "刚才说了什么", 105)
        self.assertEqual([self.segments[1]], answer["citations"])
        self.assertEqual("extract", answer["mode"])
        self.assertEqual("empty", respond(self.data, "当前画面", 64)["mode"])
        self.assertEqual("empty", respond(self.data, "量子物理", 0)["mode"])

    def test_mixed_citations(self):
        self.data["segments"] = [cue(i, "字幕") for i in range(10)]
        self.data["segments"][1]["kind"] = "frame"
        self.assertEqual("mixed", respond(self.data, "总结", None)["citations"][0]["kind"])

    def test_semantic_query(self):
        os.environ.update(VIDEO_MODEL_BASE="http://local/v1", VIDEO_EMBEDDING_MODEL="test")
        with patch("video_ai.language.model_request", side_effect=[
            {"data": [{"index": 1, "embedding": [0, 1]}, {"index": 0, "embedding": [1, 0]}]},
            {"data": [{"index": 0, "embedding": [1, 0]}]}
        ]):
            self.data["_vectors"] = vector_index(self.segments)
            answer = respond(self.data, "内存加速", None)
            self.assertEqual([self.segments[0]], answer["citations"])

    def test_provider_failure_preserves_evidence(self):
        os.environ.update(VIDEO_MODEL_BASE="http://local/v1", VIDEO_CHAT_MODEL="test")
        with patch("video_ai.language.model_request", side_effect=httpx.ConnectError("offline")):
            self.assertEqual("extract", describe(self.segments)["summaryMode"])
            self.assertEqual("extract", respond(self.data, "Redis", None)["mode"])

    def test_no_fake_chapter_times(self):
        with patch("video_ai.language.chat", return_value='{"summary":"示例","tags":["缓存"],"titles":["基础","进阶"]}'):
            result = describe(self.segments)
            self.assertEqual("model", result["summaryMode"])
            self.assertEqual([0, 101], [c["startSec"] for c in result["chapters"]])
        self.assertEqual("empty", describe([])["summaryMode"])

    def test_ocr_removes_icons_and_keeps_technical_text(self):
        text = tsv([("co", 43), ("Agent", 43), ("Session", 97), ("Hub", 95)],
                   [("ec", 59)], [("©", 93), ("原始", 97), ("需求", 96)],
                   [("{O", 56), ("补充回归测试", 94)],
                   [("C++", 97), ("C#", 96), ("checkout.test.ts", 98), ("2", 98), ("passed", 94)])
        self.assertEqual(["Agent Session Hub", "原始需求", "补充回归测试", "C++ C# checkout.test.ts 2 passed"],
                         ocr_lines(text))

    def test_frame_selection_uses_only_local_lines_and_deduplicates(self):
        visual = [(1, ["角标", "正文"], ""), (3, ["正文", "下一步"], ""), (6, ["结果"], "图示")]
        with patch("video_ai.language.chat", return_value='{"0":[1],"1":[0,1],"2":[99]}'):
            selected = select_frame_lines(visual, 7)
        self.assertEqual(["正文", "下一步", "结果\n图示"], [c["text"] for c in selected])
        self.assertEqual(7, selected[-1]["endSec"])
        for response in ('{"0":[],"1":[],"2":[]}', '{"0":[],"1":["伪造"],"99":[1]}', "not JSON"):
            with patch("video_ai.language.chat", return_value=response):
                self.assertIn("正文", select_frame_lines(visual, 7)[0]["text"])

    def test_short_clip_extract_jumps_to_actual_evidence(self):
        cues = [cue(0, "角标"), cue(5, "共用一条时间线。"), cue(14, "自动保存任务。"),
                cue(18, "继续"), cue(26, "验证结果"), cue(33, "两项测试通过。")]
        result = describe(cues)
        self.assertEqual([5, 14, 33], [c["startSec"] for c in result["chapters"]])
        self.assertNotIn("角标", result["summary"])
        self.assertIn("两项测试通过", result["summary"])

    @patch("video_ai.pipeline.av.open")
    def test_silent_video_skips_asr_badge_and_preserves_real_chapter_positions(self, opened):
        video = opened.return_value.__enter__.return_value
        video.duration = 36000000
        video.streams.video = [object()]
        video.streams.audio = [object()]
        frames = [(1, "起始"), (16, "接力"), (32, "验证")]
        with patch("video_ai.pipeline.speech", return_value=[]), patch("video_ai.pipeline.frames", return_value=frames), \
             patch("video_ai.pipeline.read_frame", side_effect=lambda image: image), \
             patch("video_ai.language.chat", side_effect=['{"0":[0],"1":[0],"2":[0]}',
                   '{"summary":"跨助手接力。","titles":["共享任务","切换助手","测试通过"]}']):
            result = analyze("demo.mp4")
        self.assertEqual(["ocr"], result["modes"])
        self.assertEqual("跨助手接力。", result["summary"])
        self.assertEqual([1, 16, 32], [c["startSec"] for c in result["chapters"]])

    def test_article_references(self):
        with patch("video_ai.language.chat", return_value="内容摘要"):
            answer = respond(self.data, "总结", None, True)
            self.assertEqual("model", answer["mode"])
            self.assertEqual([0, 101], [c["startSec"] for c in answer["citations"]])

    def test_internal_auth(self):
        with TestClient(app) as client:
            self.assertEqual(403, client.post("/analyze", content=b"bad").status_code)
            self.assertEqual(403, client.post("/respond", json={}).status_code)
            response = client.post("/respond", json={"analysis": self.data, "question": "Redis"},
                                   headers={"Authorization": "Bearer test"})
            self.assertEqual(200, response.status_code)
            self.assertEqual(0, response.json()["citations"][0]["startSec"])
