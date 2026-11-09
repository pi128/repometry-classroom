"""Walking a paginated REST endpoint, one conditional request per page.

Pages are followed through the `Link` header rather than by incrementing a `page`
parameter ourselves. GitHub builds those URLs and they carry whatever else the
endpoint needs; constructing them by hand means guessing at that, and guessing
wrong looks like a short result set rather than an error.

This module deliberately does **not** decide when to stop early. A 304 on page one
means something different for a list ordered by update time than for one ordered
by creation time, and only the sync strategy knows which it asked for. Each page
is reported with enough information for the caller to decide, and no policy is
baked in here.
"""

import re
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any

from app.github.rest import RestFetcher

_LINK = re.compile(r'<(?P<url>[^>]+)>;\s*rel="(?P<rel>[^"]+)"')


def parse_link_header(value: str | None) -> dict[str, str]:
    """Turn `<url>; rel="next", <url>; rel="last"` into a mapping.

    Returns an empty mapping when the header is absent, which is how GitHub says
    "this is the only page".
    """
    if not value:
        return {}
    return {m.group("rel"): m.group("url") for m in _LINK.finditer(value)}


@dataclass(frozen=True)
class Page:
    number: int
    url: str
    items: list[Any]
    #: GitHub confirmed our cached copy: `items` is empty and the request was free.
    not_modified: bool
    has_next: bool
    #: True when the page cap stopped us while GitHub still had more.
    truncated: bool
    next_url: str | None = None


async def paginate(
    fetcher: RestFetcher,
    path: str,
    *,
    params: Mapping[str, Any] | None = None,
    max_pages: int,
    interactive: bool = False,
    conditional: bool = True,
) -> AsyncIterator[Page]:
    """Yield each page of a list endpoint.

    `max_pages` is a hard stop so that one enormous repository cannot run
    forever. When it triggers, the final page is marked `truncated` -- silently
    stopping would read as "we covered everything", which is the one thing a
    truncated sync must never look like.
    """
    url = path
    page_params: Mapping[str, Any] | None = params
    number = 0

    while True:
        number += 1
        result = await fetcher.get(
            url, params=page_params, interactive=interactive, conditional=conditional
        )

        links = parse_link_header(result.link)
        next_url = links.get("next")

        # A 304 has no body. The items are unchanged, not empty, and the caller
        # is told which of those it is.
        items: list[Any] = []
        if not result.not_modified and isinstance(result.payload, list):
            items = result.payload

        at_cap = number >= max_pages and next_url is not None

        yield Page(
            number=number,
            url=url,
            items=items,
            not_modified=result.not_modified,
            has_next=next_url is not None,
            truncated=at_cap,
            next_url=next_url,
        )

        if next_url is None or at_cap:
            return

        url = next_url
        # The next URL already carries every parameter GitHub wants repeated.
        page_params = None
