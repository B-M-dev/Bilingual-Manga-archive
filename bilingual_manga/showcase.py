"""Helpers shared by the listing views, porting the pagination and ENG/JP/ALL
selection logic from ``MangaShowcase.svelte``."""

import math


def paginate_showcase(titles, ls, page):
    """
    Replicate MangaShowcase's paging:
      * ls "en"/"jp" -> 24 per page, ls "all"/other -> 12 per page
      * returns the slice for the requested page plus paging metadata.
    """
    if ls not in ("en", "jp"):
        ls = "all"

    per_page = 24 if ls in ("en", "jp") else 12
    total = len(titles)
    num_pages = max(1, math.ceil(total / per_page)) if total else 1

    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    if page < 1 or page > num_pages:
        page = 1

    start = (page - 1) * per_page
    items = titles[start:start + per_page]

    pages = list(range(1, num_pages + 1))
    # MangaShowcase shows only the 5-page window containing the current page
    # (Math.ceil(xi/5) == Math.ceil(page/5)).
    group = (page - 1) // 5
    page_group = [p for p in pages if (p - 1) // 5 == group]
    return {
        "items": items,
        "ls": ls,
        "page": page,
        "num_pages": num_pages,
        "pages": pages,
        "page_group": page_group,
        "has_pagination": num_pages > 1,
        "prev_page": page - 1,
        "next_page": page + 1,
    }


def slugify_genre(value):
    """Mirror the genre slug normalisation used in manga-genre/[slug]."""
    s = value.replace(" ", "-").replace("'", "").lower()
    return s
