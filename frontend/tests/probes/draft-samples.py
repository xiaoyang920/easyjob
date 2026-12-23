"""Extract only current HTML drafts from a local article_revision dump for piping to the probe."""
import json
import re
import sys

drafts = []
with open(sys.argv[1], encoding='utf-8') as dump:
    for line in dump:
        if not line.startswith('INSERT INTO `article_revision` '):
            continue
        values = re.findall(r"'(?:\\.|''|[^'\\])*'|[^,()']+", line.split(" VALUES ", 1)[1].strip()[:-1])
        if len(values) % 20:
            raise ValueError("Expected the 20-column EasyJob November dump format")
        for i in range(0, len(values), 20):
            row = values[i:i+20]
            if (row[5], row[15], row[16]) != ('0','0','1'):
                continue
            payload = json.loads(re.sub(r"\\(.)", lambda m: {"n":"\n","r":"\r","t":"\t"}.get(m[1],m[1]), row[6][1:-1].replace("''","'")))
            if payload['contentType'] == 1:
                drafts.append(payload['content'])
if sys.stdout.isatty():
    raise SystemExit("Pipe to tiptap-history.mjs instead of displaying private drafts")
json.dump(drafts,sys.stdout)
