"""Optional reference photo cache; run on an Internet-connected computer."""
import json, urllib.request, concurrent.futures
from pathlib import Path
root=Path(__file__).resolve().parent
dest=root/'data'/'reference_photos'; dest.mkdir(parents=True,exist_ok=True)
refs=json.loads((root/'PHOTO_SOURCES.json').read_text(encoding='utf-8'))
def fetch(ref):
    target=dest/(ref['key']+'.jpg')
    if target.is_file(): return ref['key']+' : cached'
    try:
        req=urllib.request.Request(ref['url'],headers={'User-Agent':'GaeSangChanSong-LocalDemo/1.4 (optional Wikimedia image cache)'})
        with urllib.request.urlopen(req,timeout=12) as response: raw=response.read(20*1024*1024+1)
        if not raw.startswith(b'\xff\xd8\xff') or len(raw)>20*1024*1024: raise ValueError('not a valid size JPEG')
        target.write_bytes(raw); return ref['key']+' : OK'
    except Exception as e: return ref['key']+' : FAILED - '+str(e)
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    for result in pool.map(fetch,refs.values()): print(result)
print('Refresh browser after downloading. Photo credits: PHOTO_SOURCES.json')
