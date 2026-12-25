"""Turns the raw Overpass answers into the clean GeoJSON files of the demonstration city. Names of mappers and contacts are left out."""
import gzip,json,sys
from pathlib import Path
import shapely
from shapely.geometry import Polygon,LineString,Point,MultiPolygon,mapping
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))
from atlas.geo.importer import classify
L = ROOT / '.local'; OUT = ROOT / 'backend/atlas/demo/data'; OUT.mkdir(parents=True,exist_ok=True)
KEEP={'name','name:en','name:ru','building','building:levels','height','amenity','leisure','landuse','natural','highway','foot','access','surface','lit','bridge','tunnel','layer','oneway','waterway','water','place','admin_level','boundary','tourism','operator:type','start_date','wheelchair','sport','healthcare','isced:level','footway','sidewalk'}
def geom(e):
    t=e['type']
    if t=='node': return Point(e['lon'],e['lat'])
    if t=='way':
        c=[(p['lon'],p['lat']) for p in e.get('geometry',[]) if p]
        if len(c)<2: return None
        area=c[0]==c[-1] and len(c)>=4 and 'highway' not in e['tags'] and 'waterway' not in e['tags']
        return Polygon(c) if area else LineString(c)
    parts={'outer':[],'inner':[]}
    for m in e.get('members',[]):
        if m['type']=='way' and m.get('geometry') and m.get('role') in ('outer','inner',''):
            parts['inner' if m['role']=='inner' else 'outer'].append(LineString([(p['lon'],p['lat']) for p in m['geometry'] if p]))
    if not parts['outer']: return None
    outer=shapely.union_all(list(shapely.get_parts(shapely.polygonize(parts['outer']))))
    inner=shapely.union_all(list(shapely.get_parts(shapely.polygonize(parts['inner'])))) if parts['inner'] else None
    g=outer.difference(inner) if inner is not None else outer
    return None if g.is_empty else g
def load(*names):
    d={}
    for n in names:
        for e in json.load(gzip.open(L/f'raw_{n}.json.gz'))['elements']: d[(e['type'],e['id'])]=e
    return list(d.values())
def write(name,els,ok,only=None):
    out=[]; lost=0
    for e in els:
        tags={k:v for k,v in e.get('tags',{}).items() if k in KEEP}
        if not ok(e.get('tags',{}),e): continue
        g=geom(e)
        if g is None: lost+=1; continue
        if only and g.geom_type not in only: lost+=1; continue
        out.append({'type':'Feature','id':f"{e['type']}/{e['id']}",'geometry':mapping(g),'properties':tags})
    out.sort(key=lambda f:f['id'])
    p=OUT/f'{name}.geojson.gz'
    with gzip.GzipFile(p,'wb',mtime=0) as z: z.write(json.dumps({'type':'FeatureCollection','features':out},ensure_ascii=False,separators=(',',':')).encode())
    print(name,len(out),'lost',lost,p.stat().st_size//1024,'KB')
AREA=('Polygon','MultiPolygon')
for y,base,poi in (('2026','now_base','now_poi'),('2020','y2020_base','y2020_poi')):
    b=load(base)
    write(f'buildings-{y}',b,lambda t,e:t.get('building','no')!='no',AREA)
    write(f'green-{y}',b,lambda t,e:'building' not in t and classify(t)[0] in('park','green'),AREA)
    write(f'services-{y}',load(poi),lambda t,e:classify(t)[0] in('school','healthcare','public_facility'))
b=load('now_base'); n=load('now_net')
write('landuse',b,lambda t,e:'building' not in t and classify(t)[0]=='landuse',AREA)
write('water',b+n,lambda t,e:'building' not in t and classify(t)[0]=='water')
write('public-spaces',b+n,lambda t,e:'building' not in t and 'highway' not in t and classify(t)[0]=='public_space')
write('streets',n,lambda t,e:'highway' in t and t.get('area')!='yes',('LineString',))
write('transit',load('now_poi'),lambda t,e:e['type']=='node' and t.get('highway')=='bus_stop')
write('districts',load('now_adm'),lambda t,e:True,AREA)
