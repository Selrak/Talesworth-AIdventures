import re, sys
src = open(sys.argv[1], encoding='utf-8').read()
lv = re.findall(r'this\.maps\.push\("((?:[^"\\]|\\.)*)"\);', src)
out = []
for s in lv:
    assert set(re.findall(r'\\(.)', s)) <= {"'"}, re.findall(r'\\(.)', s)
    s = s.replace("\\'", "'")
    assert (len(s) - 44) % 18 == 0, (s[:40], len(s))
    out.append(s)
with open(sys.argv[2], 'w', encoding='utf-8') as f:
    f.write('"""Original Talesworth Adventure Ep.1 levels (Armor Games build, talesworth-adventure-5760.swf).\n\n'
            'Extracted from flash_decompress/export/scripts/customClasses/UI/GameContainer.as (LoadMapData)\n'
            'by flash_decompress/extract_levels.py. Format: 40-char name (` = space, ~ = padding), 2 hex loot,\n'
            '2 hex one-way gates, then 18-char hex chunks per tile. Parsed by level.load_as3_level().\n"""\n\n')
    f.write('ORIGINAL_LEVELS = [\n')
    for s in out: f.write(f'    {s!r},\n')
    f.write(']\n')
print(len(out), 'levels')
