"""Builds the offline place indexes for Sri Lanka."""

import collections
import json
import hashlib
import sqlite3
import sys
import unicodedata
from pathlib import Path

import osmium
import pyarrow.parquet as pq
import shapely as geo

ROOT = Path(sys.argv[1])
OUTPUT = Path(sys.argv[2])
OUTPUT.mkdir(exist_ok=True, parents=True)
features = json.loads((Path(__file__).resolve().parents[1]/'app/data/sri_lanka.geojson').read_text())['features']
country = geo.union_all([geo.from_geojson(json.dumps(f['geometry'])) for f in features])
geo.prepare(country)
categories = {
    'viewpoint':'Scenic Lookout','historic_site':'Historic and Protected Site',
    'archaeological_site':'Historic and Protected Site','ruins':'Historic and Protected Site',
    'castle':'Castle','fort':'Fort','memorial':'Monument','monument':'Monument',
    'museum':'Museum','gallery':'Art Gallery','art_gallery':'Art Gallery',
    'buddhist_place_of_worship':'Buddhist Temple','hindu_place_of_worship':'Hindu Temple',
    'place_of_worship':'Spiritual Center','church':'Church','mosque':'Mosque',
    'monastery':'Monastery','temple':'Temple','shrine':'Shrine',
    'zoo':'Zoo','aquarium':'Aquarium','botanical_garden':'Botanical Garden',
    'nature_reserve':'Nature Preserve','national_park':'National Park','park':'Park',
    'waterfall':'Waterfall','beach':'Beach','peak':'Mountain','cave_entrance':'Cave',
    'garden':'Garden','theme_park':'Amusement Park','amusement_park':'Amusement Park',
    'water_park':'Water Park','attraction':'Tourist Attraction','artwork':'Public Art',
    'tourist_attraction':'Tourist Attraction','observatory':'Observatory','lighthouse':'Lighthouse',
    'waterfront':'Waterfront','palace':'Palace','hiking_trail':'Hiking Trail',
    'planetarium':'Planetarium','cultural_center':'Cultural Center','lake':'Lake',
}
lodging = {'hotel','hostel','resort','guest_house','guesthouse','beach_resort','motel',
           'bed_and_breakfast','chalet','lodging','apartment_hotel','homestay'}
food = {'restaurant','cafe','fast_food','food_court','coffee_shop','casual_eatery','pizzeria'}
# Turns a source tag into the kind and label used by the app.
def classify(tag):
    if tag in lodging:
        return 'hotel', tag.replace('_',' ').title().replace('Guest House','Guesthouse')
    if tag in food or tag.endswith('_restaurant'):
        return 'restaurant',tag.replace('_',' ').title().replace('Cafe','Café')
    if tag.endswith('_museum'):
        return 'attraction',tag.replace('_',' ').title()
    if tag in categories:
        return 'attraction',categories[tag]
    return 'other',tag.replace('_',' ').title()

# Cleans a text and limits its length.
def text(value):
    return ' '.join(unicodedata.normalize('NFC',value or '').split())[:250]

# Saves a place, unless it is incomplete, outside Sri Lanka or already there.
def record(uid, name, tag, x, y, locality='', address='', hours='', cuisine='', access='', sources=''):
    kind, label = classify(tag)
    if not name or not text(name) or not tag:
        counts['incomplete'] += 1
        return
    if not geo.contains_xy(country,x,y):
        counts['outside'] += 1
        return
    clean=text(name)
    fingerprint=(clean.casefold(),kind,round(x,5),round(y,5))
    if fingerprint in seen:
        counts['duplicate'] += 1
        return
    seen.add(fingerprint)
    row=db.execute('INSERT INTO places VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                   (uid,clean,kind,label,x,y,text(locality),text(address),text(hours),text(cuisine),text(access),sources))
    db.execute('INSERT INTO spatial VALUES(?,?,?,?,?)',(row.lastrowid,x,x,y,y))
    counts[kind]+=1

class OSM(osmium.SimpleHandler):
    # Prepares the conversion of map shapes.
    def __init__(self):
        super().__init__()
        self.factory=osmium.geom.WKBFactory()
    # Adds a place that is mapped as a point.
    def node(self,obj):
        if obj.location.valid():
            self.add(obj,'node',obj.location.lon,obj.location.lat)
    # Adds a place that is mapped as an area, using a point that surely lies inside it.
    def area(self,obj):
        if not obj.tags.get('name') and not obj.tags.get('name:en'):
            return
        try:
            point=geo.from_wkb(self.factory.create_multipolygon(obj)).representative_point()
            if point.is_empty:
                return
        except (RuntimeError,geo.errors.GEOSException,ValueError):
            counts['geometry_error']+=1
            return
        self.add(obj,'way' if obj.from_way() else 'relation',point.x,point.y)
    # Reads the name and type from the map tags. Places that are closed or private are left out.
    def add(self,obj,kind,x,y):
        t=obj.tags
        name=t.get('name:en') or t.get('name')
        if not name or any(t.get(k) in ('yes','private','no') for k in ('disused','abandoned','demolished') if t.get(k)!='no'):
            return
        tag=next((t.get(k) for k in ('tourism','amenity','historic','leisure','natural','waterway','man_made','shop') if t.get(k)),None)
        if not tag or tag=='yes' or t.get('access') in ('no','private'):
            return
        if tag=='place_of_worship':
            tag={'buddhist':'buddhist_place_of_worship','hindu':'hindu_place_of_worship'}.get(t.get('religion'),tag)
        if tag=='garden' and t.get('garden:type')=='botanical':tag='botanical_garden'
        oid=obj.id if kind=='node' else obj.orig_id()
        record(f'osm:{kind}:{oid}',name,tag,x,y,t.get('addr:city'),t.get('addr:street'),t.get('opening_hours'),
               t.get('cuisine'),t.get('wheelchair'),'OpenStreetMap')

# Adds the open Sri Lankan places from Overture. Records with any other licence are left out.
def overture():
    for path in sorted(ROOT.glob('part-*.parquet')):
        for batch in pq.ParquetFile(path).iter_batches(batch_size=4096):
            for p in batch.to_pylist():
                sources=p['sources'] or []
                if not sources or any(s['license'] not in ('CDLA-Permissive-2.0','CC0-1.0') for s in sources):
                    counts['excluded_license']+=1
                    continue
                a=(p['addresses'] or [{}])[0]
                if a.get('country')!='LK' or p['operating_status'] not in ('open',None):
                    counts['country_or_status']+=1
                    continue
                loc=geo.from_wkb(p['geometry'])
                tag=(p['taxonomy'] or {}).get('primary') or p['basic_category'] or ''
                if classify(tag)[0]=='other' and classify(p['basic_category'] or '')[0]!='other':
                    tag=p['basic_category']
                record('ov:'+p['id'],(p['names'] or {}).get('primary'),tag,loc.x,loc.y,a.get('locality'),
                       a.get('freeform'),sources=','.join(sorted({s['dataset'] for s in sources})))

if not list(ROOT.glob('part-*.parquet')):raise ValueError('No Overture input')
with (ROOT/'lk.pbf').open('rb') as f:
    if hashlib.file_digest(f,'md5').hexdigest()!='214b7e119b06bf2e869108dfc9e74546': raise ValueError('Wrong OSM extract')
for source in ('osm','overture'):
    path=OUTPUT/(source+'.sqlite')
    if path.exists():raise FileExistsError(path)
    counts=collections.Counter()
    seen=set()
    db=sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE places(uid TEXT UNIQUE NOT NULL,name TEXT,kind TEXT,label TEXT,lon REAL,lat REAL,
                            locality TEXT,address TEXT,hours TEXT,cuisine TEXT,access TEXT,sources TEXT);
        CREATE VIRTUAL TABLE spatial USING rtree(id,minx,maxx,miny,maxy);
        PRAGMA user_version=1;
    """)
    with db:
        if source=='osm':OSM().apply_file(str(ROOT/'lk.pbf'),locations=True,idx='flex_mem')
        else:overture()
    assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
    assert db.execute("SELECT rtreecheck('spatial')").fetchone()==('ok',)
    assert db.execute('SELECT COUNT(*) FROM places').fetchone()==db.execute('SELECT COUNT(*) FROM spatial').fetchone()
    db.close()
    print(source,dict(counts),hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)
