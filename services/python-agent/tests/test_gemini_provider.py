import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from langchain_core.messages import AIMessage, ChatMessage
from pydantic import ValidationError

from app import config
from app.graph.main_agent import BrowserDecision, MainDecision, build_main_messages, decision_budget_schema
from app.graph.state_factory import create_initial_state
from app.services.browser_control import BROWSER_TOOLS
from app.services.decision_contract import parse_decision
from app.services.gemini_decision import gemini_decision_schema
from app.models.main_tool import BUILTIN_REQUESTS, request_name
from app.tools.public_queries import PRIVATE_QUERY_TOOLS, WEB_QUERY_TOOLS


class GeminiProviderTests(unittest.TestCase):
    def test_deepseek_preserves_model_options(self):
        with patch.object(config.settings, 'LLM_PROVIDER', 'deepseek'), patch.object(config, 'TracedChatOpenAI') as build:
            config.get_llm(temperature=0.25, max_tokens=512)
        self.assertEqual(build.call_args.kwargs['temperature'], 0.25)
        self.assertEqual(build.call_args.kwargs['extra_body'], {'thinking': {'type': 'disabled'}})

    def test_hydrogen_uses_developer_api_without_deepseek_options(self):
        build = Mock()
        with patch.multiple(config.settings, LLM_PROVIDER='gemini', GEMINI_API_KEY='offline-fixture',
                            GEMINI_MODEL='gemini-4-hydrogen', GEMINI_THINKING_LEVEL='low'), patch.dict(
                                sys.modules, {'app.services.gemini_model': SimpleNamespace(TracedGemini=build)}):
            config.get_llm(temperature=0.25, max_tokens=512, extra_body={'thinking': {}})
            self.assertEqual(config.settings.ACTIVE_LLM_MODEL, 'gemini-4-hydrogen')
        self.assertEqual(build.call_args.kwargs, {'model': 'gemini-4-hydrogen', 'api_key': 'offline-fixture',
                                                'vertexai': False, 'thinking_level': 'low', 'max_tokens': 512})

    def test_run_scoped_thinking_level_overrides_default(self):
        build = Mock()
        with patch.multiple(config.settings, LLM_PROVIDER='deepseek', GEMINI_API_KEY='offline-fixture',
                            GEMINI_MODEL='gemini-4-hydrogen', GEMINI_THINKING_LEVEL='low'), patch.dict(
                                sys.modules, {'app.services.gemini_model': SimpleNamespace(TracedGemini=build)}):
            with config.use_llm_provider('gemini', 'high'):
                config.get_llm(max_tokens=256)
            self.assertEqual(config.active_thinking_level(), 'low')
        self.assertEqual(build.call_args.kwargs['thinking_level'], 'high')

    def test_neon_has_its_own_model_and_keeps_gemini_streaming_schema(self):
        build = Mock()
        with patch.multiple(config.settings, GEMINI_API_KEY='offline-fixture', GEMINI_NEON_ENABLED=True,
                            GEMINI_MODEL='gemini-4-hydrogen', GEMINI_THINKING_LEVEL='medium'), patch.dict(
                                sys.modules, {'app.services.gemini_model': SimpleNamespace(TracedGemini=build)}):
            with config.use_llm_provider('gemini-neon'):
                config.get_llm(max_tokens=512)
                self.assertEqual(config.settings.ACTIVE_LLM_MODEL, 'gemini-4-neon')
                self.assertEqual(config.active_thinking_level(), 'low')
            with config.use_llm_provider('gemini-neon', 'xhigh'):
                config.get_llm(max_tokens=512)
        self.assertEqual(build.call_args.kwargs, {'model': 'gemini-4-neon', 'api_key': 'offline-fixture',
                                                'vertexai': False, 'thinking_level': 'xhigh', 'max_tokens': 512})
        with config.use_llm_provider('gemini-neon'):
            messages = build_main_messages(create_initial_state(7, '你好', []))
        self.assertIn('JSON Schema', messages[0].content)

    def test_neon_opt_in_requires_the_gemini_key(self):
        adapter = SimpleNamespace()
        with patch('app.services.gemini_model', adapter, create=True), patch.multiple(
            config.settings, GEMINI_API_KEY='offline-fixture', GEMINI_NEON_ENABLED=False,
            GEMINI_MODEL='gemini-4-hydrogen', GEMINI_THINKING_LEVEL='low',
        ):
            self.assertIn('gemini', config.available_chat_models())
            self.assertNotIn('gemini-neon', config.available_chat_models())
            with config.use_llm_provider('gemini-neon'), self.assertRaisesRegex(ValueError, 'GEMINI_NEON_ENABLED'):
                config.get_llm()
            config.settings.GEMINI_NEON_ENABLED = True
            self.assertEqual(config.available_chat_models()['gemini-neon'], 'Gemini 4 Neon')
            config.settings.GEMINI_API_KEY = ''
            self.assertNotIn('gemini-neon', config.available_chat_models())

    def test_location_context_uses_standard_roles_on_gemini(self):
        state = create_initial_state(7, '今天天气怎么样', [])
        state['approximate_location'] = '杭州市'
        with patch.object(config.settings, 'DEEPSEEK_BASE_URL', 'https://api.deepseek.com/v1'):
            with patch.object(config.settings, 'LLM_PROVIDER', 'deepseek'):
                self.assertTrue(any(isinstance(msg, ChatMessage) and msg.role == 'latest_reminder'
                                    for msg in build_main_messages(state)))
            with patch.object(config.settings, 'LLM_PROVIDER', 'gemini'):
                messages = build_main_messages(state)
        self.assertFalse(any(isinstance(msg, ChatMessage) for msg in messages))
        self.assertEqual(json.loads(messages[1].content)['approximate_location'], '杭州市')

    def test_main_projection_keeps_parameter_types_and_excludes_browser_tools(self):
        schema = gemini_decision_schema(MainDecision, excluded_tools=BROWSER_TOOLS)
        self.assertEqual(len(schema['properties']), 15)
        self.assertEqual(schema['required'], schema['propertyOrdering'])
        self.assertEqual(schema['propertyOrdering'][-1], 'user_reply')
        alternatives = schema['properties']['tool_call']['anyOf']
        self.assertEqual(len(alternatives), len(BUILTIN_REQUESTS) + 1)
        definitions = schema['$defs']
        self.assertFalse(any('Browser' in name for name in definitions))
        self.assertEqual(definitions['KnowledgeArgs']['properties']['query']['type'], 'string')
        self.assertIn('query', definitions['KnowledgeArgs']['required'])
        self.assertNotIn('maxLength', definitions['KnowledgeArgs']['properties']['query'])

    def test_browser_authorization_keeps_private_tools_hidden_and_array_limits_local(self):
        with config.use_llm_provider('gemini-neon'):
            schema = decision_budget_schema({'browser_session_id': 'linked'})['function']['parameters']
        union = next(branch['oneOf'] for branch in schema['properties']['tool_call']['anyOf'] if 'oneOf' in branch)
        names = {schema['$defs'][branch['$ref'].rsplit('/', 1)[-1]]['properties']['name']['const'] for branch in union}
        expected = {request_name(req) for req in BUILTIN_REQUESTS} - PRIVATE_QUERY_TOOLS
        if not config.settings.AGENT_WEB_SEARCH_ENABLED:
            expected -= {'web_search', 'read_webpage', *WEB_QUERY_TOOLS}
        self.assertEqual(names, expected | BROWSER_TOOLS)
        self.assertTrue(BROWSER_TOOLS < names)
        self.assertNotIn('maxItems', schema['properties']['answer_dependencies'])
        self.assertNotIn('maxItems', schema['$defs']['EvidenceAssessment']['properties']['selected_ids'])
        raw = AIMessage(content=json.dumps({'action': 'answer', 'user_reply': '正文',
                                            'answer_dependencies': [f'tool_{i}' for i in range(33)]}))
        with self.assertRaises(ValidationError):
            parse_decision({'raw': raw}, MainDecision, gemini_json=True)

    def test_browser_projection_removes_local_constraints_but_keeps_tool_shapes(self):
        schema = gemini_decision_schema(BrowserDecision)
        properties = schema['properties']
        definitions = schema['$defs']
        tools, = [item for item in properties['tool_call']['anyOf'] if 'oneOf' in item]
        names = {definitions[tool['$ref'].rsplit('/', 1)[-1]]['properties']['name']['const']
                 for tool in tools['oneOf']}
        self.assertEqual(names, BROWSER_TOOLS)
        self.assertNotIn('discriminator', tools)
        self.assertNotIn('maxLength', properties['user_reply'])
        wait = definitions['WaitArgs']
        self.assertEqual(wait['required'], ['durationMs'])
        self.assertEqual(wait['properties']['durationMs']['type'], 'integer')
        self.assertNotIn('minimum', wait['properties']['durationMs'])
        self.assertNotIn('maximum', wait['properties']['durationMs'])
        self.assertEqual(schema['propertyOrdering'][-1], 'user_reply')

        def wait_action(duration):
            content = json.dumps({'action': 'call_tool', 'tool_call': {
                'name': 'browser_wait', 'args': {'durationMs': duration}}})
            return {'raw': AIMessage(content=content, response_metadata={'finish_reason': 'STOP'})}

        self.assertEqual(parse_decision(wait_action(200), BrowserDecision, gemini_json=True).tool_call.name,
                         'browser_wait')
        with self.assertRaises(ValidationError):
            parse_decision(wait_action(199), BrowserDecision, gemini_json=True)

    def test_final_json_validates_raw_text_and_keeps_backend_constraints(self):
        def raw(content, finish='STOP'):
            return {'raw': AIMessage(content=content, response_metadata={'finish_reason': finish})}

        text = '{"action":"answer","user_reply":"正文"}'
        self.assertEqual(parse_decision(raw([{'type': 'text', 'text': text}]),
                                        MainDecision, gemini_json=True).reply, '正文')
        for payload in (raw(text[:-1]), raw(text, 'MAX_TOKENS'),
                        raw('{"action":"answer","action":"answer","user_reply":"正文"}')):
            with self.assertRaises(ValueError):
                parse_decision(payload, MainDecision, gemini_json=True)
        invalid = '{"action":"call_tool","tool_call":{"name":"search_knowledge","args":{"query":""}}}'
        with self.assertRaises(ValidationError):
            parse_decision(raw(invalid), MainDecision, gemini_json=True)
