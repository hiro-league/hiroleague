"""Hiro reads the web (Hiro Harness, "The web"): a search and a page reader, behind the tools ``web_search`` and
``web_open`` (``tools/web.py``).

- ``addresses.py``: one form for each address, and the addresses a text holds. Pure.
- ``guard.py``: whether an address may be reached: nothing inside the home, by name, number or redirect.
- ``fetch.py``: the core reads a page itself, through the guard, within a size and a time.
- ``page.py``: a page's title, the facts it states about itself and its main text. Pure.
- ``parallel.py``, ``tavily.py``, ``many_sites.py``: the outside services, one client each.
- ``search.py``: the search services in their order; when one fails or finds nothing, the next is asked.
- ``pages.py``: a page opened: read here first, then by Parallel's reader when almost nothing came out.
- ``shown.py``: which addresses this chat holds, and who gave them: Hiro opens no other.
- ``marks.py``: the marks around the web's words.

Nothing fetched is kept: a tool's answer stays on the person's message as any tool's does, and later turns see only
the words searched and each opened page's title and address.
"""
