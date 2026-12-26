"""Stand-ins for the parts of the app that the two files import, and a small web server on this machine."""

import importlib.util
import inspect
import sys
import types
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).resolve().parent.parent

config = {}  # settings the app would hold
searches = []  # every search that was "sent"
answers = []  # what the search provider says, one entry per search
checked = []  # addresses shown to the app's own check
refused_by_app = set()
permitted = {'value': True}
memories = []  # what the app has saved about the person; None: it cannot be read
broken = {'memories': False}


class Config:
    @staticmethod
    async def get(key, default=None):
        return config.get(key, default)


class Memories:
    @staticmethod
    async def get_memories_by_user_id(user_id):
        return None if broken['memories'] else [types.SimpleNamespace(content=text) for text in memories]


async def search_web(query, count=None, __request__=None, __user__=None):
    searches.append(query)
    answer = answers.pop(0) if answers else '[]'
    if isinstance(answer, Exception):
        raise answer
    return answer


def validate_url(url):
    checked.append(url)
    if any(name in url for name in refused_by_app):
        raise ValueError('refused')
    return True


async def has_permission(user_id, key, defaults=None):
    return permitted['value']


async def get_updated_tool_function(function, extra_params):
    """Hands a tool the newest messages if it asks for them, as the app does."""
    names = inspect.signature(function).parameters
    extra = {k: v for k, v in extra_params.items() if k in names}

    async def call(**params):
        return await function(**params, **extra)
    return call


def reset():
    config.clear()
    config.update({'web.search.enable': True, 'web.search.engine': 'example_provider', 'user.permissions': {}})
    for item in (searches, answers, checked, refused_by_app, memories):
        item.clear()
    permitted['value'] = True
    broken['memories'] = False


def load(name):
    contents = {
        'open_webui.models.config': {'Config': Config},
        'open_webui.models.memories': {'Memories': Memories},
        'open_webui.retrieval.web.utils': {'validate_url': validate_url},
        'open_webui.tools.builtin': {'search_web': search_web},
        'open_webui.utils.access_control': {'has_permission': has_permission},
        'open_webui.utils.tools': {'get_updated_tool_function': get_updated_tool_function},
    }
    for path, values in contents.items():
        parts = path.split('.')
        for depth in range(1, len(parts) + 1):
            sys.modules.setdefault('.'.join(parts[:depth]), types.ModuleType('.'.join(parts[:depth])))
        vars(sys.modules[path]).update(values)
    spec = importlib.util.spec_from_file_location(name, ROOT / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Site:
    """Web pages on 127.0.0.1. `names` says which address each invented host name has."""

    def __init__(self, reader, pages, names=None):
        self.reader, self.pages, self.asked = reader, pages, []
        self.names = {'pages.example': ['127.0.0.1'], 'other.example': ['127.0.0.1'], **(names or {})}

    async def __aenter__(self):
        async def answer(request):
            self.asked.append((request.host.partition(':')[0], request.path_qs, dict(request.headers)))
            page = self.pages[request.path]
            if callable(page):
                return await page(request)
            status, kind, body, headers = (*page, {})[:4]
            body = body.encode() if isinstance(body, str) else body
            return web.Response(status=status, body=body, headers={'Content-Type': kind, **headers})

        app = web.Application()
        app.router.add_get('/{path:.*}', answer)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, '127.0.0.1', 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        names = self.names

        class Lookup:
            async def resolve(self, host, port=0, family=0):
                return [{'hostname': host, 'host': address, 'port': port, 'family': 10 if ':' in address else 2, 'proto': 0, 'flags': 0}
                        for address in names[host]]

            async def close(self):
                pass

        self.kept = self.reader.is_public, self.reader.aiohttp.ThreadedResolver
        real = self.reader.is_public
        self.reader.is_public = lambda address: address == '127.0.0.1' or real(address)  # only this test server is let through
        self.reader.aiohttp.ThreadedResolver = Lookup
        return self

    async def __aexit__(self, *error):
        self.reader.is_public, self.reader.aiohttp.ThreadedResolver = self.kept
        await self.runner.cleanup()

    def url(self, path, host='pages.example'):
        return f'http://{host}:{self.port}{path}'


def pdf(pages):
    """A small PDF with one line of text for each entry of each page."""
    objects = ['<< /Type /Catalog /Pages 2 0 R >>',
               f'<< /Type /Pages /Count {len(pages)} /Kids [{" ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))}] >>',
               '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    for n, lines in enumerate(pages):
        text = 'BT /F1 12 Tf 14 TL 50 750 Td ' + ' '.join(f'({line}) Tj T*' for line in lines) + ' ET'
        objects += [f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * n} 0 R '
                    '/Resources << /Font << /F1 3 0 R >> >> >>', f'<< /Length {len(text)} >>\nstream\n{text}\nendstream']
    out, places = b'%PDF-1.4\n', []
    for n, item in enumerate(objects, 1):
        places.append(len(out))
        out += f'{n} 0 obj\n{item}\nendobj\n'.encode()
    table = ''.join(f'{place:010d} 00000 n \n' for place in places)
    return out + (f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n'
                  f'startxref\n{len(out)}\n%%EOF\n').encode()
