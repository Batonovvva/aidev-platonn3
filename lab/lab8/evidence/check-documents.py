import re
from pathlib import Path
text=Path('docs/tasks.md').read_text()
seen=[]
for line in text.splitlines():
    if not re.match(r'\| S\d+\.',line):
        continue
    cell=line.split('|')[2]
    for a,b in re.findall(r'FR-(\d{3})(?:[–-](?:FR-)?(\d{3}))?',cell):
        seen.extend(range(int(a),int(b or a)+1))
missing=set(range(1,70))-set(seen)
duplicates={n for n in seen if seen.count(n)>1}
print(f'Roadmap FR-001–069: owners={len(seen)}, missing={sorted(missing)}, duplicates={sorted(duplicates)}')
assert not missing and not duplicates and len(seen)==69
for name in ['docs/tasks.md','tasks/T-002.md','docs/testing.md','docs/architecture.md','docs/api.md','docs/data-model.md','AGENTS.md']:
    for target in re.findall(r'\]\(([^)]+)\)',Path(name).read_text()):
        if '://' not in target and not target.startswith('#'):
            assert (Path(name).parent/target.split('#')[0]).exists(), (name,target)
print('Local links: OK')
