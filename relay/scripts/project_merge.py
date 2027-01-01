"""Plan and verify a connected change set. Only duet_merge writes the checkout."""
from pathlib import Path

import agent_merge
import autosave
import duet_merge
import isolate
import project_analysis as analysis
import project_policy as policy
import project_proposal as proposal
import protect
import relay
import safety
import snapshots

SOURCE = agent_merge.EXTENSIONS | {'.css', '.py', '.java'}
MAX_REPAIRS = 2
MAX_CALLS = 4


class Hold(RuntimeError):
    """The candidate needs human input."""


def _check_result(run):
    try:
        if not run()['passed']:
            return ['등록된 동작 검사 불일치']
    except isolate.CheckExit as exc:
        if getattr(exc, 'returncode', None) in (2, 3, 5):
            return [{2:'웹 구문 오류', 3:'API 의존성 오류', 5:'TypeScript 타입 오류'}[exc.returncode]]
        raise
    except safety.CandidateFailure as exc:
        if not hasattr(exc, 'check_exit'):
            return ['파일 구문 오류']
        raise
    return []


def execute(session, revision, approval):
    root, base, trees, folder = session.root, session.data['base'], session.trees, session.folder
    args = root, base, trees, folder, revision
    with autosave.locked(session.store):
        _, current, source, _, config, _ = duet_merge._inputs(root, base, trees)
        if (current != revision or not config or config.get('project') is not True
                or protect.load(folder, duet_merge.PARTIAL) or relay.checked(folder/duet_merge.UNDO)):
            raise Hold('프로젝트 자동 해결 설정 또는 변경이 달라졌습니다.')
        boundary = snapshots.boundary(root, duet=True)
        try:
            rules = policy.evidence(root, approval, config, source)
        except ValueError as exc:
            raise Hold(str(exc)) from exc
    # A restart may have identical files but a different Live request or room.
    stamp = relay.checksum([list(approval[1:]) if approval else None, rules, boundary], "")
    with session.lock:
        if session.data.setdefault("projectEvidence", stamp) != stamp:
            raise Hold("중단 이후 공유 세션 또는 결정이 바뀌었습니다.")
        session._save()
    rows = duet_merge.arrange(source, config)
    protected = {p for p in rows if policy.protected(p, config)}
    editable = {p:r for p,r in rows.items() if p not in protected and Path(p).suffix.lower() in SOURCE
                and all(v is not None for v in r[:3])}
    candidate = {}
    for p,(old,left,right,_) in rows.items():
        new, conflict, _ = duet_merge._plan(p,old,left,right,config,source,False)
        if not conflict:
            candidate[p] = new
    conflicts = set(rows) - candidate.keys()

    protected = {p for p in protected if not policy.safe_json_change(p, config, rows[p], candidate.get(p))}

    def check():
        if (session.stop.is_set() or protect.load(session.store, safety.CONFIG) != config
                or policy.evidence(root, approval, config, source) != rules
                or snapshots.boundary(root, duet=True) != boundary):
            raise Hold('작업, 결정 또는 프로젝트 사용 동의가 바뀌었습니다.')

    def current_inputs():
        check()
        with autosave.locked(session.store):
            if duet_merge._inputs(root, base, trees)[1] != revision:
                raise Hold('검토 중 작업이 변경되었습니다.')
        return True

    def publish(files, **kwargs):
        return duet_merge.merge(*args, {}, approval=approval, project=files, evidence=check, **kwargs)

    def usage(counts):
        with session.lock:
            total = session.data.setdefault('agentUsage', {})
            for k,v in counts.items():
                total[k] = total.get(k,0) + v
            session._save()

    def note(message):
        with session.lock:
            history = session.data.setdefault('projectSteps', [])
            history.append(message)
            del history[:-32]
            session._phase('merging', message)

    def ask(prompt, payload):
        if not approval:
            raise Hold('Live 공유가 허용된 두 대화가 필요합니다.')
        current_inputs()
        with session.lock:
            used = session.data.get('projectCalls',0)
            if used >= MAX_CALLS:
                raise Hold('이 작업의 자동 검토 횟수를 모두 사용했습니다.')
            session.data['projectCalls'] = used + 1
            session._save()
        try:
            response = agent_merge.ask(prompt, payload, session.stop, usage, current_inputs)
        except (ValueError, OSError, TypeError, KeyError) as exc:
            raise Hold('Codex 실행 경로, 로그인 및 응답 형식을 확인하세요.') from exc
        if not response:
            raise Hold('Codex 검토 응답을 확인할 수 없습니다.')
        current_inputs()
        return response

    # Only model-edited, disputed, shared or rule-bound files require model review.
    # Single-owner work can contain private paths. Always test the entire candidate.
    required = conflicts | {rule['path'] for rule in rules}
    required.update(p for p, (old, a, b, _) in editable.items() if old != a and old != b)

    def review_rows():
        connected = {p for group in report['groups'] if required.intersection(group) for p in group}
        return {p:r for p,r in editable.items()
                if p in required or (p in connected and proposal.shareable_context(p, r))}

    def parts(scope):
        return {p:candidate[p] for p in scope if p in candidate}

    def partial(report):
        current_inputs()
        if not config.get('partial'):
            raise Hold('해결되지 않은 충돌이 있습니다. 변경을 검토하세요.')
        blocked = conflicts | protected | {p for p,r in rows.items() if r[0] is not None and None in r[1:3]}
        blocked.update(rule['path'] for rule in rules)
        eligible = analysis.independent(report, blocked)
        subset = {p:v for p,v in candidate.items() if p in eligible and p not in blocked}
        if not subset or analysis.analyze(root,{p:rows[p] for p in subset},subset)['errors']:
            raise Hold('독립적으로 검증할 수 있는 변경이 없습니다.')
        note('독립 작업 부분 검사 및 최종 검사')
        return publish(subset, partial=True), True

    note('프로젝트 변경 분석 · 파일 %d개 · 충돌 %d개' % (len(rows),len(conflicts)))
    def analyze():
        result = analysis.analyze(root, source, candidate)
        for reason in (analysis.LIMIT, analysis.UNVERIFIED):
            if reason in result['errors']:
                raise Hold(reason)
        return result

    report = analyze()
    if protected:
        raise Hold('검사·설정·의존성·마이그레이션 변경을 검토하세요. ' + ' '.join(report['errors'][:2]))
    if conflicts:
        if not approval or conflicts - editable.keys():
            return partial(report)
        note('충돌 구간 자동 해결')
        scope = review_rows()
        changes = proposal.propose(scope, parts(scope), rules, None, ask)
        if not changes and session.data.get('projectCalls',0) <= MAX_CALLS - 2:
            retry = {p:editable[p] for p in conflicts}
            note('독립 계산 추가 통합 확인')
            changes = proposal.integrate(retry, [r for r in rules if r['path'] in retry], ask)
        if set(changes) != conflicts:
            return partial(report)
        candidate.update(changes)
    modified = bool(conflicts)
    for attempt in range(MAX_REPAIRS + 1):
        current_inputs()
        report = analyze() if attempt or conflicts else report
        if report['warnings']:
            note('분석 경고 · ' + ' '.join(report['warnings'][:2]))
        note('격리 검사 %d회차' % (attempt+1))
        issues = report['errors'] + _check_result(lambda:publish(candidate, trial=True))
        if not issues:
            note('격리 검사 통과 · %d회차' % (attempt+1))
            break
        note('검사 실패 · ' + ' '.join(issues[:3]))
        if not editable or attempt == MAX_REPAIRS or session.data.get('projectCalls',0) > MAX_CALLS - 2:
            raise Hold('오류가 남아 원본 반영을 보류했습니다.')
        note('자동 수정 %d회차' % (attempt+1))
        changes = proposal.propose(editable, parts(editable), rules, issues, ask)
        if (not changes or not set(changes) <= editable.keys()
                or all(candidate[p] == new for p,new in changes.items())):
            raise Hold('안전한 수정안을 확인하지 못했습니다.')
        candidate.update(changes)
        required.update(changes)
        modified = True

    if modified or rules:
        note('수정 후보 독립 검토')
        scope = review_rows()
        if not proposal.review(scope, parts(scope), rules, ask):
            raise Hold('독립 검토가 승인하지 않았습니다.')
        note('독립 검토 통과')
    current_inputs()
    note('원본 반영 전 최종 검사')
    return publish(candidate), False
