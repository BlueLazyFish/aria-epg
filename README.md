# Aria UK + US with a TV guide

Takes the [Aria](https://github.com/aria-tv/aria) playlists, fills in guide IDs
for the UK and US channels from [epgshare01](https://epgshare01.online/epgshare01/)
and publishes the result to GitHub Pages once a day.

| File | Contents |
|---|---|
| `aria-ukus.m3u` | Stable UK and US channels only |
| `aria-plus.m3u` | All of `aria+.m3u`, with UK and US guide IDs |
| `guide.xml.gz` | Guide for the matched channels |
| `report.tsv` | How each channel was matched |

## Setup

1. Publish this folder as a GitHub repository.
2. In the repository: Settings → Pages → Source → **GitHub Actions**.
3. Actions → *Build playlist and guide* → **Run workflow**.
4. In TiviMate add `https://USER.github.io/REPO/aria-plus.m3u`.

## Fixing a match

Add `"UK1|Channel name": "Guide.ID.uk"` to `overrides.json` (`US2|` for US
channels). Use `null` to give a channel no guide.
IDs from the US local stations guide (`...-DT.us_locals1`) also work there.
