# ContextDuet

Codex와 Claude Code가 한 Git 프로젝트에서 **서로의 결정을 공유하며 동시에 코드를 수정**할 수 있게 해 주는 도구입니다. macOS, Windows, Linux에서 사용할 수 있습니다.

두 앱에서 같은 폴더를 열고 각자 맡을 일을 알려 주세요. 독립 모드에서는 각 앱이 별도 Git 워크트리에서 편집합니다. ContextDuet이 두 변경을 합쳐 검사한 뒤 원본에 반영합니다.

<div align="center">

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet)
![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931)
[![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet)
[![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

**한국어** · [English](README.md) · [빠른 시작](#빠른-시작) · [사용 가이드](docs/usage.ko.md)

</div>

![Codex가 배송비를, Claude Code가 할인을 추가합니다. 대시보드에서 두 계산을 합친 코드와 테스트 결과를 확인합니다.](docs/assets/dashboard-ko.gif)

*5.3.2 대시보드에서 [결제 실험](#다섯-가지-과제와-세-가지-작업-방식)을 재생한 화면입니다.*

**웹 병합** · 같은 결제 버튼에 Codex가 테스트용 속성을, Claude가 접근성 이름을 추가하면 두 속성을 함께 검사합니다. 반품 기한을 각각 14일과 30일로 바꿨다면 기존 값을 유지합니다. [대시보드](docs/duet.ko.md)에서 충돌 구간을 직접 고치거나 한쪽을 고르면 다시 검사합니다.

## 목차

- [ContextDuet이 필요한 이유](#contextduet이-필요한-이유) · [주요 기능](#주요-기능)
- [빠른 시작](#빠른-시작) · [실시간 대시보드](#실시간-대시보드)
- [수동 인계와 MCP](#수동-인계와-mcp) · [공유 폴더의 덮어쓰기 방지](#공유-폴더의-덮어쓰기-방지)
- [다른 도구와의 차이](#다른-도구와의-차이) · [비교 실험](#다섯-가지-과제와-세-가지-작업-방식)
- [명령어](#명령어) · [기록과 개인정보](#기록과-개인정보) · [업데이트 이력](#업데이트-이력)

---

## ContextDuet이 필요한 이유

회원 모집 페이지에서 Codex는 신청 버튼을, Claude Code는 접수 API를 수정한다고 가정해 보세요. 서버는 오후 6시 정각에 접수를 마감하지만 화면에서는 6시 정각까지 신청할 수 있습니다. 서로 다른 파일을 고쳤으니 Git은 충돌 없이 두 변경을 합칩니다.

이때 두 앱 모두 **“6시 정각부터 신청 불가”**라는 결정을 알아야 합니다. 한쪽이 이 규칙을 `NOTES.md`에 적으면 ContextDuet이 추가된 내용을 상대 대화에 전달합니다. 마감 시각을 확인하는 테스트를 등록해 두면 두 변경을 합친 뒤 원본에 반영하기 전에 검사할 수도 있습니다.

## 주요 기능

| 하고 싶은 일 | 사용 방법 |
| --- | --- |
| 두 앱에서 동시에 개발하기 | [독립 모드](#빠른-시작)를 한 번 설정하면 같은 작업 폴더와 브랜치의 새 대화가 자동으로 연결됩니다. |
| 대화 중 바뀐 결정 공유하기 | [Live](docs/always.ko.md)가 요청, 답변, 변경된 코드의 일부를 전달합니다. 종료 직전에 도착한 결정도 한 번 더 확인합니다. |
| 누가 어떤 파일을 고치는지 보기 | [대시보드](#실시간-대시보드)에서 앱별 변경을 비교하고 [웹 오버레이](docs/overlay.ko.md)에서 작업 영역과 미리보기를 전환합니다. |
| 한 가지 목표를 두 CLI에 나눠 맡기기 | [Duet](docs/duet.ko.md)에서 목표와 역할을 정하고 실행합니다. |
| 다른 앱에서 이어서 작업하기 | [수동 인계](#수동-인계와-mcp)로 결정과 다음 작업을 저장하고 같은 이름으로 불러옵니다. |

## 빠른 시작

### 설치

같은 사용자 계정에 Git, Python 3.9 이상, Node.js와 npm을 설치하고 Codex와 Claude Code에 로그인하세요. Windows에서 기본 협업에는 WSL이 필요하지 않습니다. macOS 메뉴바에는 Xcode Command Line Tools가 필요합니다.

| 운영체제 | 프로젝트 상태 | 등록한 테스트와 스크립트 격리 |
| --- | --- | --- |
| macOS | 메뉴바와 로컬 상태 화면 | sandbox-exec |
| Windows | 사용자 로그인 시 시작하는 서비스와 로컬 상태 화면 | Docker Desktop의 Linux 컨테이너 |
| Linux | XDG 자동 시작과 로컬 상태 화면 | Bubblewrap, 미설치 시 Docker |

Docker를 쓴다면 먼저 로컬 엔진에서 `docker pull node:20`을 실행하세요. `doctor`로 격리 실행 가능 여부를 확인하세요. 격리가 필요한 검사를 실행할 수 없으면 병합을 보류합니다. 외부 앱의 직접 쓰기를 제한하는 `protect`와 전용 쓰기 서비스는 macOS 전용입니다.

> **7.0 시험 브랜치** · 아래 npm 명령은 배포 후 사용할 예시입니다. 지금 시험하려면 아래 Git 빌드 절차를 따르고 `npx context-duet@7.0.0` 부분을 `node "빌드한 폴더의 절대 경로/cli.cjs"`로 바꾸세요.

```sh
npx context-duet@7.0.0 preview
npx context-duet@7.0.0 install
```

1. [설치 대상](install.py)과 [훅](relay/scripts/autosave.py)을 검토하세요. **Codex 훅은 샌드박스 밖에서 실행됩니다.** 터미널에서 ContextDuet 훅 5개를 승인하세요.
2. Codex 앱에서 수동 인계도 사용하려면 이어서 MCP 등록을 승인하세요. 동시 작업만 한다면 건너뛰어도 됩니다.
3. `npx context-duet@7.0.0 doctor`로 Codex 훅 5개가 신뢰 상태이고 Claude Code 훅 5개가 등록됐는지 확인하세요. 승인 대기 중이면 `npx context-duet@7.0.0 trust`를 실행하세요.

<details>
<summary>승인할 훅 5개 확인하기</summary>

| 훅 | 역할 |
| --- | --- |
| `UserPromptSubmit` | 연결 명령을 처리하고 상대의 새 발췌를 전달 |
| `PreToolUse` · 편집 | 기존 파일을 읽었는지, 그 뒤 파일이 바뀌었는지 확인 |
| `PreToolUse` · Bash · Windows PowerShell | 셸 쓰기 검사와 격리 실행 처리 |
| `PostToolUse` | 읽기·편집 결과를 기록하고 새 발췌를 전달 |
| `Stop` | 종료 직전 새 결정을 확인하고 최종 답변 발췌를 저장 |

</details>

<details>
<summary>Git에서 소스를 받아 빌드하기</summary>

```sh
git clone --branch test/7.0-portable https://github.com/seongwon030/context-duet.git
cd context-duet
npm ci
npm run build
node cli.cjs preview
```

설치할 파일을 확인한 뒤 같은 폴더에서 `node cli.cjs install`을 실행하세요.

</details>

> 기존 Relay 사용자는 `$relay`와 `/relay` 명령을 그대로 사용할 수 있습니다. 4.2.2 이하에서 업데이트했다면 [필요한 이전 기록을 선택해 가져오고](docs/usage.ko.md#저장-기록-관리) Live를 다시 연결하세요. 백업은 기존 위치에 남습니다.

### 프로젝트 연결

신뢰하는 Git 프로젝트의 원본 폴더에서 커밋이 있는 브랜치를 열고 미커밋 변경과 추적하지 않는 파일을 정리하세요.

> [!IMPORTANT]
> 기본 설정은 자동 저장과 Live 공유를 켭니다. 이후 같은 작업 폴더와 브랜치에서 시작한 대화도 연결됩니다. 대화와 코드 발췌를 상대 모델 제공자가 처리할 수 있습니다. 공유를 새로 켜지 않으려면 아래 명령에 `--no-share`를 추가하세요. 기존 Live 설정은 유지됩니다.

```sh
npx context-duet@7.0.0 setup --parallel
```

현재 계정에 서비스를 시작하고 다음 데스크톱 로그인 때 자동 실행하도록 등록합니다. 원본을 두 앱이 직접 편집하는 [공유 모드](docs/always.ko.md)를 원하면 처음 설정할 때 `--parallel`을 빼세요.

### 병합 전 테스트 등록

작업을 시작하기 전에 원본 폴더에서 프로젝트의 테스트 명령을 등록하세요. 다음은 Python 프로젝트의 예시입니다. 신뢰하는 명령만 등록하세요.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set -- python3 -B -m unittest
```

최종 검사만 등록하면 충돌을 해결한 뒤 전체 변경을 한 번에 검사합니다. 독립 변경을 먼저 반영하려면 기존 기능만 검사하는 명령을 추가하세요.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set-partial -- python3 -B -m unittest tests.test_regression
```

부분 반영 뒤에도 전체 결과에 최종 검사를 실행합니다. 실패 원인이 불분명하면 후보를 보존하고 반영을 보류합니다. `verify off-partial`은 부분 검사만 해제합니다. `verify set`으로 최종 검사를 바꾸면 부분 검사를 다시 등록하세요.

일반 병합은 프로젝트 테스트를 등록하지 않아도 진행될 수 있습니다. **같은 Python 함수에서 겹친 변경**은 두 계산을 독립적으로 합칠 수 있고 등록한 테스트를 통과할 때만 자동으로 반영합니다.

### 두 앱에 작업 맡기기

두 앱에서 **같은 원본 폴더**를 열고 새 대화를 시작하세요. 예를 들어 결제 금액을 계산하는 `billing.py`가 있다면 각 채팅창에 다음과 같이 요청합니다.

| 앱 | 요청 예시 |
| --- | --- |
| Codex | `payable()`에 배송비를 추가해 줘. 할인 전 금액이 5,000 이상이면 무료, 그보다 적으면 350이야. |
| Claude Code | `payable()`에서 회원이면 상품 가격의 12%를 할인하고 쿠폰을 차감해 줘. 배송비에는 할인을 적용하지 마. |

연결 명령을 매번 입력할 필요는 없습니다. 훅이 각 앱에 전용 편집 경로를 알려 줍니다.

![두 작업 폴더의 변경을 합쳐 검사한 뒤 원본에 반영하거나 검토를 위해 보류하는 과정](docs/assets/parallel-ko.svg)

## 실시간 대시보드

`npx context-duet@7.0.0 always menu`가 출력한 비공개 주소를 여세요. macOS에서는 메뉴바에서도 프로젝트를 선택하고 **대시보드 열기**를 누르세요.

- **전달**은 앱에 보낸 자료 묶음 수입니다. **응답 표식**은 앱이 답변에 남긴 선택적 확인 표시 수입니다. 표식이 0건이어도 작업이 끝날 수 있습니다.
- **병합 후보**를 펼치면 두 앱의 변경과 합친 코드를 비교할 수 있습니다. 검증이 끝나 원본에 반영되면 파일에 **원본 반영 완료**가 표시됩니다.
- 반영된 코드는 미커밋 상태입니다. 검토 후 직접 커밋하거나 **원본 되돌리기**를 누르세요. 충돌이 모호하거나 검증이 실패하면 양쪽 작업본을 보존합니다.

한쪽이 검토만 해도 양쪽의 정상 종료와 변경 상태를 확인하면 병합할 수 있습니다. [병합 조건](docs/always.ko.md#작업과-검증)과 [웹 미리보기](docs/overlay.ko.md)를 참고하세요.

## 수동 인계와 MCP

두 앱을 번갈아 쓸 때는 작업에 이름을 붙여 인계하세요. Codex 앱에서 MCP 등록을 건너뛰었다면 `npx context-duet@7.0.0 mcp-install`을 실행하고 새 대화를 여세요.

| 순서 | 채팅창 | 명령 |
| --- | --- | --- |
| 주간 차트 작업 저장 | Codex | `$relay send weekly` |
| 작업을 이어받아 테스트 추가 | Claude Code | `/relay resume weekly` |
| 추가한 테스트와 남은 일 저장 | Claude Code | `/relay send weekly` |
| 최신 인계문 확인 | Codex | `$relay resume weekly` |

![두 앱이 주간 차트 작업과 일요일 테스트를 주고받는 과정](docs/assets/live-ko.svg)

[공식 MCP 레지스트리](https://registry.modelcontextprotocol.io/?q=ContextDuet)에서 제공하는 도구는 `send`, `list`, `resume`입니다. MCP만 사용하려면 Git 작업 폴더에서 `npx -y context-duet@7.0.0 mcp`를 stdio 명령으로 등록하세요. 이 방식은 훅이나 메뉴바를 설치하지 않습니다.

## 공유 폴더의 덮어쓰기 방지

Live의 기본 모드인 **guard**는 한 앱이 파일을 읽은 뒤 다른 앱이 수정하면 이전 버전을 기준으로 한 편집을 차단합니다. 차단되면 최신 파일 전체를 다시 읽고 상대 변경을 유지한 채 필요한 부분만 수정하세요.

![Codex가 파일을 읽은 뒤 Claude Code가 시작일을 월요일로 바꿉니다. ContextDuet이 오래된 편집을 차단하고 Codex가 다시 읽어 월요일 설정을 유지합니다.](docs/assets/guard-ko.gif)

동작을 설명하기 위해 만든 예시입니다. Codex는 단독 `cat 파일경로`, Claude Code는 전체 `Read`로 최신 버전을 확인합니다.

기본 훅은 외부 터미널의 쓰기나 다시 읽은 뒤의 잘못된 편집까지 막지 못합니다. [보호 모드 비교](docs/protection.ko.md)에서 셸 격리와 macOS 전용 쓰기 서비스의 차이를 확인하세요.

## 다른 도구와의 차이

| 관련 프로젝트 | ContextDuet과 어떻게 다른가요? |
| --- | --- |
| [ContextRelay](https://github.com/alber70g/contextrelay#readme) | 로컬 데몬과 MCP를 통해 두 에이전트가 서로 작업을 요청하고 처리 상태를 기록합니다. ContextDuet은 상대 앱이 새 요청을 받거나 도구 실행을 마칠 때 훅으로 대화 발췌를 전달합니다. 대기 중인 앱은 깨우지 않습니다. |
| [OpenAI Codex 플러그인](https://github.com/openai/codex-plugin-cc#readme) | Claude Code 안에서 Codex에 작업을 맡깁니다. ContextDuet에서는 각 앱에 직접 요청하고 상대의 검토 결과를 이어받습니다. |
| [session-handoff](https://github.com/yuzushi-dev/session-handoff#readme) | 새 세션에 인계문이나 대화 기록을 넘깁니다. ContextDuet Live는 두 세션을 유지하며 연결 이후의 발췌를 전달합니다. |
| [CoordKit](https://github.com/angantakpe/coordkit#readme) | 여러 에이전트의 작업을 조율하며 충돌 시 기본은 경고, 차단은 선택입니다. ContextDuet Live는 읽은 뒤 파일이 바뀌면 기본적으로 편집을 차단합니다. |
| [seCall](https://github.com/hang-in/seCall#readme) | 지난 대화를 검색하고 로컬 위키로 정리합니다. ContextDuet은 최근 결정을 상대 대화에 전달하며 seCall 없이도 동작합니다. |

## 다섯 가지 과제와 세 가지 작업 방식

macOS에서 실제 Codex 데스크톱 앱과 Claude Code CLI에 가상 프로젝트 과제 5개를 맡겼습니다. 각 과제의 시작 커밋, 역할별 요청문, 검사 기준을 동일하게 맞췄습니다. 표의 점수는 추가 검사 6개 중 통과한 수입니다.

| 과제 | 공유 폴더 + Git·MD | Git Worktree + MD | ContextDuet 5.3 |
| --- | ---: | ---: | ---: |
| 작업 도중 API 응답 필드 변경 | 6/6 | 3/6 | 6/6 |
| 같은 결제 함수에 할인과 배송비 추가 | 6/6 | 충돌 | 6/6 |
| 실패한 키 생성 방식 피하기 | 6/6 | 6/6 | 6/6 |
| 서버와 화면의 마감 시각 일치 | 6/6 | 4/6 | 6/6 |
| 대기열과 화면 작업 6개 분담 | 6/6 | 6/6 | 6/6 |
| **성공한 과제** | **5/5** | **2/5** | **5/5** |
| 양쪽 응답 완료 시간 중앙값 | 26.5초 | 78.7초 | 30.0초 |

**이번에는 공유 폴더만으로도 다섯 과제를 모두 해결했습니다.** 두 앱의 편집 공간을 분리하면서 원본에 반영하기 전에 함께 검증하고 싶다면 독립 모드가 유용합니다. 예를 들어 마감 과제에서 일반 Worktree는 파일 충돌 없이 병합됐지만, 서버가 접수를 닫은 순간에도 화면에 신청 버튼이 남았습니다.

<details>
<summary>15쌍의 실험 조건과 채점 방법</summary>

각 조건을 한 번씩 실행했습니다. Codex 앱은 새 위임 대화에서 클라이언트, Claude Code CLI는 새 세션에서 서버를 담당했습니다. 일반 Worktree는 같은 문서로 시작했고 중간 커밋이나 문서 동기화는 하지 않았습니다. 충돌로 합쳐지지 않은 코드는 채점하지 않았습니다. 통합 검사와 추가 검사 6개를 통과하고 양쪽 메모가 있어야 성공으로 판정했습니다. 독립 모드는 자동 반영까지 확인했습니다. 마지막 과제의 점수는 기능 검사 결과이고, 대시보드의 진행 상태는 별도로 관찰했습니다. 시간에서 설정·병합·채점은 제외했습니다. 이 결과만으로 일반적인 성공률이나 속도 차이를 단정할 수 없습니다.

</details>

## 명령어

| 실행 위치 | 명령 | 용도 |
| --- | --- | --- |
| 터미널 | `npx context-duet@7.0.0 always status` | 프로젝트 연결 상태 확인 |
| 터미널 | `npx context-duet@7.0.0 always off` | 이 프로젝트의 자동 작업 연결 해제 |
| 터미널 | `npx context-duet@7.0.0 duet booking` | 두 CLI에 한 목표를 맡길 세션 시작 |
| Codex / Claude Code | `$relay live on weekly` / `/relay live on weekly` | [두 대화만 직접 연결](docs/usage.ko.md#두-대화를-직접-지정하기) |
| Codex / Claude Code | `$relay recover --list` / `/relay recover --list` | 중단한 대화 찾기 |

## 기록과 개인정보

ContextDuet은 `~/.relay/`에 기록을 암호화 없이 저장합니다. ContextDuet을 사용한 작업 폴더에서는 **연결하지 않은 대화도 자동 저장**될 수 있습니다. 민감한 내용은 입력하지 마세요.

- [자동 연결과 자동 저장의 차이 · 보관 기간 · 훅 제거](docs/usage.ko.md)
- [덮어쓰기 방지 · 백업 · 프로젝트 스냅샷](docs/protection.ko.md)
- [연결이 안 될 때](docs/usage.ko.md#문제-해결과-훅-제거)

## 업데이트 이력

- **7.0.0** · Windows와 Linux에 협업 기능을 추가하고 운영체제별 격리와 보호 기능을 분리합니다.
- **6.1.0** · 부분 검사와 최종 검사를 분리하고 실패와 무관한 병합 후보를 유지합니다.
- **6.0.0** · 웹 파일 구조 병합, 타입 검사, 독립 변경 우선 반영과 구간별 충돌 해결을 지원합니다.
- **5.3.2** · 전달 건수와 응답 표식을 구분하고 파일 목록과 상세 화면에 병합·복구 결과를 표시합니다.
- **5.3.1** · 독립 모드에서 공유 중인 앱이 종료 직전에 새 결정 문서, API 계약 또는 실패 기록을 받으면 같은 요청을 한 번 더 이어갑니다. 이미 끝난 대화는 깨우지 않습니다.
- **5.3.0** · 독립 작업 폴더 간에 결정과 코드 변경을 공유하고, 지원하는 Python 계산을 테스트 후 합칩니다.

## 라이선스

ContextDuet은 [MIT 라이선스](https://github.com/seongwon030/context-duet/blob/main/LICENSE)로 배포됩니다. 소프트웨어의 전부 또는 상당 부분을 복사하거나 배포할 때는 저작권 표시와 허가 문구를 함께 포함하세요.
