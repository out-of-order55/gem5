from pathlib import Path
import json, hashlib
root=Path(__file__).resolve().parent.parent
for row in json.loads((root/'inputs/external-identity.json').read_text()):
 p=Path(row['path']); s=p.stat()
 assert str(p.resolve())==row['resolved'] and s.st_size==row['size'] and s.st_mtime_ns==row['mtime_ns'], row['path']
 if 'sha256' in row:
  assert hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'], row['path']
print('External input identity verified')
