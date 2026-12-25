"""python fetch.py <now|y2020> <date like 2020-12-25T00:00:00Z or -> <base|net|poi|adm>

Reads one part of the demonstration area from the Overpass API into .local/raw_<name>_<part>.json.gz.
"""
import gzip, sys, time
from pathlib import Path

import httpx

LOCAL = Path(__file__).resolve().parents[2] / '.local'
name,date=sys.argv[1:3]; bbox="42.850,74.570,42.890,74.630"
d=f'[date:"{date}"]' if date!='-' else ''
part=sys.argv[3]
Q={
'base':f'[out:json][timeout:170]{d};(way["building"]({bbox});relation["building"]({bbox});nwr["leisure"~"^(park|garden|playground|pitch|common)$"]({bbox});nwr["landuse"]({bbox});nwr["natural"~"^(water|wood|scrub|grassland)$"]({bbox}););out geom meta;',
'net':f'[out:json][timeout:170]{d};(way["highway"]({bbox});way["waterway"]({bbox});nwr["place"="square"]({bbox}););out geom meta;',
'poi':f'[out:json][timeout:170]{d};(nwr["amenity"~"^(school|kindergarten|university|college|hospital|clinic|doctors|pharmacy|library|police|fire_station|post_office|townhall|community_centre|theatre|arts_centre|courthouse|social_facility|public_building)$"]({bbox});nwr["tourism"="museum"]({bbox});node["highway"="bus_stop"]({bbox});node["public_transport"="platform"]({bbox}););out geom meta;',
'adm':f'[out:json][timeout:170]{d};relation["boundary"="administrative"]["admin_level"="6"]({bbox});out geom meta;'}[part]
for host in ("https://overpass-api.de/api/interpreter","https://overpass-api.de/api/interpreter","https://overpass.kumi.systems/api/interpreter"):
    try:
        r=httpx.post(host,data={"data":Q},headers={"User-Agent":"atlas-demo-extract/0.1"},timeout=180)
        if r.status_code==200:
            j = r.json(); gzip.open(f"{LOCAL}/raw_{name}_{part}.json.gz","wb").write(r.content); print(name,part,j["osm3s"],len(j["elements"]),len(r.content)); break
        print(name,part,r.status_code,r.text[:200])
    except Exception as e: print(name,part,repr(e)[:200])
    time.sleep(20)
