import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from video_ai.language import describe, respond, vector_index
from video_ai.server import app


def cue(start, text):
    return dict(startSec=start, endSec=start + 3, kind="speech", text=text)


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
