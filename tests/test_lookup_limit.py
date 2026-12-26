import asyncio
import json
import unittest

import fakes

L = fakes.load('lookup_limit')
PAGE = '\n'.join(f'Line {n} tells about boats and the old harbour wall.' for n in range(600))
DEEP = PAGE + '\nThe last ferry leaves at 21:15.\n' + PAGE


def called(n, name, params):
    return {'role': 'assistant', 'content': '', 'tool_calls': [{'id': f'c{n}', 'function': {'name': name, 'arguments': json.dumps(params)}}]}


def result(n, content):
    return {'role': 'tool', 'tool_call_id': f'c{n}', 'content': content}


class Case(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.filter, self.seen = L.Filter(), []

        async def read_page(url, question='', __messages__=None):
            self.seen.append((url, __messages__))
            return json.dumps({'ok': True, 'source_url': url, 'question': question, 'text': DEEP, 'text_note': '', 'links': [
                {'title': 'x' * 100, 'url': f'https://pages.example/{n}' + 'y' * 400} for n in range(8)]})

        async def fetch_url(url):
            return DEEP

        async def clock():
            return 'noon'
        self.tools = {'read_page': {'tool_id': 'any', 'callable': read_page}, 'fetch_url': {'tool_id': 'builtin', 'callable': fetch_url},
                      'clock': {'tool_id': 'c', 'callable': clock}}
        self.metadata = {'tools': dict(self.tools), 'user_message': {'content': 'When does the last ferry leave?'}}

    def body(self, *more, **extra):
        return {'messages': [{'role': 'system', 'content': 'Be brief.'}, {'role': 'user', 'content': 'When does the last ferry leave?'}, *more],
                'tools': [{'type': 'function', 'function': {'name': name}} for name in self.tools], 'tool_choice': 'auto', **extra}

    async def run_filter(self, *more, **extra):
        return await self.filter.request(self.body(*more, **extra), self.metadata)

    async def call(self, name='read_page', **params):
        function = await fakes.get_updated_tool_function(self.metadata['tools'][name]['callable'], {'__messages__': ['newest'], '__files__': []})
        return await function(**params)

    async def test_result_is_shortened_to_the_matching_part(self):
        await self.run_filter()
        got = await self.call(url='https://pages.example/a', question='last ferry')
        self.assertLessEqual(len(got.encode()), 7800)
        self.assertIn('21:15', json.loads(got)['text'])
        self.assertEqual(self.seen[0][1], ['newest'], 'the tool still gets the newest messages')
        plain = await self.call('fetch_url', url='https://pages.example/b')
        self.assertLessEqual(len(plain.encode()), 7800)
        self.assertIn('21:15', plain)

    async def test_repeats(self):
        await self.run_filter()
        ask = lambda url, question: self.call(url=url, question=question)
        self.assertTrue(json.loads(await ask('https://pages.example/a', 'ferry'))['ok'])
        self.assertIn('already made', await ask('https://pages.example/a/#x', 'Ferry '))
        self.assertTrue(json.loads(await ask('https://pages.example/a', 'price'))['ok'])
        self.assertIn('read twice', await ask('https://pages.example/a', 'mayor'))
        self.assertEqual(len(self.seen), 2)

    async def test_stops_after_the_limit(self):
        self.filter.valves.max_lookups = 3
        body = await self.run_filter()
        self.assertEqual(len(body['tools']), 3)
        self.assertEqual(len(body['messages']), 2, 'nothing is added while lookups are open')
        got = await asyncio.gather(*(self.call(url=f'https://pages.example/{n}', question='ferry') for n in range(9)))
        self.assertEqual(len(self.seen), 3)
        self.assertEqual(sum('limit for this answer' in text for text in got), 6)
        body = await self.run_filter()
        self.assertEqual([t['function']['name'] for t in body['tools']], ['clock'])
        self.assertEqual(body['messages'][1], {'role': 'system', 'content': L.STOP})
        self.assertEqual(await self.call('clock'), 'noon')

    async def test_total_size(self):
        await self.run_filter()
        got = [await self.call(url=f'https://pages.example/{n}', question='ferry') for n in range(10)]
        self.assertLessEqual(sum(len(text.encode()) for text in got if json.loads(text)['ok']), 34_000)
        self.assertLess(len(self.seen), 10)

    async def test_failing_tool_gives_its_space_back(self):
        async def broken(url):
            raise RuntimeError('x')
        self.metadata['tools']['fetch_url'] = {'callable': broken}
        await self.run_filter()
        with self.assertRaises(RuntimeError):
            await self.call('fetch_url', url='https://pages.example/a')
        self.assertEqual((self.metadata[L.STATE]['bytes'], self.metadata[L.STATE]['calls']), (0, 1))

    async def test_no_tools_left(self):
        self.filter.valves.max_lookups = 1
        self.tools.pop('clock')
        self.metadata['tools'].pop('clock')
        body = await self.run_filter(called(1, 'read_page', {'url': 'https://pages.example/a'}), result(1, 'text'))
        self.assertNotIn('tools', body)
        self.assertNotIn('tool_choice', body)

    async def test_old_results_are_left_out_first_and_the_chat_is_kept(self):
        old = [m for n in range(8) for m in (called(n, 'fetch_url', {'url': f'https://pages.example/{n}'}), result(n, DEEP))]
        sent = self.body()
        sent['messages'][1:1] = [{'role': 'user', 'content': 'Earlier'}, *old]
        before = json.dumps(sent)
        body = await self.filter.request(sent, self.metadata)
        self.assertEqual(json.dumps(sent), before)
        shown = [len(m['content'].encode()) for m in body['messages'] if m['role'] == 'tool']
        self.assertEqual(len(shown), 8)
        self.assertLess(sum(shown), 43_000)
        self.assertGreater(shown[-1], shown[0])
        self.assertEqual(self.metadata[L.STATE]['calls'], 0, 'lookups of earlier answers do not count')

    async def test_answer_that_goes_on_after_a_pause(self):
        await self.run_filter(called(1, 'read_page', {'url': 'https://pages.example/a', 'question': 'ferry'}), result(1, 'text'))
        self.assertEqual(self.metadata[L.STATE]['calls'], 1)
        self.assertIn('already made', await self.call(url='https://pages.example/a', question='ferry'))

    async def test_context_size(self):
        self.filter.valves.context_tokens = 8192
        picture = {'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + 'A' * 900_000}}]}
        body = await self.run_filter(picture)
        self.assertIn('tools', body, 'a picture counts as a picture, not as its letters')
        body = await self.run_filter({'role': 'assistant', 'content': 'x' * 20_000})
        self.assertEqual([t['function']['name'] for t in body['tools']], ['clock'])

    async def test_other_chats_are_untouched(self):
        body = {'messages': [{'role': 'user', 'content': 'Hi'}]}
        self.assertIs(await self.filter.request(body, {}), body)
        self.assertIs(await self.filter.request(body, None), body)

    async def test_a_fault_never_stops_the_chat(self):
        body = self.body({'role': 'tool', 'tool_call_id': [], 'content': 'x'})
        with self.assertLogs(L.log, 'WARNING'):
            self.assertIs(await self.filter.request(body, self.metadata), body)


class Fit(unittest.TestCase):
    def test_always_fits_and_stays_json(self):
        rows = [{'title': f'T{n}', 'link': f'https://pages.example/{n}', 'snippet': 'é"\\ ' * 60} for n in range(9)]
        page = json.dumps({'ok': True, 'text': '港"\\\n' * 3000, 'links': [{'title': 't', 'url': 'https://pages.example/' + 'z' * 900}] * 8})
        for text in (json.dumps(rows), json.dumps({'ok': True, 'results': rows}), page, json.dumps({'a': 'b' * 9000})):
            for limit in (1200, 2000, 4000):
                got = L.fit(text, limit, 'ferry')
                self.assertLessEqual(len(got.encode()), limit)
                value = json.loads(got)
                for row in value if isinstance(value, list) else value.get('results', []):
                    self.assertIn(row, rows, 'a row is whole or absent')
        self.assertEqual(L.fit('short', 100), 'short')


if __name__ == '__main__':
    unittest.main()
