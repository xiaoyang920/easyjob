import unittest
from unittest.mock import AsyncMock, patch

from app.tools.public_queries import PUBLIC_QUERIES
from app.tools.public_videos import read_video, search_videos

VIDEO = 'f' * 32


class PublicVideoTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_only(self):
        self.assertIs(PUBLIC_QUERIES['search_videos'], search_videos)
        self.assertIsNone(read_video.cache)
        with patch('app.tools.public_videos._public_video', AsyncMock(return_value=None)) as request:
            self.assertEqual('unavailable', (await read_video.handler(VIDEO)).data['status'])
            request.assert_awaited_once_with('/' + VIDEO + '/analysis')
            with self.assertRaises(ValueError):
                await read_video.handler('../secret')

    async def test_video_result(self):
        page = {'items': [{'id': VIDEO, 'title': '示例', 'matchStartSec': 8.5, 'other': 'excluded'}]}
        with patch('app.tools.public_videos._public_video', AsyncMock(return_value=page)):
            item = (await search_videos.handler('测试')).data['items'][0]
            self.assertEqual('/video/' + VIDEO, item['href'])
            self.assertEqual(8.5, item['matchStartSec'])
            self.assertNotIn('other', item)

    async def test_read_nearby_only(self):
        data = {'status': 'ready', 'summary': '示例', 'chapters': [], 'summaryMode': 'extract',
                'segments': [{'startSec': i, 'endSec': i + 1} for i in range(50)]}
        with patch('app.tools.public_videos._public_video', AsyncMock(return_value=data)):
            result = await read_video.handler(VIDEO, 25)
            self.assertEqual(25, result.data['segments'][0]['startSec'])
            self.assertEqual(6, len(result.data['segments']))
