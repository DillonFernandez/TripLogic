"""Counts indexed places in each district and province."""

import sys
import sqlite3
from pathlib import Path
import osmium
import shapely as geo

class Districts(osmium.SimpleHandler):
    # Prepares the list of districts and provinces.
    def __init__(self):
        super().__init__()
        self.factory=osmium.geom.WKBFactory()
        self.areas={}
    # Keeps the shape of a district or province and leaves out very small areas.
    def area(self, area):
        if area.tags.get("boundary")!="administrative" or area.tags.get("admin_level") not in ("4","5","6"):
            return
        key=area.tags.get("name:en") or area.tags.get("name")
        if not key:
            return
        shape=geo.from_wkb(self.factory.create_multipolygon(area))
        if not shape.is_valid:
            shape=geo.make_valid(shape)
        if shape.area>.015:
            self.areas[(area.tags["admin_level"],key)]=shape

root=Path(sys.argv[1])
districts=Districts()
districts.apply_file(str(root/"lk.pbf"),locations=True,idx="flex_mem")
print("Boundaries",len(districts.areas))
for file in sorted(Path(sys.argv[2]).glob("*.sqlite")):
    db=sqlite3.connect(file.resolve().as_uri()+"?mode=ro",uri=True)
    print(file.name)
    for (level,name),shape in sorted(districts.areas.items()):
        if level not in ("4","5","6") or not name.endswith((" District"," Province")):
            continue
        x,y,a,b=shape.bounds
        rows=db.execute("SELECT lon, lat, kind FROM spatial s JOIN places p ON s.id=p.rowid WHERE minx<=? AND maxx>=? AND miny<=? AND maxy>=?",(a,x,b,y)).fetchall()
        geo.prepare(shape)
        hits=[k for lon,lat,k in rows if geo.contains_xy(shape,lon,lat)]
        print(level,name,len(hits),*[hits.count(k) for k in ("attraction","restaurant","hotel")])
    db.close()
