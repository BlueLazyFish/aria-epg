#!/usr/bin/env python3
"""Build one UK + US playlist from iptv-org, with guide IDs filled in.

Output goes to ./site. Set PAGES_URL to the address the files are served from.
--local DIR reads already-downloaded source files instead of fetching them.
"""
import argparse, datetime, gzip, io, json, os, re, sys, unicodedata, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

IPTV = "https://iptv-org.github.io/iptv/countries/{}.m3u"
EPG = "https://epgshare01.online/epgshare01/"
MJH = "https://i.mjh.nz/"
GUIDES = {
    "UK1": EPG + "epg_ripper_UK1.xml.gz",
    "US2": EPG + "epg_ripper_US2.xml.gz",
    "US_LOCALS1": EPG + "epg_ripper_US_LOCALS1.xml.gz",
    **{f"{s}_{c}": f"{MJH}{s}/{c}.xml.gz"
       for s in ("PlutoTV", "SamsungTVPlus") for c in ("gb", "us")},
    "Plex_us": MJH + "Plex/us.xml.gz",
}
# Guides searched by name, best first. US_LOCALS1 is only used through overrides.
COUNTRIES = {
    "uk": ("UK", "gb", ["UK1", "PlutoTV_gb", "SamsungTVPlus_gb"]),
    "us": ("US", "us", ["US2", "PlutoTV_us", "SamsungTVPlus_us", "Plex_us"]),
}
# Stream links that carry the service's own channel ID.
URL_IDS = {"plu": "PlutoTV", "stvp": "SamsungTVPlus"}
OVERRIDE_ONLY = ["US_LOCALS1"]
# Names like "Fox WNYW" or "CBS KIRO-TV": a network followed by a station's call letters.
STATION_NAME = re.compile(r"^(ABC|CBS|NBC|Fox|FOX|MNT|The CW|CW|Univision|Telemundo|Roar|PBS) "
                          r"([KW][A-Z]{2,3})(?:-(TV|DT|LD|CD|D)\d*)?$")
OUTPUTS = ["uk-us.m3u", "aria-plus.m3u"]  # same file; the second keeps old links working


def fetch(name, url, local):
    if local:
        return (Path(local) / name).read_bytes()
    request = urllib.request.Request(url, headers={"User-Agent": "aria-epg-build"})
    with urllib.request.urlopen(request, timeout=180) as response:
        return response.read()


def local_name(code):
    return f"mjh_{code}.xml.gz" if code.split("_")[0] in ("PlutoTV", "SamsungTVPlus", "Plex") else f"epg_ripper_{code}.xml.gz"


def clean(name):
    """Channel name without '(720p)', '[Geo-blocked]' and similar notes."""
    return re.sub(r"\s*[(\[][^)\]]*[)\]]", "", name).strip()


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


def name_index(channels, programmes, described):
    share = {i: described.get(i, 0) / len(p) for i, p in programmes.items()}
    index = {}
    # Best-described entries first, so they win when two share a name.
    for cid in sorted(programmes, key=lambda i: (-share[i], i)):
        labels = [d.text or "" for d in channels[cid].findall("display-name")] if cid in channels else []
        if re.search(r"\.[a-z]{2}\d?$", cid):
            labels.append(re.sub(r"\.[a-z]{2}\d?$", "", cid).replace(".", " "))
        for label in labels:
            index.setdefault(norm(label), cid)
    index.pop("", None)
    return index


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

    playlists = {c: fetch(f"iptv-{c}.m3u", IPTV.format(c), args.local).decode("utf-8")
                 for c in COUNTRIES}
    # US local stations: iptv-org IDs like "KNXVTV611.us" -> guide IDs like "KNXV-DT".
    wanted = {v for v in overrides.values() if v}
    for call, sub in re.findall(r'tvg-id="([KW][A-Z]{3})(TV|DT|LD|LP|CD|CA)?\d*\.us[@"]', playlists["us"]):
        wanted |= {f"{call}-{s}.us_locals1" for s in ("DT", "LD", "CD", "TV", "D", sub) if s}
    for line in playlists["us"].splitlines():
        if line.startswith("#EXTINF") and (m := STATION_NAME.match(clean(line.rsplit(",", 1)[1]))):
            wanted |= {f"{m[2]}-{s}.us_locals1" for s in ("DT", "LD", "CD", "TV", "D", m[3]) if s}
    guides = {}
    for code, url in GUIDES.items():
        try:
            data = fetch(local_name(code), url, args.local)
        except Exception as error:  # one missing guide shouldn't stop the build
            print(f"skipping guide {code}: {error}")
            continue
        keep = wanted if code in OVERRIDE_ONLY else None
        channels, programmes, described = read_guide(data, cutoff, keep)
        index = {} if keep is not None else name_index(channels, programmes, described)
        guides[code] = (channels, programmes, index)
        print(f"guide {code}: {len(programmes)} channels")
    if not any(c in guides for c in ("UK1", "US2")):
        sys.exit("main guides unavailable; keeping the previous build")

    def owner(cid):
        return next((g for g in guides if cid in guides[g][1]), None)

    header = "#EXTM3U"
    if base:
        header += f' url-tvg="{base}/guide.xml.gz" x-tvg-url="{base}/guide.xml.gz"'
    result, used, report, total, matched = [header], {}, [], 0, 0
    for country, (label, svc_country, search) in COUNTRIES.items():
        lines = playlists[country].replace("\r", "").splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            i += 1
            if not line.startswith("#EXTINF"):
                continue
            block = []  # #EXTVLCOPT lines (user agent, referrer) some streams need
            while i < len(lines) and lines[i].startswith("#") and not lines[i].startswith("#EXTINF"):
                block.append(lines[i])
                i += 1
            if i >= len(lines) or not lines[i].strip():
                continue
            url = lines[i].strip()
            i += 1
            name = line.rsplit(",", 1)[1].strip()
            key = f"{label}|{clean(name)}"
            old = re.search(r'tvg-id="([^"]*)"', line)
            old = old[1] if old else ""
            cid, how = None, "-"
            if key in overrides:  # null means "no guide for this channel"
                cid, how = overrides[key], "override"
            else:
                m = re.search(r"jmp2\.uk/([a-z]+)-([^./?]+)", url)
                svc = URL_IDS.get(m[1]) if m else None
                if svc and m[2] in guides.get(f"{svc}_{svc_country}", ({}, {}, {}))[1]:
                    cid, how = m[2], "stream link"
                elif old and owner(old):
                    cid, how = old, "id"
                elif label == "US" and (m := STATION_NAME.match(clean(name))) and any(
                        owner(f"{m[2]}-{s}.us_locals1") for s in (m[3], "DT", "LD", "CD", "TV", "D") if s):
                    cid = next(f"{m[2]}-{s}.us_locals1" for s in (m[3], "DT", "LD", "CD", "TV", "D")
                               if s and owner(f"{m[2]}-{s}.us_locals1"))
                    how = "local station"
                elif (call := re.match(r"([KW][A-Z]{3})(TV|DT|LD|LP|CD|CA)?\d*\.us(@|$)", old)) and label == "US":
                    for s in (call[2], "DT", "LD", "CD", "TV", "D"):
                        if s and owner(f"{call[1]}-{s}.us_locals1"):
                            cid, how = f"{call[1]}-{s}.us_locals1", "local station"
                            break
                else:
                    for code in search:
                        if code in guides and norm(name) in guides[code][2]:
                            cid, how = guides[code][2][norm(name)], f"name {code}"
                            break
            src = owner(cid) if cid else None
            if not src:
                cid = None
            total += 1
            if cid:
                matched += 1
                used[cid] = src
            if 'tvg-id="' in line:
                line = re.sub(r'tvg-id="[^"]*"', f'tvg-id="{cid or ""}"', line, count=1)
            else:
                line = line.replace("#EXTINF:-1", f'#EXTINF:-1 tvg-id="{cid or ""}"', 1)
            if "group-title=" in line:
                line = re.sub(r'group-title="([^"]*)"', lambda g: f'group-title="{label} | {g[1]}"', line, count=1)
            else:
                line = line.replace("#EXTINF:-1", f'#EXTINF:-1 group-title="{label}"', 1)
            result += [line, *block, url]
            report.append(f"{label}\t{how if cid else '-'}\t{clean(name)}\t{cid or ''}")
    if total < 100:
        sys.exit(f"only {total} channels found; keeping the previous build")
    for target in OUTPUTS:
        (out / target).write_text("\n".join(result) + "\n", encoding="utf-8")
    print(f"{total} channels, {matched} with a guide")

    tv = ET.Element("tv")
    for cid, src in used.items():
        if cid in guides[src][0]:
            tv.append(guides[src][0][cid])
    for cid, src in used.items():
        tv.extend(guides[src][1][cid])
    (out / "guide.xml.gz").write_bytes(gzip.compress(ET.tostring(tv, encoding="utf-8", xml_declaration=True)))
    (out / "report.tsv").write_text("\n".join(report) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
