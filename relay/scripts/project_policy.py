"""Scoped project decisions. Only individual rules can cross the review boundary."""
from fnmatch import fnmatchcase
import json
from pathlib import Path
import posixpath
import re
import secrets
import time

import backups
import portable_fs
import privacy
import relay
import snapshots

SOURCE = {'.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.mts', '.cts', '.py', '.java', '.css'}
CONTROL = re.compile(
    r'(?i)(?:^|[./_-])(?:__tests__|tests?|specs?|verify|checks?|scripts?|fixtures?|__snapshots__|'
    r'configs?|settings|tsconfig|jsconfig|package|requirements|migrations?|migrate|db|database|'
    r'manifest|gradle|private|node_modules|conftest|jest|vitest|playwright|cypress|e2e)(?:[./_-]|$)')
IDENTIFIER = r'[A-Za-z_$][A-Za-z0-9_$]*'


def _discovered(path, args):
    # unittest supports positional, joined and separate discovery arguments.
    options = {}
    if 'discover' in args:
        params = iter(args[args.index('discover') + 1:])
        for arg in params:
            for key, flag in (('start-directory', '-s'), ('pattern', '-p'), ('top-level-directory', '-t')):
                if arg.startswith(flag) or arg == '--' + key or arg.startswith('--' + key + '='):
                    value = arg[2:] if arg.startswith(flag) else arg.partition('=')[2]
                    options[key] = value.lstrip('=') or next(params, '')
                    break
            else:
                if not arg.startswith('-'):
                    options.setdefault('pattern' if 'start-directory' in options else 'start-directory', arg)
    start = posixpath.normpath(options.get('start-directory', '.'))
    if start != '.' and not path.startswith((start + '/', start.replace('.', '/') + '/')):
        return False
    return fnmatchcase(posixpath.basename(path), options.get('pattern', 'test*.py'))


NPM = {'npm', 'npm.cmd', 'npm-cli.js'}
SHELL = {'sh', 'bash', 'dash', 'zsh', 'ksh', 'fish', 'pwsh', 'powershell', 'cmd'}


def _runner(command):
    return posixpath.basename(command[0].replace('\\', '/').casefold()).removesuffix('.exe')


def _literal_script(line):
    """Only recognize direct interpreter + relative script. Never expand shell syntax."""
    if not isinstance(line, str):
        return None
    match = re.fullmatch(r'[ \t]*(node(?:js)?|python3?)[ \t]+([\w./-]+\.(?:[cm]?js|py))[ \t]*', line)
    if match and portable_fs.valid_relative(match[2]) and snapshots.eligible(match[2]):
        return posixpath.normpath(match[2]).casefold()
    return None


def _npm_guard(config):
    commands = [config[key] for key in ('argv', 'partial') if config.get(key) and _runner(config[key]) in NPM]
    if not commands:
        return None
    raw, _ = backups.read_file(relay.repository(), 'package.json')
    if not raw:
        return None
    manifest = json.loads(raw)
    scripts = manifest.get('scripts') if isinstance(manifest, dict) else None
    if not isinstance(scripts, dict):
        return None
    targets = set()
    for command in commands:
        if command[1:] in (['test'], ['t']):
            name = 'test'
        elif len(command) == 3 and command[1] in ('run', 'run-script'):
            name = command[2]
        else:
            return None
        for hook in ('pre' + name, name, 'post' + name):
            if hook != name and hook not in scripts:
                continue
            target = _literal_script(scripts.get(hook))
            if not target:
                return None
            targets.add(target)
    return dict(digest=backups.digest(raw), targets=sorted(targets))


def _gate_path(path, command, npm):
    """Recognize local check entrypoints without importing or executing the gate."""
    if not command:
        return False
    args = [arg.replace('\\', '/').casefold() for arg in command]
    runner = _runner(command)
    if runner in NPM:
        return not npm or path in npm['targets']
    if runner in SHELL:
        target = _literal_script(command[2]) if len(command) == 3 and command[1] == '-c' else None
        return not target or path == target
    if runner in ('node','nodejs') and any(
            arg.startswith(('-e','-p','--eval','--print')) for arg in args[1:]):
        return True
    # Python -c (including joined flags) can read JSON without a file argument.
    if path.endswith('.json') and runner.startswith('python') and any(
            re.match(r'-[a-zA-Z]*c', arg) for arg in command[1:]):
        return True
    # Wrappers (including env) can hide the executable or the check's entry file.
    if runner not in ('node','nodejs','pytest','unittest') and not re.fullmatch(
            r'python(?:[23](?:\.\d+)?)?', runner):
        return True
    unittest = runner == 'unittest'
    for i, arg in enumerate(args):
        target = arg.split('=', 1)[-1] if arg.startswith('-') else arg
        target = posixpath.normpath(target.split('::', 1)[0])
        if path == target:
            return True
        if runner in ('node', 'nodejs') and path in (target + '.js', posixpath.normpath(target + '/index.js')):
            return True
        if path == posixpath.normpath(target + '/__main__.py'):
            return True
        module = i and args[i-1] == '-m'
        if arg.startswith('-m') and len(arg) > 2:
            module = True
            target = arg[2:]
        if module and target == 'unittest':
            unittest = True
        if (module or unittest) and re.fullmatch(r'\w+(?:\.\w+)*', target):
            # A dotted unittest selector can end in a class and method. Any
            # prefix may load a module or execute a package initializer.
            prefix = target.replace('.', '/')
            while prefix:
                if path in (prefix + '.py', prefix + '/__init__.py', prefix + '/__main__.py'):
                    return True
                prefix = posixpath.dirname(prefix)
    return unittest and _discovered(path, args)


def protected(path, registered):
    """Exclude verification inputs, credentials, manifests and data changes from model edits."""
    return Path(path).suffix.lower() == '.json' or _protected_path(path, registered)


def _protected_path(path, registered):
    name = Path(path)
    if (not portable_fs.valid_relative(path) or not portable_fs.valid_windows_relative(path)
            or not path.isprintable() or name.as_posix() != path or "\\" in path
            or any(p.startswith('.') for p in name.parts) or not snapshots.eligible(path)
            or privacy.sensitive(path) or privacy.EXCERPT.search(path) or CONTROL.search(path)
            or re.search(r'^(?:[Tt]est|[Ss]pec|[Cc]heck)[A-Z]|(?:Tests?|Spec|Config|Migration)$', name.stem)
            or name.name.lower() in ('setup.py', 'makefile', 'dockerfile', 'gemfile', 'pipfile')
            or name.suffix.lower() in {'.toml', '.xml', '.yaml', '.yml', '.lock', '.ini',
                                       '.sql', '.db', '.sqlite', '.sqlite3', '.gradle', '.properties'}):
        return True
    return any(_gate_path(path.casefold(), registered.get(key), registered.get('npm_guard'))
               for key in ('argv', 'partial'))


DATA_CONTROL = re.compile(
    r'(?i)config|settings|lock|manifest|package|dependencies|scripts?|hooks?|commands?|'
    r'tests?|specs?|check|oracle|verify|fixture|snapshot|schema|expect|mock|gate|'
    r'auth|private|cookie|pass|pwd|secret|credential|token|key|certificate|session|'
    r'compiler|formatter|indentwidth|linter|plugins?|extends|overrides|'
    r'prototype|constructor|(?:^|[/_-])(?:env|environment|ci|build|deploy|security|permissions?|'
    r'biome|prettier|turbo|nx|angular|tslint|stylelint|jest|launch|tasks|workspaces?|'
    r'vite|eslint|babel|webpack|composer|npm|yarn|pnpm|deno|firebase|vercel|docker)(?:[/_-]|$)')


def _data_object(pairs):
    result = {}
    for key, value in pairs:
        if (key in result or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}', key)
                or DATA_CONTROL.search(key) or backups.PRIVATE.search(key)
                or privacy.sensitive(key + '=x') or privacy.EXCERPT.search(key)):
            raise ValueError('Ambiguous data key')
        result[key] = value
    return result


def _data_values(old, left, right, merged):
    if any(type(v) is not type(old) for v in (left, right, merged)):
        return False
    if isinstance(old, dict):
        return (old.keys() == left.keys() == right.keys() == merged.keys()
                and all(_data_values(old[k], left[k], right[k], merged[k]) for k in old))
    if old != left and old != right and left != right:
        return False
    if merged != (left if left != old else right):
        return False
    if type(old) is int:
        return all(abs(v) < 2**53 and not privacy.sensitive(str(v)) for v in (old, left, right))
    return isinstance(old, str) and all(
        re.fullmatch(r'[\w -]{1,128}', v) and not privacy.sensitive(v)
        and not privacy.EXCERPT.search(v) for v in (old, left, right))


def safe_json_change(path, registered, row, candidate):
    """Allow only a deterministic merge of existing application data outside model edits."""
    if (not re.fullmatch(r'(?:src|app)/(?:api|data)/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.json', path)
            or _protected_path(path, registered) or DATA_CONTROL.search(path[:-5])
            or row[3] & 0o111):
        return False
    versions = (*row[:3], candidate)
    if any(not isinstance(v, bytes) or len(v) > backups.MAX_BYTES for v in versions):
        return False
    try:
        old, left, right, merged = (json.loads(v.decode(), object_pairs_hook=_data_object)
                                    for v in versions)
        return isinstance(old, dict) and old != merged and _data_values(old, left, right, merged)
    except (ValueError, RecursionError):
        return False


def disable(config):
    if config.pop('project', None):
        config.pop('project_id', None)
        config.pop('npm_guard', None)
        config.pop('decision_history', None)
        if not config.get('intent'):
            config.pop('decisions', None)


def _rule(path, variable, requirement, registered):
    if (Path(path).suffix.lower() not in SOURCE or protected(path, registered)
            or not re.fullmatch(IDENTIFIER, variable) or backups.PRIVATE.search(variable)):
        raise ValueError('변경 소스의 상대 경로와 공개 식별자를 확인하세요.')
    if requirement is not None:
        requirement = requirement.strip()
        if (not requirement or len(requirement) > 320 or not requirement.isprintable()
                or privacy.sensitive(requirement) or privacy.EXCERPT.search(requirement)
                or re.search(r'\\|(?<!\w)/\S|\b[A-Za-z]:/|://', requirement)):
            raise ValueError('민감정보와 로컬 경로 없이 요구사항 한 줄만 지정하세요.')
    return dict(path=path, variable=variable, requirement=requirement)


def configure(config, args):
    if args.action == 'project-on':
        config.pop('npm_guard', None)
        guard = _npm_guard(config)
        if guard:
            config['npm_guard'] = guard
        config['project'] = True
        # Re-enabling an identical gate cannot revive a pending model approval.
        config['project_id'] = secrets.token_hex(12)
        print('ContextDuet · 필터링한 변경과 요구사항을 Codex에 보내며 최대 4회 추가 호출 비용이 발생할 수 있습니다.')
    elif args.action == 'project-off':
        disable(config)
    else:
        rule = _rule(args.path, args.variable, args.requirement, config)
        entries = config.setdefault('decisions', {}).setdefault(args.path, {})
        if args.requirement is None:
            entries.pop(args.variable, None)
        else:
            entries[args.variable] = rule['requirement']
        history = config.setdefault('decision_history', [])
        history.append(dict(rule, source='verify', time=time.time_ns()))
        del history[:-128]


def _requests(root, approval):
    import always
    import coordination
    records, name, sequence = approval
    cfg = always.read(records)
    if not cfg or (cfg['name'], cfg['seq']) != (name, sequence) or not cfg['share']:
        raise ValueError('공유 설정 또는 작업 상태가 변경되었습니다.')
    for side in ('codex', 'claude'):
        active = coordination.session(root, cfg, side)
        if not active or not active[2].get('turn'):
            raise ValueError('두 대화의 현재 요청과 공유 상태를 확인하세요.')
        rows = coordination.requests(active)
        if active[2].get('promptSeen', True) and not rows:
            raise ValueError('비공개 또는 만료된 요청입니다.')
        for row in rows:
            text = row['text']
            if (text.endswith(' …') or privacy.sensitive(text) or privacy.EXCERPT.search(text)):
                raise ValueError('요청이 생략되었거나 민감정보가 포함되어 있습니다.')
            yield text


EXPLICIT = re.compile(r'(?:확정|DECISION)\s+(\S+)\s+(' + IDENTIFIER + r')\s*=\s*(.*)')
UNIT = r'%|percent|원|달러|센트|초|밀리초|분|시간|KRW|USD|cents?|dollars?|ms|s|seconds?|minutes?'
NATURAL = re.compile(
    r'(?i)(?:(?:please )?(?:set|change|update) )?`?([^\s`]+?)`?(?:의|에서|:)?\s+'
    r'`?(' + IDENTIFIER + r')`?(?:[는은를을]\s*|\s*[=:]\s*|\s+(?:to |is |should be )?)'
    r'([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*'
    r'(' + UNIT + r')'
    r'(?:(?:으?로)?\s*(?:설정|변경|수정|유지|적용|해|고정)(?:해)?(?:\s*줘|주세요|한다)?)?')
UNCLEAR = re.compile(r'\d\s*(?:' + UNIT + r')(?![a-z])', re.I)


def _extract(text, paths):
    for line in re.split(r'\n|(?<=[.!?])\s+', text):
        line = line.strip()
        explicit = EXPLICIT.fullmatch(line)
        if explicit:
            if explicit[1] in paths:
                yield explicit.groups()
            continue
        match = NATURAL.fullmatch(line.rstrip('.!'))
        if match and match[1] in paths:
            unit = match[4].lower()
            yield match[1], match[2], match[3].replace(',', '') + ('%' if unit == 'percent' else unit)
        elif UNCLEAR.search(line) and any(path in line for path in paths):
            raise ValueError('경로·식별자·수치·단위가 명확한 요구사항을 한 줄에 하나씩 지정하세요.')


def evidence(root, approval, registered, paths):
    """Re-read on each guard check. No reply, conversation, or decision history is exported."""
    if registered.get('npm_guard'):
        raw, _ = backups.read_file(root, 'package.json')
        if not raw or backups.digest(raw) != registered['npm_guard']['digest']:
            raise ValueError('등록한 npm 검사 설정이 변경되었습니다. 프로젝트 병합을 다시 승인하세요.')
    paths = set(paths)
    rules = {}
    def add(path, variable, value):
        rule = _rule(path, variable, value, registered)
        if rules.setdefault((path, variable), rule) != rule:
            raise ValueError('같은 대상의 확정 요구사항이 서로 다릅니다.')
    for path, entries in registered.get('decisions', {}).items():
        if path in paths:
            for variable, value in entries.items():
                add(path, variable, value)
    if approval is not None:
        for text in _requests(root, approval):
            for rule in _extract(text, paths):
                add(*rule)
    return [rules[k] for k in sorted(rules)]
