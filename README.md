# Knowledge Base

Offline Twitter archive visualizer for saved content.

This project reads a Twitter/X archive zip directly, extracts bookmark-like saved items, clusters them into topics, and renders a local static dashboard.

Important note: the archive at `twitter-2026-04-10-94fd63d8fb56ae3aad7f6cd7a935ce8437ef832231c98352654111f3bcc16cd7.zip` does **not** contain a bookmark export file. The pipeline therefore falls back to `data/like.js` and marks the source clearly in the UI. If a future archive includes `bookmark.js` or `bookmarks.js`, the script will use that instead.

## Local usage

1. Build the analysis JSON:

```bash
python scripts/build_archive_analysis.py \
  --archive /mnt/win/arch-linux/archuser/Downloads/twitter-2026-04-10-94fd63d8fb56ae3aad7f6cd7a935ce8437ef832231c98352654111f3bcc16cd7.zip \
  --output site/data/analysis.json
```

2. Serve the static site:

```bash
cd site
python -m http.server 8000
```

3. Open `http://localhost:8000`.

## Files

- `scripts/build_archive_analysis.py`: archive parsing, clustering, keyword extraction, and JSON generation
- `site/index.html`: local dashboard shell
- `site/styles.css`: visual design
- `site/app.js`: dashboard rendering and interaction

