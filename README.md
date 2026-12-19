# UK + US IPTV with a TV guide

Combines the [iptv-org](https://github.com/iptv-org/iptv) UK and US playlists
into one, fills in guide IDs and publishes the result to GitHub Pages daily.

Guide data comes from [epgshare01](https://epgshare01.online/epgshare01/)
(UK, US and US local stations) and [i.mjh.nz](https://i.mjh.nz/) (Pluto TV,
Samsung TV Plus and Plex).

| File | Contents |
|---|---|
| `uk-us.m3u` | All UK and US channels, grouped as "UK \| Sports", "US \| News" and so on |
| `aria-plus.m3u` | Same file, kept so older links keep working |
| `guide.xml.gz` | Guide for the matched channels |
| `report.tsv` | How each channel was matched |

## Setup

1. Settings → Pages → Source → **GitHub Actions**.
2. Actions → *Build playlist and guide* → **Run workflow**.
3. In TiviMate add `https://USER.github.io/REPO/uk-us.m3u`.

## Fixing a match

Add `"UK|Channel name": "Guide.ID.uk"` to `overrides.json` (`US|` for US
channels), using the name without notes like "(720p)". Use `null` to give a
channel no guide. Guide IDs are listed in `report.tsv` and the source guides.
