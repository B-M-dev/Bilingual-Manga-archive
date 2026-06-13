# Bilingual Manga (home) — Django port

A Python/Django re-implementation of **B-M-dev/Bilingual_Manga-home--src-**
(originally SvelteKit + Express). 

The download feature has been removed. All CDN/IPFS image files are assumed to
already exist locally. Manga page images are stored in the `tar_ipfs/` directory as
one `.tar` archive per CID (`ipfs/<cid>.tar`); each archive is extracted into
`ipfs_cache/` the first time a page from that CID is requested, then served
from there.

## Setup

1. Download the manga you want or all the manga from the torrent files,the tar files must be directly inside tar_ipfs folder.Please seed.

2. Install and run(Type these commands in commandline):

   pip install -r requirements.txt

   python manage.py runserver 0.0.0.0:3000

3. Open http://0.0.0.0:3000 (or the LAN IP printed at startup).

Questions contact bilingualmanga@protonmail.com


