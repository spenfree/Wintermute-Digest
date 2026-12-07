# Wintermute Digest

An early daily news-roundup script (April 2026). It fetches articles from a set of RSS sources, scores them, builds a briefing, and can email it on a schedule.

The runnable files and a full setup guide are in [`Wintermute github-release/`](Wintermute%20github-release/):

- `news_digest.py` — the digest script
- `run_digest.bat` — a one-click runner for Windows
- `SETUP.md` — install, API keys, scheduling, and the optional feedback loop

This is the first public version of the digest. The current NewsDesk pipeline, which gathers, ranks, writes, lints, and hands a brief to a Grok Bot, is in [newsdesk-pipeline](https://github.com/spenfree/newsdesk-pipeline).

## License

The files in this repository are provided for reuse. Add an MIT license if you fork and redistribute.
