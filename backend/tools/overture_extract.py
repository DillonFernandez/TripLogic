"""Downloads only the Sri Lankan part of the Overture place data."""

import io
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests
import pyarrow.parquet as pq
import pyarrow.compute as pc
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

root=Path(sys.argv[1])
base='https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/'
prefix='release/2026-12-16.0/theme=places/type=place/'
class RangeFile(io.RawIOBase):
    # Prepares reading a remote file in parts and repeats failed requests.
    def __init__(self,key,size):
        self.url=base+key
        self.pos=0
        self.size=size
        self.client=requests.Session()
        self.client.mount('https://',HTTPAdapter(max_retries=Retry(total=4,backoff_factor=1,status_forcelist=[429,500,502,503,504])))
    # Returns the current position in the file.
    def tell(self):return self.pos
    # Moves to another position in the file.
    def seek(self,n,whence=0):
        self.pos=[0,self.pos,self.size][whence]+n
        return self.pos
    # Tells the Parquet reader that the file can be read.
    def readable(self):return True
    # Tells the Parquet reader that it can jump to other positions.
    def seekable(self):return True
    # Downloads only the requested bytes. An answer with the wrong size is refused, because it would
    # damage the data unnoticed.
    def read(self,n=-1):
        end=self.size if n<0 else min(self.pos+n,self.size)
        if self.pos>=end:return b''
        r=self.client.get(self.url,headers={'Range':f'bytes={self.pos}-{end-1}'},timeout=90)
        r.raise_for_status()
        if r.status_code!=206 or len(r.content)!=end-self.pos:raise IOError(r.headers.get('Content-Range'))
        self.pos=end
        return r.content

# Saves the Sri Lankan records of one file. The recorded bounds show which parts can be skipped
# without downloading them.
def extract(entry):
    key=entry.findtext('{*}Key')
    if not key.endswith('.parquet'):return
    assert key.startswith(prefix)
    src=RangeFile(key,int(entry.findtext('{*}Size')))
    p=pq.ParquetFile(src)
    if 'part-00000-' in key:print(p.schema_arrow.names,flush=True)
    groups=[]
    for i in range(p.num_row_groups):
        rg=p.metadata.row_group(i)
        cols={rg.column(j).path_in_schema:rg.column(j).statistics for j in range(rg.num_columns)}
        if cols['bbox.xmin'].min<=82.1 and cols['bbox.xmax'].max>=79.4 and cols['bbox.ymin'].min<=10 and cols['bbox.ymax'].max>=5.8:groups.append(i)
    print(key.split('/')[-1][:10],len(groups),flush=True)
    if not groups:return
    t=p.read_row_groups(groups,use_threads=False)
    x=pc.struct_field(t['bbox'],'xmin')
    y=pc.struct_field(t['bbox'],'ymin')
    t=t.filter(pc.and_(pc.and_(pc.greater_equal(x,79.4),pc.less_equal(x,82.1)),pc.and_(pc.greater_equal(y,5.8),pc.less_equal(y,10))))
    print('rows',len(t),flush=True)
    if len(t):pq.write_table(t,root/Path(key).name)
listing=ET.parse(root/'list.xml').getroot()
assert listing.findtext('{*}IsTruncated')=='false'
with ThreadPoolExecutor(max_workers=5) as pool:list(pool.map(extract,listing.findall('{*}Contents')))
