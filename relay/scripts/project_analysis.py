"""Bounded, read-only analysis over the baseline, both branches and the candidate."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import posixpath
import re
import subprocess

import backups
import reconcile
import snapshots
import structured
import webcheck
from project_structures import candidate, java_info, python_info


MAX_SOURCES = 10000
MAX_EDGES = 200000
MAX_TOTAL = 24 * 1024 * 1024
WEB = webcheck.CODE + ('.css',)
SOURCE = WEB + ('.py', '.java')
MANIFESTS = {'package.json','package-lock.json','yarn.lock','pnpm-lock.yaml','bun.lock','bun.lockb'}
MIGRATION = re.compile(r'(?:^|/)(?:migrations?|db/changelog)/', re.I)
LIMIT = '프로젝트 분석 한도 초과'
UNVERIFIED = '프로젝트 의존성 또는 구문을 확인하지 못했습니다.'


def moves(rows):
    return reconcile.project_moves(rows)


def independent(result, conflicts):
    held = set(result['blocked']) | set(conflicts)
    return {name for group in result['groups'] if held.isdisjoint(group) for name in group}


class Graph:
    def __init__(self):
        self.parent = {}
        self.errors = set()
        self.warnings = set()
        self.failed = set()
        self.edges = 0

    def find(self, name):
        self.parent.setdefault(name, name)
        while self.parent[name] != name:
            self.parent[name] = self.parent[self.parent[name]]
            name = self.parent[name]
        return name

    def join(self, a, b):
        self.edges += 1
        if self.edges > MAX_EDGES:
            raise OverflowError
        self.parent[self.find(a)] = self.find(b)

    def fail(self, name, reason):
        self.errors.add(reason)
        self.failed.add(name)

    def result(self, rows, parsed):
        groups = defaultdict(list)
        for name in sorted(rows):
            groups[self.find(name)].append(name)
        failed = {self.find(name) for name in self.failed}
        return dict(groups=list(groups.values()), errors=sorted(self.errors),
                    warnings=sorted(self.warnings), parsed=parsed,
                    blocked=sorted(n for n in rows if self.find(n) in failed))


def _parse(keys):
    """Deduplicate by language and exact bytes. One parser launch per bounded batch."""
    cache, batch, size = {}, [], 0

    def flush():
        if batch:
            payload = [ext.encode() + b'\n' + data for ext,data in batch]
            facts = json.loads(structured._run('project', *payload))
            if len(facts) != len(batch):
                raise ValueError
            cache.update(zip(batch,facts))
            batch.clear()

    for ext,data in keys:
        if ext in WEB:
            if size + len(data) > 2 * 1024 * 1024 or len(batch) >= 512:
                flush()
                size = 0
            batch.append((ext,data))
            size += len(data)
        else:
            try:
                cache[ext,data] = python_info(data.decode()) if ext == '.py' else java_info(data)
            except (ValueError, SyntaxError, RecursionError):
                cache[ext,data] = {'invalid':True}
    flush()
    return cache


def _targets(name, spec, java):
    if name.endswith('.java'):
        yield from java.get(spec, ())
        return
    if name.endswith('.py'):
        level = len(spec) - len(spec.lstrip('.'))
        base = posixpath.dirname(name) if level else ''
        for _ in range(max(0,level-1)):
            base = posixpath.dirname(base)
        stem = posixpath.join(base,spec[level:].replace('.','/'))
        yield stem + '.py'
        yield stem + '/__init__.py'
        return
    if spec.startswith('/') or spec.startswith('.') or name.endswith('.css'):
        path = posixpath.normpath(posixpath.join(posixpath.dirname(name),spec)).lstrip('/')
        yield path
        stem = re.sub(r'\.[mc]?jsx?$', '',path)
        for ext in WEB + ('.json',):
            yield stem + ext
            yield stem + '/index' + ext


def _packages(graph, files, rows, paths):
    manifests = {}
    for name in sorted(paths):
        leaf = Path(name).name
        if leaf not in MANIFESTS:
            continue
        package = Path(name).with_name('package.json').as_posix()
        graph.join(name,package)
        if leaf not in ('package.json','package-lock.json'):
            if name in rows or package in rows:
                graph.fail(name, '지원하지 않는 잠금 파일의 의존성을 확인하세요.')
            continue
        data = files.get(name)
        if data is None:
            if name in rows:
                graph.fail(name, '패키지 또는 잠금 파일 삭제를 확인하세요.')
            continue
        doc = json.loads(data)
        if not isinstance(doc,dict):
            raise ValueError
        manifests[name] = doc

    for name, doc in manifests.items():
        if Path(name).name != 'package.json':
            continue
        lock = Path(name).with_name('package-lock.json').as_posix()
        sections = ('dependencies','devDependencies','optionalDependencies','peerDependencies')
        if lock in manifests:
            packages = manifests[lock].get('packages')
            root = packages.get('') if isinstance(packages,dict) else None
            if not isinstance(root,dict) or any(root.get(k,{}) != doc.get(k,{}) for k in sections):
                graph.fail(name,'의존성과 잠금 파일이 일치하지 않습니다.')
                continue
            for section in ('dependencies','devDependencies'):
                constraints = doc.get(section,{})
                if not isinstance(constraints,dict):
                    raise ValueError
                for package, version in constraints.items():
                    installed = packages.get('node_modules/' + package)
                    if not isinstance(installed,dict) or (
                            re.fullmatch(r'\d+\.\d+\.\d+',version) and installed.get('version') != version):
                        graph.fail(name,'잠금 파일의 패키지 버전 불일치')
        elif name in rows:
            old = json.loads(rows[name][0] or b'{}')
            if not isinstance(old,dict) or any(old.get(k,{}) != doc.get(k,{}) for k in sections):
                graph.fail(name,'변경된 의존성의 잠금 파일을 확인하세요.')
    return manifests


def _migrations(graph, files, rows, paths):
    order = defaultdict(dict)
    latest = defaultdict(int)
    pending = []
    for name in sorted(paths):
        if not MIGRATION.search(name) or not name.lower().endswith('.sql'):
            continue
        folder = posixpath.dirname(name)
        graph.join(name, folder)
        match = re.match(r'[vV]?(\d{1,20})(?:\D|$)', posixpath.basename(name))
        if not match:
            if name in rows:
                graph.fail(name, '마이그레이션 순서 확인 필요')
            continue
        number = int(match[1])
        if number in order[folder]:
            graph.fail(name, '마이그레이션 번호 중복')
        order[folder][number] = name
        if name not in rows or rows[name][0] is not None:
            latest[folder] = max(latest[folder],number)
        if name in rows:
            pending.append((name,folder,number))
    for name,folder,number in pending:
        if number <= latest[folder]:
            graph.fail(name, '기존 마이그레이션 변경 또는 순서 오류')
        if re.search(rb'\b(?:drop|truncate|delete|rename|update)\b',files.get(name) or b'',re.I):
            graph.fail(name, '파괴적 마이그레이션 검토 필요')


def _type_mismatches(snapshot):
    # Publication groups include discarded branches. Use only this snapshot's
    # imports for type checks so switching providers can introduce or fix a bug.
    mismatches = Counter()
    if not any(facts.get('expected') for facts in snapshot.values()):
        return mismatches
    links = Graph()
    for name, facts in snapshot.items():
        if name.endswith(webcheck.CODE):
            for spec, _ in facts['imports']:
                target = next((p for p in _targets(name, spec, {}) if p in snapshot), None)
                if target and target.endswith(webcheck.CODE):
                    links.join(name, target)

    supplied = defaultdict(set)
    for name, facts in snapshot.items():
        key = links.find(name)
        for field, kind in facts.get('fields', []):
            if kind:
                supplied[key, field].add(kind)
    for name, facts in snapshot.items():
        key = links.find(name)
        for field, expected in facts.get('expected', []):
            for actual in supplied[key, field]:
                if actual != expected:
                    mismatches[name, field, expected, actual] += 1
    return mismatches


def _contracts(graph, info, before, rows):
    """Check stale consumers only within their dependency component."""
    for consumer, _, _, _ in _type_mismatches(info) - _type_mismatches(before):
        graph.fail(consumer, 'API 응답 타입과 사용 방식 불일치')
    uses, classes, styles, supplied = (defaultdict(set) for _ in range(4))
    for name, facts in info.items():
        key = graph.find(name)
        uses[key].update(facts.get('uses',[]))
        classes[key].update(facts.get('classes',[]))
        styles[key].update(facts.get('styles',[]))
        supplied[key].update(field for field,_ in facts.get('fields',[]))
    for name in rows:
        key = graph.find(name)
        old, new = before.get(name,{}), info.get(name,{})
        if new.get('units'):
            graph.fail(name,'통화·시간 단위 불일치')
        if new.get('typeError'):
            graph.fail(name,'타입 계약 불일치')
        removed = set(old.get('styles',[])) - styles[key]
        if removed & classes[key]:
            graph.fail(name,'CSS 클래스와 JSX 참조 불일치')
        prior, fields = dict(old.get('fields',[])), dict(new.get('fields',[]))
        if (prior.keys() - supplied[key]) & uses[key]:
            graph.fail(name,'API 필드 변경 후 이전 참조가 남아 있습니다.')
        for field in prior.keys() & fields.keys():
            if prior[field] and fields[field] and prior[field] != fields[field]:
                graph.warnings.add('API 필드 타입 변경 검토 필요')
        if set(old.get('exports',[])) - set(new.get('exports',[])):
            graph.warnings.add('공개 심볼 이동 또는 이름 변경 검토 필요')


def _implicit_edges(graph, versions, facts, rows):
    # A frontend may consume an API over the network without importing it.
    # Shared field names suggest a link, but do not prove a broken contract.
    providers, consumers = {}, defaultdict(set)
    for name, values in versions.items():
        for value in set(values) - {None}:
            item = facts[value]
            for field,_ in item.get('fields',[]):
                if isinstance(field,str):
                    if field in providers and providers[field] != name:
                        providers[field] = None
                    else:
                        providers[field] = name
            for field in item.get('uses',[]):
                consumers[field].add(name)
    for field, names in consumers.items():
        provider = providers.get(field)
        if provider:
            for name in names:
                if graph.find(name) != graph.find(provider):
                    graph.join(name,provider)
                    if provider in rows or name in rows:
                        graph.warnings.add('공유 필드의 API 계약 검토 필요')


def _analyze(root, rows, candidate):
    paths = snapshots.names(root,duet=True) | set(rows)
    names = sorted(n for n in paths if n.endswith(SOURCE) or Path(n).name in MANIFESTS
                   or (MIGRATION.search(n) and n.endswith('.sql')))
    if len(names) > MAX_SOURCES:
        raise OverflowError
    graph, versions, files, keys = Graph(), {}, {}, {}
    total = 0
    for name in names:
        if not snapshots.eligible(name):
            raise ValueError
        if name in rows:
            old,a,b,_ = rows[name]
        else:
            old = a = b = backups.read_file(root,name)[0]
        merged = candidate.get(name, old)
        files[name] = merged
        values = old,a,b,merged
        total += sum(len(v) for v in set(values) if v is not None)
        if total > MAX_TOTAL:
            raise OverflowError
        if name.endswith(SOURCE):
            ext = Path(name).suffix
            versions[name] = [(ext,data) if data is not None else None for data in values]
            keys.update(dict.fromkeys(v for v in versions[name] if v is not None))
    facts = _parse(keys)
    manifests = _packages(graph,files,rows,paths)
    _migrations(graph,files,rows,paths)
    java, css, moved = defaultdict(list), {}, {}
    before, info = {}, {}
    for name, values in versions.items():
        if name.endswith('.java'):
            java[Path(name).stem].append(name)
        if values[0]:
            before[name] = facts[values[0]]
        if values[-1]:
            info[name] = facts[values[-1]]
        for value in set(values) - {None}:
            item = facts[value]
            if item.get('invalid') or item.get('dynamic'):
                raise ValueError
            for key in item.get('styles',[]) + item.get('classes',[]):
                graph.join(name,css.setdefault(key,name))

    for name, (old, a, b, _) in rows.items():
        if None in (old, a, b):
            for data in set((old, a, b)) - {None, b''}:
                # Even an unresolved move belongs in one publication group.
                for identity in {data, reconcile.move_key(name, data)}:
                    graph.join(name, moved.setdefault(identity, name))
        if name.endswith(WEB):
            for parent in Path(name).parents:
                manifest = (parent/'package.json').as_posix()
                if manifest in rows:
                    graph.join(name,manifest)
                    break

    current = {n for n in paths if n not in files or files[n] is not None}
    for name,values in versions.items():
        for version in set(values) - {None}:
            for spec,fields in facts[version]['imports']:
                targets = [n for n in _targets(name,spec,java) if n in paths]
                for target in targets:
                    graph.join(name,target)
                if version != values[-1]:
                    continue
                actual = next((n for n in targets if n in current),None)
                if actual:
                    provider = info.get(actual)
                    if provider and not provider.get('open') and not actual.endswith('.css'):
                        missing = set(fields) - set(provider['exports'])
                        if missing and (not actual.endswith('.java') or
                                        missing.intersection(before.get(actual,{}).get('exports',[]))):
                            graph.fail(name,'API 의존성의 공개 심볼을 찾지 못했습니다.')
                elif targets or spec.startswith(('.','/')):
                    graph.fail(name,'로컬 의존성 경로를 확인하세요.')
                elif name.endswith(WEB):
                    package = '/'.join(spec.split('/')[:2]) if spec.startswith('@') else spec.split('/')[0]
                    manifest = next(((p/'package.json').as_posix() for p in Path(name).parents
                                     if (p/'package.json').as_posix() in manifests),None)
                    doc = manifests.get(manifest,{})
                    if not any(package in doc.get(section,{}) for section in
                               ('dependencies','devDependencies','optionalDependencies','peerDependencies')):
                        graph.fail(name,'선언되지 않은 패키지 의존성')
    _contracts(graph,info,before,rows)
    _implicit_edges(graph,versions,facts,rows)
    return graph.result(rows,len(facts))


def analyze(root, rows, candidate):
    try:
        return _analyze(Path(root),rows,candidate)
    except (OverflowError, ValueError, TypeError, RecursionError, OSError, subprocess.SubprocessError) as exc:
        return dict(errors=[LIMIT if isinstance(exc,OverflowError) else UNVERIFIED],
                    warnings=[], groups=[sorted(rows)], blocked=sorted(rows), parsed=0)
