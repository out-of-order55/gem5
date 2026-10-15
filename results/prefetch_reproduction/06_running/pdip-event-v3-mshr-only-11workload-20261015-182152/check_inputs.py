from pathlib import Path
import hashlib
import json

root = Path(__file__).resolve().parent

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1048576), b''):
            h.update(chunk)
    return h.hexdigest()

for name, sha in json.loads((root / 'frozen.json').read_text()).items():
    assert digest(root / name) == sha, ('changed frozen file', name)
for row in json.loads((root / 'inputs/external-identity.json').read_text()):
    p = Path(row['path'])
    s = p.stat()
    assert [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] == row['identity'], p
    if 'sha256' in row:
        assert digest(p) == row['sha256'], p
assert json.loads((root / 'smoke-validation.json').read_text())['ready']
print('Frozen binary/config/runner/inputs and MSHR-only smoke gate passed')
