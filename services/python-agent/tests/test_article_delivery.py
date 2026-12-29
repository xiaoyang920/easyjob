import json
import os
import unittest
from copy import deepcopy
from unittest.mock import AsyncMock, patch

os.environ.setdefault('DEEPSEEK_API_KEY', 'offline-test')
os.environ.setdefault('ZHIPUAI_API_KEY', 'offline-test')
os.environ.setdefault('AGENT_SERVICE_KEY', 'offline-service-key-32-bytes-long!!')

from app.graph.staged_runtime import final_gate, used_evidence
from app.services.answer_stream import DirectAnswerStream
from app.services.article_delivery import article_links, present_answer
from app.services.citation_builder import CitationBuilder
from app.services.execution_facts import execution_facts
from app.services.run_history import RunHistory
from app.services.run_service import public_run_result
from app.services.stream_delivery import final_frames


REDIS = '2127654196883685379'
HREF = '/article/' + REDIS
GUESSED = 'https://www.easyjob.com' + HREF


def example():
    docs = [('11', '测试', 0), (REDIS, 'Redis', 5), (REDIS, 'Redis', 7),
            (REDIS, 'Redis', 8), ('12', '杭州天气', 7)]
    sources, _ = CitationBuilder().build([
        dict(article_id=aid, title=title, content=f'正文{n}', chunk_index=n, section_path=[title, f'章节{n}'])
        for aid, title, n in docs], 'native_3_0:')
    return {'reply': f'最接近后端的是 Redis。站内链接：{GUESSED}\n依据[native_3_0:2][native_3_0:3][native_3_0:4]。'
                     '另一个章节[native_3_0:4]。其他候选[native_3_0:1][native_3_0:5]。',
            'citations': [c.to_dict() for c in sources],
            'articles': [{'articleId': aid} for aid in ('11', REDIS, '12')]}


class ArticleDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def test_one_badge_per_article_preserving_all_sections_and_original_audit_data(self):
        raw = example()
        original = deepcopy(raw)
        result = public_run_result(raw)
        self.assertEqual(raw, original)
        self.assertEqual(len(result['citations']), 3)
        redis = result['citations'][1]
        self.assertEqual(redis['href'], HREF)
        self.assertEqual([f['chunkIndex'] for f in redis['fragments']], [5, 7, 8])
        self.assertEqual(redis['fragments'][1]['sectionPath'], ['Redis', '章节7'])
        self.assertEqual(redis['fragments'][2]['excerpt'], '正文8')
        self.assertIn('章节8', redis['excerpt'])
        self.assertEqual(present_answer(result), result)
        self.assertEqual(result['articles'], [{'articleId': REDIS}])
        self.assertIn(f'[查看文章]({HREF})', result['reply'])
        self.assertEqual(result['reply'].count('[native_3_0:2]'), 2)
        self.assertNotIn('[native_3_0:4]', result['reply'])

    def test_negative_search_keeps_evidence_without_recommendation_cards(self):
        result = present_answer({**example(), 'reply': '未找到 Spring Boot 入门文章。'
            '测试[native_3_0:1]、Redis[native_3_0:2]、天气[native_3_0:5]均不匹配。'})
        self.assertEqual(result['articles'], [])
        self.assertEqual(len(result['citations']), 3)

    def test_links_are_relative_and_require_verified_ids(self):
        sources = example()['citations']
        for value in (GUESSED, 'www.easyjob.com' + HREF, HREF, '<' + GUESSED + '>', 'https://other.example' + HREF):
            with self.subTest(value=value):
                self.assertEqual(article_links(value, sources), (f'[查看文章]({HREF})', {REDIS}))
        self.assertEqual(article_links(f'[Redis]({GUESSED}?foo=1)', sources)[0], f'[Redis]({HREF})')
        for value in (GUESSED, '[文章](/article/123)', 'https://easyjob.com/article/0',
                      'https://www.easyjob.com/article/unknown', 'https://www.easyjob.com/article/12/'):
            self.assertEqual(article_links(value, []), ('（未核实站内链接）', set()))

    def test_code_web_sources_user_text_and_drafts_survive(self):
        web = {'id': 'web1', 'url': 'https://example.org' + HREF}
        sample = example()
        text = f"代码 `{GUESSED}`\n```md\n{GUESSED} [native_3_0:3]\n```\n[外部]({web['url']})[web1]"
        result = present_answer({**sample, 'reply': text, 'citations': [*sample['citations'], web]})
        self.assertEqual(result['articles'], [])
        self.assertEqual(result['reply'], text)
        self.assertEqual(result['citations'][-1], web)
        self.assertEqual(present_answer({**sample, 'draft_article_id': '42'})['reply'], sample['reply'])
        self.assertEqual(present_answer({'content': GUESSED, 'role': 'user'}, history=True)['content'], GUESSED)

    async def test_history_and_replay_match_live_without_mutating_old_messages(self):
        sample = example()
        for source in sample['citations']:
            source.pop('href')  # Old rows predate the href field.
        live = public_run_result(sample)
        old = dict(role='assistant', content=sample['reply'], articleCards=sample['articles'], citations=sample['citations'])
        history = await RunHistory().history(1, 2, [old], turn_ids=[])
        self.assertEqual(history[0]['content'], live['reply'])
        self.assertEqual(history[0]['citations'], live['citations'])
        self.assertEqual(history[0]['articleCards'], live['articles'])
        self.assertIn(GUESSED, old['content'])
        frames = list(final_frames({'result_json': json.dumps(sample), 'status': 'succeeded'}))
        self.assertNotIn('www.easyjob.com', ''.join(frames))
        self.assertEqual(json.loads(frames[1].split('__CITATIONS__:')[1]), live['citations'])

    async def test_final_gate_and_preview_do_not_publish_the_invented_host(self):
        raw = example()
        preview = DirectAnswerStream(min_interval=0)
        frames = []
        with patch('app.graph.staged_runtime.assert_run', AsyncMock()):
            final = await final_gate({'final_reply': raw['reply'], 'delivery_evidence': raw})
        self.assertNotIn('www.easyjob.com', final['final_reply'])
        for piece in ('https://www.easyjob.com', 'https://www.easyjob.com/art', GUESSED, GUESSED + '。'):
            frames.extend(preview.publish_text('turn', '站内链接：' + piece, raw['citations'], execution_facts({}), False))
        self.assertNotIn('www.easyjob.com', ''.join(f.get('content', '') for f in frames))
        sources, cards = used_evidence(f'[Redis]({HREF})', raw['citations'], raw['articles'])
        self.assertEqual([s['articleId'] for s in sources], [REDIS])
        self.assertEqual(cards, [{'articleId': REDIS}])
