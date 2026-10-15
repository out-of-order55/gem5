from pathlib import Path
import hashlib,json
root=Path(__file__).resolve().parent
def digest(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
 return h.hexdigest()
for row in json.loads((root/'inputs/external-identity.json').read_text()):
 p=Path(row['path']); s=p.stat()
 if str(p.resolve())!=row['resolved'] or s.st_size!=row['size'] or s.st_mtime_ns!=row['mtime_ns']:
  raise ValueError('External input changed: '+str(p))
 if 'sha256' in row and digest(p)!=row['sha256']:
  raise ValueError('External checksum changed: '+str(p))
for name,sha in json.loads((root/'frozen-sha256.json').read_text()).items():
 if digest(root/name)!=sha: raise ValueError('Frozen file changed: '+name)
print('Frozen binary/config/runner/analyzer and external input identities verified')
