"""
title: LookupLantern lookup limit
description: Stops endless web lookups and keeps their results small enough for a model with little context.
version: 0.1.0
license: MIT
required_open_webui_version: 0.12.5
"""

import json
import logging
import math
import re

from open_webui.utils.tools import get_updated_tool_function
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

STATE = 'lookup_lantern_limit'
ROOM = 1200  # with less than this many bytes left, another lookup is not worth it
STOP = ('Web lookups are finished for this answer. Answer now with what you have found, link to the pages you used, and '
        'say what stayed open. A limit was reached; that does not mean that no information exists.')
SHORTER = 'Shortened to fit. [...] marks skipped text. What is missing here may still be on the page.'


def dump(value):
    return json.dumps(value, ensure_ascii=False)


def size(value):
    return len((value if isinstance(value, str) else dump(value)).encode('utf-8'))


def refusal(reason):
    return dump({'ok': False, 'error': 'lookup_limit', 'reason': reason,
                 'instruction': 'Nothing new was read. Use what you already have.'})


def words(text):
    """Words, and pairs of characters for text without spaces. Enough to compare a passage with a question."""
    found = set()
    for word in re.findall(r'[^\W_]+', text.lower()):
        if re.match('[぀-ヿ㐀-䶿一-鿿가-힯]', word):
            found.update(word[i:i + 2] for i in range(max(1, len(word) - 1)))
        elif len(word) > 1 or word.isdigit():
            found.add(word[:-1] if len(word) > 3 and word.endswith('s') else word)
    return found


def shorten(text, question, fits):
    """The lines that best match the question, in page order, as many as `fits` allows. Not simply the top of the page."""
    chunks = []
    for line in text.split('\n'):
        for start in range(0, max(1, len(line)), 350):
            piece = line[start:start + 350]
            if chunks and start == 0 and not piece.startswith('## ') and len(chunks[-1]) + len(piece) < 350:
                chunks[-1] += '\n' + piece
            else:
                chunks.append(piece)
    bags, asked = [words(chunk) for chunk in chunks], words(question)
    spread = {word: sum(word in bag for bag in bags) for word in asked}
    scores = [sum(math.log(1 + len(chunks) / spread[word]) for word in asked & bag) for bag in bags]

    def joined(chosen):
        parts, last = [], -1
        for n in sorted(chosen):
            if n != last + 1:
                parts.append('[...]')
            parts.append(chunks[n])
            last = n
        return '\n'.join(parts + ['[...]'] * (last < len(chunks) - 1))

    kept, misses = set(), 0
    for n in sorted(range(len(chunks)), key=lambda n: (-scores[n], n)):
        if fits(joined(kept | {n})):
            kept.add(n)
        else:
            misses += 1
            if misses > 20:  # full
                break
    return joined(kept) if kept else ''


def fit(result, limit, question=''):
    """The same tool result in at most `limit` bytes. JSON stays valid JSON, and links are kept whole or left out."""
    if size(result) <= limit:
        return result
    try:
        value = json.loads(result)
    except ValueError:
        value = result
    if isinstance(value, dict) and isinstance(value.get('text'), str):
        value = {**value, 'text_note': SHORTER}
        question = str(value.get('question') or question)
        while value.get('links') and size({**value, 'text': ''}) > limit / 2:
            value['links'] = value['links'][:-1]
        value['text'] = shorten(value['text'], question, lambda text: size({**value, 'text': text}) <= limit)
        if value['text']:
            return dump(value)
    elif isinstance(value, list) or isinstance(value, dict) and isinstance(value.get('results'), list):
        rows = value if isinstance(value, list) else value['results']
        while rows:
            rows = rows[:-1]
            shorter = rows if isinstance(value, list) else {**value, 'results': rows}
            if rows and size(shorter) <= limit:
                return dump(shorter)
    elif isinstance(value, str):
        text = shorten(value, question, lambda text: size(text) + size(SHORTER) + 2 <= limit)
        if text:
            return text + '\n\n' + SHORTER
    return refusal('there was no room left for this result')


def text_of(content):
    if isinstance(content, list):
        return ' '.join(str(p.get('text') or '') for p in content if isinstance(p, dict) and p.get('type') in ('text', 'input_text'))
    return content if isinstance(content, str) else ''


def prompt_tokens(body):
    """A rough estimate: three bytes a token, and a fixed amount for a picture."""
    total = size(body.get('tools') or [])
    for message in body.get('messages') or []:
        content = message.get('content')
        total += size(text_of(content)) + size(message.get('tool_calls') or [])
        if isinstance(content, list):
            total += 3000 * sum(isinstance(p, dict) and p.get('type') in ('image_url', 'input_image') for p in content)
    return total // 3


def keys_of(name, params):
    """(this exact lookup, the page it reads)"""
    plain = {k: ' '.join(str(v).lower().split()) for k, v in params.items() if k != 'url'}
    page = str(params.get('url') or '').partition('#')[0].rstrip('/')
    return dump([name, page, sorted(plain.items())]), page


def count(state, name, params):
    """Why this lookup would bring nothing new, or None. A page may be read twice, for two different questions."""
    exact, page = keys_of(name, params)
    if exact in state['seen']:
        return 'this lookup was already made; use its result'
    if page and state['pages'].get(page, 0) >= 2:
        return 'this page was already read twice; use those results'
    state['seen'].append(exact)
    if page:
        state['pages'][page] = state['pages'].get(page, 0) + 1
    return None


def limited(original, name, state, valves, question):
    async def lookup(__messages__=None, __files__=None, **params):
        left = valves.max_answer_bytes - state['bytes']
        if state['stopped'] or state['calls'] >= valves.max_lookups or left < ROOM:
            state['stopped'] = True
            return refusal('the limit for this answer is reached')
        state['calls'] += 1  # repeats and failures count too, so a loop always ends
        repeat = count(state, name, params)
        if repeat:
            return refusal(repeat)
        cap = min(valves.max_result_bytes, left)
        state['bytes'] += cap  # set aside first: several lookups may run at once
        spent = 0
        try:
            tool = await get_updated_tool_function(original, {'__messages__': __messages__, '__files__': __files__})
            result = await tool(**params)
            if isinstance(result, str):
                result = fit(result, cap, question)
                spent = size(result)
            return result
        finally:
            state['bytes'] -= cap - spent
    # The app looks at these two before each call to hand the tool the newest messages.
    lookup.__function__ = lookup
    lookup.__extra_params__ = {}
    lookup.limited_original = original
    return lookup


class Filter:
    class Valves(BaseModel):
        priority: int = Field(100, description='Order among filters. A high number runs late, so this one sees the final messages.')
        tools: str = Field('search_sources, read_page, search_web, fetch_url', description='Names of the lookup tools to limit, with commas.')
        max_lookups: int = Field(10, ge=1, le=100, description='Most searches and page reads for one answer.')
        max_answer_bytes: int = Field(34_000, ge=2000, description='Most text from lookups for one answer, in bytes. Four bytes are roughly one English token.')
        max_result_bytes: int = Field(7800, ge=1200, description='Most text from one lookup, in bytes.')
        max_history_bytes: int = Field(42_000, ge=2000, description='Most text from all lookups in the chat that is shown to the model. Older ones are left out first.')
        context_tokens: int = Field(0, ge=0, description='Context size of your model. When set, lookups also stop when the estimated prompt leaves no room for the answer. 0: off.')
        answer_tokens: int = Field(4096, ge=0, description='Room to leave for the answer when context_tokens is set.')

    def __init__(self):
        self.valves = self.Valves()

    async def request(self, body: dict, __metadata__: dict = None) -> dict:
        try:
            return self.apply(body, __metadata__ if isinstance(__metadata__, dict) else {})
        except Exception as error:  # a fault here must not stop the chat
            log.warning('Lookup limit skipped: %s', type(error).__name__)
            return body

    def apply(self, body, metadata):
        valves = self.valves
        names = {name.strip() for name in valves.tools.split(',') if name.strip()}
        messages = body.get('messages') or []
        offered = metadata.get('tools') or {}
        calls = {call.get('id'): call.get('function') or {} for m in messages for call in m.get('tool_calls') or []}
        found = [n for n, m in enumerate(messages)
                 if m.get('role') == 'tool' and (calls.get(m.get('tool_call_id')) or {}).get('name') in names]
        if not found and not names & offered.keys():
            return body
        start = max((n for n, m in enumerate(messages) if m.get('role') == 'user'), default=-1)
        # The message as typed, when the app has it: add-ons may have put saved memories in front of the one in `messages`.
        typed = metadata.get('user_message')
        typed = typed if isinstance(typed, dict) and typed.get('content') else messages[start] if start >= 0 else {}
        question = text_of(typed.get('content'))
        question = question if len(question) <= 400 else ''

        state = metadata.get(STATE)
        if state is None:  # the start of an answer, or one that goes on after a pause
            state = {'calls': 0, 'bytes': 0, 'seen': [], 'pages': {}, 'stopped': False}
            for n in found:
                if n > start:
                    call = calls[messages[n].get('tool_call_id')]
                    try:
                        params = json.loads(call.get('arguments') or '{}')
                    except ValueError:
                        params = {}
                    state['calls'] += 1
                    state['bytes'] += size(text_of(messages[n].get('content')))
                    count(state, call['name'], params if isinstance(params, dict) else {})
            metadata[STATE] = state

        # Shorten what the model sees. The saved chat keeps the full results.
        messages, left = list(messages), valves.max_history_bytes
        for n in reversed(found):
            content = messages[n].get('content')
            asked = str(calls[messages[n].get('tool_call_id')].get('arguments') or '') + ' ' + question
            texts = [p for p in content if isinstance(p, dict) and p.get('type') == 'input_text'] if isinstance(content, list) else []
            shorter = fit(text_of(content), min(valves.max_result_bytes, max(0, left)), asked)
            left -= size(shorter)
            if isinstance(content, str) and shorter != content:
                messages[n] = {**messages[n], 'content': shorter}
            elif texts and shorter != text_of(content):
                rest = [p for p in content if p not in texts]
                messages[n] = {**messages[n], 'content': [{'type': 'input_text', 'text': shorter}, *rest]}
        body = {**body, 'messages': messages}

        full = valves.context_tokens and prompt_tokens(body) + valves.answer_tokens >= valves.context_tokens
        if full or state['calls'] >= valves.max_lookups or valves.max_answer_bytes - state['bytes'] < ROOM:
            state['stopped'] = True

        wrapped = dict(offered)
        for name in names & offered.keys():
            tool = offered[name]
            original = tool.get('callable')
            if callable(original) and not tool.get('direct') and not hasattr(original, 'limited_original'):
                wrapped[name] = {**tool, 'callable': limited(original, name, state, valves, question)}
        if offered:
            metadata['tools'] = wrapped

        if state['stopped']:
            body['tools'] = [t for t in body.get('tools') or [] if (t.get('function') or {}).get('name') not in names]
            choice = body.get('tool_choice')
            if not body['tools'] or isinstance(choice, dict) and (choice.get('function') or {}).get('name') in names:
                body.pop('tool_choice', None)
            if not body['tools']:  # some model servers refuse an empty list
                body.pop('tools')
            at = 1 if messages and messages[0].get('role') == 'system' else 0
            messages.insert(at, {'role': 'system', 'content': STOP})
        return body
