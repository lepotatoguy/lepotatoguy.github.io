"""Build files/citation-map.html with CitationMap's own create_map, fed by OpenAlex.

Same approach as xixiaouab.github.io: instead of scraping Google Scholar (which
needs manual CAPTCHAs), collect citing-paper institutions from the OpenAlex API,
write them in CitationMap's CSV format, render with citation_map.create_map
(Natural Earth background, plain blue pins), then cluster the pins.

Setup:  pip install citation-map==6.7
Run:    python3 scripts/build_citation_map.py   (from the repo root)
Writes: files/citation-map.html, data/citation-info.csv
"""

import datetime as dt
import html
import json
import time
import urllib.parse
import urllib.request

import folium
from folium.plugins import MarkerCluster
from citation_map.citation_map import create_map, export_dict_to_csv

AUTHOR_IDS = ["A5077483589", "A5126841802"]  # OpenAlex IDs for Joyanta J. Mondal
NAME = "Joyanta J. Mondal"
API = "https://api.openalex.org"
OUT_HTML = "files/citation-map.html"
OUT_CSV = "data/citation-info.csv"
MAX_ZOOM = 18
CLUSTER_OPTIONS = {"showCoverageOnHover": False, "zoomToBoundsOnClick": True,
                   "spiderfyOnMaxZoom": True, "maxClusterRadius": 55}


def get(path: str, params: dict) -> dict:
    url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "citation-map-builder"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def paged(path: str, flt: str, select: str) -> list:
    cursor, out = "*", []
    while cursor:
        data = get(path, {"filter": flt, "select": select, "per-page": 200, "cursor": cursor})
        out.extend(data["results"])
        cursor = data["meta"].get("next_cursor")
    return out


def short(oa_id: str) -> str:
    return (oa_id or "").rsplit("/", 1)[-1]


def safe(text: str) -> str:
    """HTML-escape, and neutralise characters that break Folium's JS template literals."""
    return html.escape(text or "").replace("\\", "&#92;").replace("`", "&#96;").replace("$", "&#36;")


def collect_rows() -> list:
    mine = {short(w["id"]): w["title"] for w in
            paged("works", "author.id:" + "|".join(AUTHOR_IDS), "id,title,cited_by_count")
            if w.get("cited_by_count")}
    ids = sorted(mine)
    citing = {}
    for i in range(0, len(ids), 50):
        for w in paged("works", "cites:" + "|".join(ids[i:i + 50]), "id,title,authorships,referenced_works"):
            citing[short(w["id"])] = w

    inst_ids = sorted({short(inst["id"]) for w in citing.values() for a in w.get("authorships") or []
                       for inst in a.get("institutions") or [] if inst.get("id")})
    geo = {}
    for i in range(0, len(inst_ids), 50):
        data = get("institutions", {"filter": "openalex_id:" + "|".join(inst_ids[i:i + 50]),
                                    "select": "id,display_name,geo", "per-page": 50})
        for r in data["results"]:
            if (r.get("geo") or {}).get("latitude") is not None:
                geo[short(r["id"])] = (r["display_name"], r["geo"])

    # Same institution name at different coordinates: add "— city, country".
    coords_by_name = {}
    for name, g in geo.values():
        coords_by_name.setdefault(name, set()).add((g["latitude"], g["longitude"]))

    rows = []
    for w in citing.values():
        cited = [mine[short(r)] for r in w.get("referenced_works") or [] if short(r) in mine]
        for cited_title in cited:
            for a in w.get("authorships") or []:
                author = (a.get("author") or {}).get("display_name") or ""
                for inst in a.get("institutions") or []:
                    if short(inst.get("id")) not in geo:
                        continue
                    name, g = geo[short(inst["id"])]
                    label = name
                    if len(coords_by_name[name]) > 1:
                        label = f"{name} — {g.get('city') or ''}, {g.get('country') or ''}"
                    rows.append((safe(author), safe(w.get("title")), safe(cited_title), safe(label),
                                 g["latitude"], g["longitude"], "", g.get("city") or "",
                                 g.get("region") or "", g.get("country") or ""))
    return sorted(rows)  # stable order, so the CSV only changes when the data does


def cluster_markers(fmap: folium.Map) -> None:
    """Move create_map's markers into a MarkerCluster, keeping every pin and popup."""
    cluster = MarkerCluster(options=CLUSTER_OPTIONS)
    for key, child in list(fmap._children.items()):
        if isinstance(child, folium.Marker):
            del fmap._children[key]
            child._parent = None
            cluster.add_child(child)
    cluster.add_to(fmap)


def main() -> None:
    rows = collect_rows()
    export_dict_to_csv(rows, OUT_CSV)
    fmap = create_map(rows, pin_colorful=False)
    fmap.options["maxZoom"] = MAX_ZOOM  # MarkerCluster requires it; create_map uses no tiles
    cluster_markers(fmap)
    today = dt.date.today().isoformat()
    fmap.get_root().header.add_child(folium.Element(
        f"<title>{NAME} | Citation Map</title>"
        "<style>.citationmap-credit{position:fixed;left:8px;bottom:22px;z-index:1000;"
        "max-width:calc(100vw - 24px);padding:5px 7px;border-radius:3px;background:rgba(255,255,255,.94);"
        "color:#44505c;font:10px/1.5 Arial,sans-serif}.citationmap-credit a{color:#2463b4}"
        ".citationmap-credit strong{font-size:11px;color:#243b53}</style>"))
    fmap.get_root().html.add_child(folium.Element(
        f'<div class="citationmap-credit"><strong>{NAME} · Citation Map</strong> · {today}<br>'
        '<a href="https://github.com/ChenLiu-1996/CitationMap" target="_blank">CitationMap</a> by Chen Liu · '
        '<a href="https://creativecommons.org/licenses/by-nc-sa/4.0/" target="_blank">CC BY-NC-SA 4.0</a><br>'
        'Citation and institution data: <a href="https://openalex.org/" target="_blank">OpenAlex</a> · CC0</div>'))
    fmap.save(OUT_HTML)
    print(json.dumps({"rows": len(rows), "institutions": len({r[3] for r in rows}),
                      "countries": len({r[9] for r in rows}), "updated": today}))


if __name__ == "__main__":
    main()
