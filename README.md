# LookupLantern

**Lets a local model read only the parts of a web page that match the question.**

An add-on for [Open WebUI](https://github.com/open-webui/open-webui). This is an independent project. It is not affiliated with or endorsed by Open WebUI.

A long web page can fill the whole memory of a small local model, and cutting it off after the first few thousand letters often cuts off the answer. This add-on reads the page, picks the paragraphs, list entries and table rows that match the question, and gives the model only those, in page order. It needs no extra server, no second model and no key of its own.

> **Please read this first**
>
> - **Your searches go to the search provider you chose** in Open WebUI. **Pages are opened from your own internet address**, so web sites see it.
> - **Web pages can lie, and they can try to give your model orders.** The add-on tells the model that page text is untrusted, but no wording makes that safe. Be careful with models that can also send messages, run code or change things.
> - Picking is done by comparing words. It can miss the right part, and the model can still misread it. Check important answers at the source.
> - Tools and functions in Open WebUI are Python code that runs on your server. Read these two files before you install them.

## What is in here

| File | What it is |
| --- | --- |
| `page_reader.py` | A **tool** with two functions: `search_sources` and `read_page`. |
| `lookup_limit.py` | Optional. A **filter** that ends endless lookups and keeps their results small. It also works without the page reader, for Open WebUI's own `search_web` and `fetch_url`. |
| `tests/` | Tests with invented pages and a small web server on your own machine. |

## How this differs from what Open WebUI already does

Open WebUI has its own web search. Try that first; it may be all you need. In version 0.12.5 its `fetch_url` tool gives the model the text of the whole page, or cuts it at a number of characters that you set. It does not pick the parts that match the question. That picking is what this add-on is for.

Other projects do related things. Compare them before you choose:

- [SourceWeave Web Search](https://github.com/MRNAQA/sourceweave-web-search) also has focused reading, and more features. It runs SearXNG, Crawl4AI and Redis or Valkey next to it.
- [Matasoft Web Search](https://openwebui.com/t/zlatko/matasoft_web_search) uses SearXNG and can open pages that need a browser.
- [async_webscraper_openwebui](https://github.com/zallison/async_webscraper_openwebui) is a page scraper for Open WebUI.

This one is small: two files to paste. In return it can't read pages that build their text in a browser.

## What you need

- **Open WebUI 0.12.5.** The add-on uses internal parts of it, listed below, and was tried in that version only. Other versions may break it.
- A model that can call tools, with *Function Calling* under *Advanced Params* not set to *Legacy*.
- A search provider set up in Open WebUI. `read_page` works without one when you give it an address.

## Set up the page reader

1. In **Admin Panel > Settings > Web Search**, turn on *Web Search* and choose a *Web Search Engine*. Providers with an official API and your own SearXNG are both there. The key stays in Open WebUI; this add-on never sees it. The *DDGS* choice there has no official API behind it: it reads search sites' result pages.
2. In **Workspace > Tools**, choose *Create*, paste `page_reader.py` and save.
3. In **Workspace > Models**, open your model and add the tool under *Tools*. If the list is empty, choose *Create* and pick your model as the *Base Model*. Under *Builtin Tools*, turn off *Web Search*, so it doesn't have two ways to do the same thing.
4. If other people use your server, decide under *Access* in the tool's menu who may use it. Searching also needs their normal web search permission.

Then ask something that needs a page, such as "What does this page say about opening hours?" with a link.

## Set up the lookup limit (optional)

1. In **Admin Panel > Functions**, choose *Create*, paste `lookup_limit.py`, save and turn it on.
2. Add it to your model under *Filters* (**Workspace > Models**), or switch on *Global* in the function's menu.

What it does:

- After a set number of searches and page reads, or a set amount of text, it takes the lookup tools away and tells the model to answer with what it has.
- It refuses the same lookup twice, and a third read of one page.
- It shortens long results, keeping the parts that match the question, and leaves out the oldest results of a long chat first. The saved chat is not changed.

If two tools have a function with the same name, Open WebUI puts the tool's ID in front of one of them. Then add that longer name to the filter's `tools` setting.

## Settings

Both files have settings in Open WebUI (the *Valves* button next to each one).

### Page reader

| Setting | Default | Meaning |
| --- | --- | --- |
| `page_bytes` | `5000` | Page text that one read returns, in bytes. One English letter is one byte; many other scripts use two or three. Titles, links and notes come on top. |
| `max_results` | `6` | Most search results. Open WebUI's own number (3 at first) also applies, so raise that one too. |
| `retry_empty_search` | on | Search once more with simpler words when nothing was found. This is a second request to your provider. |
| `search_seconds`, `page_seconds` | `30`, `25` | Time limits. The second one counts once for loading a page and once for reading it. |
| `max_page_mb` | `6` | Of a larger page only the first part is read. A larger PDF is refused. |
| `page_languages` | empty | Languages to ask web sites for, such as `de, en;q=0.5`. |
| `added_text_tags` | six names | Blocks that are not part of the question; see below. |
| `ignored_words` | small English words | Words that say nothing about the subject. Replace them if you ask in another language. |
| `memory_check` | `all words` | Holds back searches and addresses with words that are only known from saved memories. `names` looks only at capitalised words and longer numbers; `off` turns it off. See *Keeping it safe*. |
| `memory_tags` | five names | Tags of the blocks that hold saved memories. |
| `minor_sections` | English titles | Sections that count less, such as *References*. They repeat the words of the question without answering it. |
| `refused_patterns` | empty | Extra regular expressions, one per line. A search or address that matches is not sent. |

### Lookup limit

| Setting | Default | Meaning |
| --- | --- | --- |
| `tools` | `search_sources, read_page, search_web, fetch_url` | Names of the tools to limit. |
| `max_lookups` | `10` | Searches and page reads for one answer. |
| `max_answer_bytes` | `34000` | Text from lookups for one answer. |
| `max_result_bytes` | `7800` | Text from one lookup. |
| `max_history_bytes` | `42000` | Text from all lookups in the chat that the model sees. |
| `context_tokens` | `0` (off) | Your model's context size. When set, lookups also stop when the prompt, by a rough estimate, leaves no room for the answer. |
| `answer_tokens` | `4096` | That room. |
| `priority` | `100` | Order among filters. A high number runs late. |

The defaults are meant for a context of roughly 32,000 tokens or more. With less, lower the three byte settings; for 8,000 tokens, try `12000`, `5000` and `12000`, and set `context_tokens`. These are starting points, not measured values.

## Good to know

- **Saved memories are not the question.** Memory add-ons often put what they know about you in front of your message. If that text counts as the question, the page is searched for your hobbies instead of for what you asked. So the reader uses the message as you typed it, when Open WebUI passes it along. Otherwise it leaves out the blocks named in `added_text_tags`. If your memory add-on uses another tag, add it there and to `memory_tags`.
- **Tables** keep each row on one line and carry the column names along.
- **PDFs** work when they contain text. Scans don't. At most 80 pages are read.
- **Prices, hours and dates** that a page only carries as data for search engines are read too.
- **The page's own date** is passed on with its age in days, so the model can notice old pages. When a page gives no date for itself, the first date marked on it is used, which can be wrong.
- Chinese, Japanese and Korean text is compared in pairs of characters. Plurals are only understood for English endings.
- A page stays in memory for ten minutes, for a second question about it. Nothing is written to disk by the add-on.

## Keeping it safe

- **No private addresses.** The reader refuses addresses inside your home or server network and on the machine itself. It checks the address, the answer of the name lookup that is used to connect, and every redirect. It does so even when local addresses are allowed in Open WebUI. Your administrator's list of blocked sites also applies.
- **No proxy.** Proxy settings of the server are not used for pages, because a proxy would look up names out of sight of that check.
- **No getting around blocks.** The reader says what it is in its user agent, sends no cookies and does not log in. When a site refuses it, it stops and tells the model to use another source. It opens single pages for a person who asked and does not follow links by itself. It does not read `robots.txt`.
- **Obvious secrets are not sent.** A search or address with something like a key, a password or an e-mail address in it is refused, also when it is percent-coded, spaced out or written with look-alike letters. The simpler second search and every redirect are checked too. This is a simple check, **not a privacy filter**: phone numbers, street addresses and whatever you type yourself go through.
- **Words from saved memories are held back.** The model sees your memories while it writes a search, and it does use them: asked for a shop "near me", it searches for your home town. So a search or address is not sent when it holds a word that stands in a memory block, but not in what you typed in this chat or in what a lookup in this chat found. The model is told to try without it, or to ask you. If you want the town searched, write it.
  - **What this can't catch:** other words for the same thing ("gardening" when the memory says "dahlias"), translations, short words, and everyday words such as "home" or "work". Memories in a block without a known tag, in your own system prompt, or fetched by the model with Open WebUI's own memory and chat history tools. To rule those last ones out, turn off *Memory* and *Chat History* under *Builtin Tools*.
  - It can also hold back a harmless search, when an ordinary word happens to stand in a memory. Then the model needs a second try. With `names` that is rarer, but hobbies and illnesses go through.
- Error texts from the search provider are not given to the model, because they can contain a key. Open WebUI may still write them to its own log.

## Parts of Open WebUI that it uses

No Open WebUI code was copied or adapted. The files call these internal parts, as they are in version 0.12.5:

| Part | For |
| --- | --- |
| `open_webui.tools.builtin.search_web` | Searching with the provider you chose |
| `open_webui.models.config.Config` | Reading whether web search is on, and the permissions |
| `open_webui.utils.access_control.has_permission` | Checking that the user may search the web |
| `open_webui.retrieval.web.utils.validate_url` | The administrator's list of allowed and blocked sites |
| `open_webui.utils.tools.get_updated_tool_function` | Passing the newest messages to a tool that the filter limits |
| the filter's `request` step, and `tools` and `user_message` in the metadata | Limiting tools, and the message as typed |

## Tests

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

Python 3.11 or newer. The tests use stand-ins for Open WebUI and a web server on `127.0.0.1`. They search nothing and open no real page. All names, memories and keys in them are invented.

## What has been tried, and what has not

Both files were installed by these steps in one empty Open WebUI 0.12.5, with one local model that calls tools by itself, the *DDGS* search and about twenty questions. That covered a very long page, a table, a list, PDFs, a page that refuses readers, private addresses, the lookup limit and invented memories. It showed faults that the tests had missed, and those are fixed. **It was a short trial, not a measurement: it says nothing about how often answers are right.** In particular, not tested:

- other models, and other Open WebUI versions than 0.12.5 or its slim edition
- search providers with a key
- a search that finds nothing at all, in the real app: the provider answered even nonsense with something
- other languages than English on real pages, and right-to-left text
- real memory add-ons (a small stand-in was used), other filters, and tools that ask for approval first
- many people using it at once

Part of a home AI called Myka. [How Myka fits together](https://github.com/LukaPetty/myka) shows the whole setup.

## License

[MIT](LICENSE)
