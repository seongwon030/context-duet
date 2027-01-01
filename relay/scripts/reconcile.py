"""Conflict regions and conservative, reversible publication groups."""
from pathlib import Path
import re
import subprocess
import tempfile

import backups
import portable_fs
import relay


_NAMED_NUMBER = re.compile(
    rb'(\s*export\s+const\s+)([a-zA-Z_$][\w$]*?(Cents|Dollars|Seconds|Ms))'
    rb'(\s*=\s*)([0-9]{1,15})(\s*(?:;\s*)?)')


def moves(rows):
    """Recognize one unambiguous exact move opposite a modification."""
    result = dict(rows)
    for source, row in rows.items():
        original, a, b, mode = row
        if not original or (a is None) == (b is None):
            continue
        edit = b if a is None else a
        if edit == original or backups.asset(source):
            continue
        if sum(r[0] == original and r[1:3].count(None) for r in rows.values()) != 1:
            continue
        new = [name for name, r in rows.items()
               if r[:3] == ((None, original, None) if a is None else (None, None, original))
               and r[3] == mode and Path(name).suffix == Path(source).suffix]
        if len(new) == 1:
            result[source] = (original, None, None, mode)
            result[new[0]] = (None, edit, edit, mode)
    return result


def move_key(name, data):
    # Restrict identifier moves to a single numeric export matching the file
    # stem. Both statements must have identical punctuation, unit and value.
    if Path(name).suffix in ('.ts', '.js', '.mjs', '.mts'):
        match = _NAMED_NUMBER.fullmatch(data)
        if match and match[2].decode() == Path(name).stem:
            return match[1], match[3], match[4], match[5], match[6]
    return data


def project_moves(rows):
    """Preserve exact moves, then consider one-to-one numeric export renames."""
    result = moves(rows)
    removed, added = {}, {}
    for name, (old, a, b, _) in rows.items():
        if old and None in (a,b):
            removed.setdefault(move_key(name, old), []).append(name)
        elif old is None and (a is None) != (b is None):
            added.setdefault(move_key(name, a or b or b''), []).append(name)
    for key, sources in removed.items():
        destinations = added.get(key,[])
        if not isinstance(key, tuple) or len(sources) != 1 or len(destinations) != 1:
            continue
        source, target = sources[0], destinations[0]
        if result[source] != rows[source] or result[target] != rows[target]:
            continue
        original, a, b, mode = rows[source]
        _, first, _, access = rows[target]
        if ((a is None) == (b is None) or (a is None) != (first is not None)
                or mode != access or Path(source).suffix != Path(target).suffix or backups.asset(source)):
            continue
        edit = b if a is None else a
        if edit == original:
            continue
        # Only the digits may change on the non-moving side.
        change = _NAMED_NUMBER.fullmatch(edit)
        prior = _NAMED_NUMBER.fullmatch(original)
        if not change or any(change[i] != prior[i] for i in (1,2,4,6)):
            continue
        edit = change[1] + Path(target).stem.encode() + change[4] + change[5] + change[6]
        result[source] = (original, None, None, mode)
        result[target] = (None, edit, edit, mode)
    return result


def regions(old, a, b):
    """Keep Git's non-conflicting fragments verbatim, expose only divergent regions."""
    if a is None or b is None:
        return []
    fallback = [dict(codex=a.decode(), claude=b.decode(), base=(old or b'').decode())]
    if not old or any(re.search(rb'(?m)^[<=>|]{24}', data) for data in (old,a,b)):
        return fallback
    with tempfile.TemporaryDirectory(prefix='duet-review-') as d:
        for key, data in zip(('left','old','right'), (a, old, b)):
            (Path(d)/key).write_bytes(data)
        proc = subprocess.run([portable_fs.executable('git'),'merge-file','-p','--diff3','--marker-size=24',
                               'left','old','right'],cwd=d,capture_output=True,timeout=10)
    if not 0 < proc.returncode <= 127:
        return fallback
    pattern = re.compile(rb'(?ms)^<{24} left\r?\n(.*?)^\|{24} old\r?\n(.*?)^={24}\r?\n(.*?)^>{24} right\r?\n')
    result = []
    pos = 0
    for match in pattern.finditer(proc.stdout):
        result.append(proc.stdout[pos:match.start()])
        left, original, right = (p.decode() for p in match.groups())
        result.append(dict(codex=left, base=original, claude=right))
        pos = match.end()
    result.append(proc.stdout[pos:])
    return result if len(result)==proc.returncode*2+1 and proc.returncode < 127 else fallback


def hunks(parts):
    return [v for v in parts if isinstance(v,dict)]


def resolve(parts, choice):
    values = choice.get('hunks') if isinstance(choice,dict) else None
    if not parts or not isinstance(values,list) or len(values)!=len(hunks(parts)):
        raise ValueError('모든 충돌 구간을 검토하세요.')
    values = iter(values)
    output = bytearray()
    for part in parts:
        if isinstance(part,bytes):
            output.extend(part)
            continue
        item = next(values)
        if isinstance(item,dict) and set(item)=={'text'} and isinstance(item['text'],str):
            text = item['text']
        elif item in ('codex','claude'):
            text = part[item]
        else:
            raise ValueError('구간별 선택이 올바르지 않습니다.')
        output.extend(text.encode())
    if len(output)>backups.MAX_BYTES or b'\0' in output or relay.sensitive(output.decode()):
        raise ValueError('편집한 병합 결과의 크기와 민감정보를 확인하세요.')
    return bytes(output)


# A narrow allowlist for leaf modules. No calls, templates, imports, globals,
# inferred initialization order or executable statements. Validation still runs.
_LITERAL = re.compile(rb"""export\s+const\s+[a-zA-Z_$][\w$]*\s*=\s*(?:true|false|null|-?\d+(?:\.\d+)?|"[^"\\\r\n]*"|'[^'\\\r\n]*')\s*;?""")


def _leaf(name, row):
    if Path(name).suffix.lower() not in ('.js', '.mjs', '.ts', '.mts'):
        return False
    return all(_LITERAL.fullmatch(data.strip()) for data in row[:3] if data is not None)


def _linked(source, target, rows):
    path = Path(target)
    needles = [path.name.encode()]
    if path.suffix in ('.ts','.tsx','.js','.jsx','.mjs','.mts'):
        needles.append(('/' + path.stem).encode())
    return any(needle in data for data in rows[source][:3] if data for needle in needles)


def independent(rows, conflicts, *, verified=False):
    """Hold removals, moves, manifests, and connected edits with the disputed group."""
    if not conflicts:
        return set()
    blocked = set(conflicts)
    code = set()
    for name,(old,a,b,_) in rows.items():
        leaf = Path(name).name
        if ((old is not None and (a is None or b is None)) or leaf.startswith(('.', 'tsconfig', 'package', 'vite.config',
                                                        'next.config', 'yarn.lock', 'pnpm-lock'))):
            blocked.add(name)
        if Path(name).suffix.lower() not in ('.md','.txt','.rst'):
            code.add(name)
        if old is None and any(old2 in (a,b) and old2 is not None and None in (a2,b2)
                               for old2,a2,b2,_ in rows.values()):
            blocked.add(name)
    if blocked & code:
        blocked.update(n for n in code if not verified or not _leaf(n, rows[n]))
    # Follow references transitively in both directions regardless of row order.
    pending = list(blocked)
    available = set(rows) - blocked
    while pending and available:
        target = pending.pop()
        linked = {name for name in available if _linked(name, target, rows)
                  or _linked(target, name, rows)}
        available.difference_update(linked)
        pending.extend(linked)
    return available
