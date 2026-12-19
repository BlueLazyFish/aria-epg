#!/usr/bin/env python3
"""Add guide IDs to the UK and US channels in Aria's playlists.

Output goes to ./site. Set PAGES_URL to the address the files are served from.
--local DIR reads already-downloaded source files instead of fetching them.
"""
import argparse, datetime, gzip, io, json, os, re, sys, unicodedata, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ARIA = "https://raw.githubusercontent.com/aria-tv/aria/HEAD/"
EPG = "https://epgshare01.online/epgshare01/"
COUNTRIES = {"United Kingdom": "UK1", "United States": "US2"}
PLAYLISTS = {"aria.m3u": "aria-ukus.m3u", "aria+.m3u": "aria-plus.m3u"}
# Only used through overrides.json; too big to name-match against.
EXTRA_GUIDES = ["US_LOCALS1"]
KEEP_ALL = {"aria+.m3u"}  # these keep other countries' channels, untouched


def fetch(name, url, local):
    if local:
        return (Path(local) / name).read_bytes()
    request = urllib.request.Request(url, headers={"User-Agent": "aria-epg-build"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def norm(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    # Drop bracketed notes, but keep them when they name a western feed.
    text = re.sub(r"[(\[](?![^)\]]*(west|pacific))[^)\]]*[)\]]", "", text)
    text = text.replace("+", " plus ").replace("&", " and ")
    text = re.sub(r"\b(hd|fhd|uhd|sd|4k|1080p|720p)\b", "", text)
    return re.sub(r"[^a-z0-9]", "", text)


def read_guide(data, cutoff, keep=None):
    channels, programmes, described = {}, {}, {}
    root = None
    for event, el in ET.iterparse(gzip.GzipFile(fileobj=io.BytesIO(data)), events=("start", "end")):
        if root is None:
            root = el
        if event == "start":
            continue
        if el.tag == "channel":
            if keep is None or el.get("id") in keep:
                channels[el.get("id")] = el
        elif el.tag == "programme":
            if el.get("stop", "")[:8] >= cutoff and (keep is None or el.get("channel") in keep):
                cid = el.get("channel")
                programmes.setdefault(cid, []).append(el)
                desc = (el.findtext("desc") or "").strip()
                if len(desc) > 20 and desc != (el.findtext("title") or "").strip():
                    described[cid] = described.get(cid, 0) + 1
        else:
            continue
        root.clear()
    return channels, programmes, described


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local")
    args = parser.parse_args()
    here = Path(__file__).parent
    out = here / "site"
    out.mkdir(exist_ok=True)
    base = os.environ.get("PAGES_URL", "").rstrip("/")
    overrides = json.loads((here / "overrides.json").read_text(encoding="utf-8"))
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)).strftime("%Y%m%d")

    guides = {}
    for code in COUNTRIES.values():
        name = f"epg_ripper_{code}.xml.gz"
        channels, programmes, described = read_guide(fetch(name, EPG + name, args.local), cutoff)
        if not programmes:
            sys.exit(f"{name} has no current programmes; keeping the previous build")
        share = {i: described.get(i, 0) / len(p) for i, p in programmes.items()}
        by_name = {}
        # Best-described entries first, so they win when two share a name.
        for cid in sorted(programmes, key=lambda i: (-share[i], i)):
            labels = [d.text or "" for d in channels[cid].findall("display-name")] if cid in channels else []
            labels.append(re.sub(r"\.[a-z]{2}\d?$", "", cid).replace(".", " "))
            for label in labels:
                by_name.setdefault(norm(label), cid)
        by_name.pop("", None)
        guides[code] = (channels, programmes, {i.lower(): i for i in programmes}, by_name)
    wanted = {v for v in overrides.values() if v}
    for code in EXTRA_GUIDES:
        name = f"epg_ripper_{code}.xml.gz"
        channels, programmes, _ = read_guide(fetch(name, EPG + name, args.local), cutoff, wanted)
        guides[code] = (channels, programmes, {}, {})

    used, report = {}, []
    for source, target in PLAYLISTS.items():
        local_name = source.replace("+", "%2B") + ".txt"
        lines = fetch(local_name, ARIA + source.replace("+", "%2B"), args.local).decode("utf-8").splitlines()
        header = "#EXTM3U"
        # Without a published guide, point at the two source guides directly.
        urls = f"{base}/guide.xml.gz" if base else ",".join(
            f"{EPG}epg_ripper_{c}.xml.gz" for c in COUNTRIES.values())
        header += f' url-tvg="{urls}" x-tvg-url="{urls}"'
        result, total, matched = [header], 0, 0
        for i, line in enumerate(lines):
            if not line.startswith("#EXTINF"):
                continue
            group = re.search(r'group-title="([^"]*)"', line)
            code = next((c for n, c in COUNTRIES.items() if group and group[1].startswith(n)), None)
            if i + 1 >= len(lines):
                continue
            if not code:
                if source in KEEP_ALL:
                    result += [line, lines[i + 1]]
                continue
            channels, programmes, by_id, by_name = guides[code]
            name = line.rsplit(",", 1)[1].strip()
            old = re.search(r'tvg-id="([^"]*)"', line)[1]
            key = f"{code}|{name}"
            if key in overrides:  # null means "no guide for this channel"
                cid, how = overrides[key], "override"
                found = next((g for g in guides if cid in guides[g][1]), None)
                if found:
                    code = found
                else:
                    cid = None
            elif old.lower() in by_id:
                cid, how = by_id[old.lower()], "id"
            else:
                cid, how = by_name.get(norm(name)), "name"
            total += 1
            if cid:
                matched += 1
                used[cid] = code
            new_id = cid or ("" if key in overrides else old)
            line = line.replace(f'tvg-id="{old}"', f'tvg-id="{new_id}"', 1)
            result += [line, lines[i + 1]]
            report.append(f"{source}\t{code}\t{how if cid else '-'}\t{name}\t{cid or ''}")
        if not total:
            sys.exit(f"{source} has no UK or US channels; keeping the previous build")
        (out / target).write_text("\n".join(result) + "\n", encoding="utf-8")
        print(f"{target}: {total} UK/US channels, {matched} with a guide")

    tv = ET.Element("tv")
    for cid, code in used.items():
        if cid in guides[code][0]:
            tv.append(guides[code][0][cid])
    for cid, code in used.items():
        tv.extend(guides[code][1][cid])
    (out / "guide.xml.gz").write_bytes(gzip.compress(ET.tostring(tv, encoding="utf-8", xml_declaration=True)))
    (out / "report.tsv").write_text("\n".join(report) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
