"""Makes the site metadata available to every template, like the SvelteKit
root layout did via the shared ``obj`` store."""

import json

from . import data


def site_meta(request):
    try:
        meta = data.get_meta()
    except (FileNotFoundError, ValueError, KeyError):
        meta = {"inhtml": {}, "cdn": "", "cdn1": "", "ipfsgate": "", "ipfsgate1": ""}

    # Compact search index for the header search overlay (SearchLoader.svelte):
    # match against entit + jptit + search, link to the manga by enid.
    try:
        search_index = [
            {
                "enid": t.get("enid"),
                "en": t.get("entit", ""),
                "jp": t.get("jptit", ""),
                # lowercase haystack, matching the original entit+jptit+search
                "h": f"{t.get('entit','')}{t.get('jptit','')}{t.get('search','')}".lower(),
            }
            for t in data.get_titles()
        ]
    except (FileNotFoundError, ValueError, KeyError):
        search_index = []

    return {
        "meta": meta,
        "inhtml": meta.get("inhtml", {}),
        "search_json": json.dumps(search_index),
    }
