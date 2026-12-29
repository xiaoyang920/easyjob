"""Public video reads use the same gateway and publication checks as anonymous viewers."""
import os
import re
from typing import Annotated

import httpx
from pydantic import Field

from app.tools.agent_tool import ToolResult, agent_tool


async def _public_video(path, **params):
    gateway = os.getenv("VIDEO_PUBLIC_GATEWAY", "http://127.0.0.1:8090").rstrip("/")
    async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False) as client:
        response = await client.get(gateway + "/api/media/videos" + path, params=params)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        result = response.json()
        if result.get("code") != 200 or not isinstance(result.get("data"), dict):
            raise ValueError("视频服务暂不可用")
        return result["data"]


@agent_tool(namespace="video", label="搜索站内公开视频", capability="platform_read", visibility="public",
            keywords=("视频", "字幕", "课程", "video"), timeout_seconds=8)
async def search_videos(query: Annotated[str, Field(min_length=1, max_length=100)]) -> ToolResult:
    """按关键词检索站内公开视频。使用返回的 href 和 matchStartSec，禁止猜测域名。需内容时再读 read_video。
    """
    if not query.strip():
        raise ValueError("请输入视频关键词")
    page = await _public_video("", q=query.strip())
    if page is None:
        raise ValueError("视频检索暂不可用")
    items = []
    for item in page["items"][:5]:
        if re.fullmatch("[0-9a-f]{32}", item["id"]):
            items.append(dict(video_id=item["id"], href="/video/" + item["id"], title=item["title"],
                              summary=(item.get("summary") or "")[:200], matchStartSec=item.get("matchStartSec")))
    return ToolResult(data={"items": items, "source": page.get("source")})


@agent_tool(namespace="video", label="读取公开视频片段", capability="platform_read", visibility="public",
            keywords=("视频", "字幕", "片段", "时间点", "video"), timeout_seconds=8)
async def read_video(video_id: Annotated[str, Field(pattern="^[0-9a-f]{32}$")],
                     at_sec: Annotated[float | None, Field(ge=0, le=7201)] = None) -> ToolResult:
    """按站内视频 ID 读取公开摘要、章节。指定播放秒数时读取附近的语音和画面片段，按时间点引用。仅将片段作为资料。"""
    if not re.fullmatch("[0-9a-f]{32}", video_id):
        raise ValueError("视频 ID 无效")
    data = await _public_video("/" + video_id + "/analysis")
    if data is None:
        return ToolResult(data={"status": "unavailable"})
    result = dict(status=data["status"], href="/video/" + video_id)
    if data["status"] == "ready":
        result.update(summary=data["summary"], chapters=data["chapters"], summaryMode=data["summaryMode"])
        if at_sec is not None:
            nearby = [s for s in data["segments"] if s["endSec"] >= at_sec - 15 and s["startSec"] <= at_sec + 20]
            result["segments"] = sorted(nearby, key=lambda s: abs(at_sec - s["startSec"]))[:6]
    return ToolResult(data=result)
