# ContextDuet

[English](README.md) · **한국어** · [설치](#설치) · [동시 작업](#동시-작업) · [비교 실험](#다섯-가지-과제와-세-가지-작업-방식) · [명령어](docs/usage.ko.md) · [MIT](LICENSE)

**같은 Git 프로젝트에서 Codex와 Claude Code에 동시에 일을 맡기세요.** 각 앱에서 평소처럼 대화하면 ContextDuet이 두 앱의 편집 공간을 분리합니다. 작업 중에는 새 결정을 공유하고, 두 앱이 끝나면 변경을 합쳐 검증한 뒤 원본에 반영합니다. macOS에서 사용할 수 있습니다.

![Codex가 배송비를, Claude Code가 할인을 같은 결제 함수에 추가합니다. 대시보드에서 병합 후보와 테스트 통과, 원본 반영 결과를 확인합니다.](docs/assets/dashboard-ko.gif)

*[비교 실험](#다섯-가지-과제와-세-가지-작업-방식)에서 두 앱이 작성한 결제 코드를 실제 5.3.0 대시보드에서 재생한 화면입니다.*

## 설치

같은 macOS 계정에 Git, Python 3.9 이상, npm이 포함된 Node.js, Codex CLI와 Claude Code CLI를 준비하세요. 메뉴바 앱을 빌드하려면 Swift가 포함된 Xcode Command Line Tools도 필요합니다. 두 앱에 먼저 로그인하세요.

1. 터미널에서 설치할 내용을 미리 보고 [설치 프로그램](install.py)과 [훅 코드](relay/scripts/autosave.py)를 확인한 뒤 설치하세요.

   ```sh
   npx context-duet@5.3.1 preview
   npx context-duet@5.3.1 install
   ```

2. 첫 번째 질문에서 Codex 훅 5개와 설치 경로를 확인하고 승인하세요. **훅은 Codex 샌드박스 밖에서 실행됩니다.** 두 번째 질문은 [데스크톱 수동 인계](#수동-인계)에 쓰는 MCP 등록 여부입니다. 필요할 때만 승인하세요.
3. 아래 명령으로 Codex 훅 5개가 신뢰 상태인지, Claude Code 훅 5개가 등록됐는지 확인하세요. 나중에 승인하려면 `npx context-duet@5.3.1 trust`를 실행하거나 Codex의 `/hooks`에서 ContextDuet 항목을 검토하세요.

   ```sh
   npx context-duet@5.3.1 doctor
   ```

<details>
<summary>승인할 훅 5개 확인하기</summary>

| 훅 | 역할 |
| --- | --- |
| `UserPromptSubmit` | 연결 명령을 처리하고 상대의 새 발췌를 전달 |
| `PreToolUse` · 편집 | 기존 파일을 읽었는지, 그 뒤 파일이 바뀌었는지 확인 |
| `PreToolUse` · `^Bash$` | 셸 쓰기 검사와 격리 실행 처리 |
| `PostToolUse` | 읽기·편집 결과를 기록하고 새 발췌를 전달 |
| `Stop` | 완료된 답변의 발췌를 저장 |

</details>

<details>
<summary>npm 없이 Git으로 설치하기</summary>

```sh
git clone https://github.com/seongwon030/context-duet.git
cd context-duet
python3 install.py preview
```

설치할 파일을 확인한 뒤 같은 폴더에서 `python3 install.py install`을 실행하세요.

</details>

> 기존 Relay 사용자는 `$relay`와 `/relay` 명령을 그대로 사용할 수 있습니다. 4.2.2 이하에서 업데이트했다면 [필요한 이전 기록을 선택해 가져오고](docs/usage.ko.md#저장-기록-관리) Live를 다시 연결하세요. 백업은 기존 위치에 남습니다.

## 동시 작업

신뢰하는 Git 프로젝트에서 **미커밋 변경이 없는 브랜치**를 열고 원본 폴더 최상위에서 한 번 실행하세요. macOS 로그인 항목과 메뉴바 앱이 설치됩니다.

> [!IMPORTANT]
> 등록한 작업 폴더와 브랜치에서 앞으로 여는 대화도 자동 저장과 공유 대상이 됩니다. 요청·답변 일부와 코드 변경 발췌가 상대 모델 제공자에게 전달될 수 있습니다. 새 공유를 켜지 않으려면 아래 명령에 `--no-share`를 붙이세요. 기존 Live 설정은 유지됩니다.

```sh
npx context-duet@5.3.1 setup --parallel
```

**프로젝트 테스트**를 사용하려면 두 앱에 작업을 맡기기 전에 원본 폴더에서 검증 명령을 등록하세요. 다음은 Python unittest를 쓰는 예시입니다. 신뢰하는 명령만 등록하세요.

```sh
python3 -I -S -B ~/.codex/skills/relay/scripts/relay.py verify set -- python3 -B -m unittest
```

두 앱에서 **같은 원본 폴더**를 열고 새 대화를 시작하세요. 훅이 각 앱에 전용 작업 경로를 알려 줍니다. 예를 들어 `payable()` 결제 함수가 있는 프로젝트에서 다음처럼 나눠 맡길 수 있습니다.

| 채팅창 | 요청 예시 |
| --- | --- |
| Codex | `billing.py`에 배송비 계산을 추가해 줘. 무료 배송 기준은 할인 전 가격이야. |
| Claude Code | `billing.py`의 `payable()`에서 회원 할인과 쿠폰을 상품 금액에만 적용해 줘. |

![두 작업 폴더가 결정을 공유하고 병합 후보를 검증합니다. 통과하면 원본에 반영하고 충돌하거나 검증에 실패하면 양쪽 작업본을 보존합니다.](docs/assets/parallel-ko.svg)

- **작업 중**에는 메뉴바에서 담당 앱별 변경 파일과 코드 차이, 최근 활동을 확인하세요. 각 앱은 다음 입력이나 도구 실행 직후에 새 정보를 받습니다. 전달과 응답의 확인 표시는 구분되며, 실제 코드 반영 여부는 변경 내역에서 확인하세요. 대기 중인 앱을 자동으로 깨우지는 않습니다.
- **종료 직전**에 아직 받지 못한 결정 문서, API 계약, 실패 기록이 있으면 해당 앱에 한 번 더 작업을 요청합니다. 이미 전달한 내용은 확인 표시가 없어도 다시 보내지 않습니다.
- **양쪽 편집이 끝나면** 합친 변경을 검증합니다. 일반 병합은 등록된 프로젝트 테스트가 없어도 진행될 수 있습니다. 같은 Python 함수에서 겹친 변경은 할인된 가격에 원가 기준 배송비를 더하는 것처럼 독립된 계산을 구분할 수 있고, 등록한 테스트가 통과할 때만 자동으로 합칩니다.
- **병합에 성공하면** 원본에 미커밋 변경으로 남습니다. 확인 후 직접 커밋하거나 대시보드에서 되돌리세요. 충돌이 모호하거나 검증에 실패하면 양쪽 작업본을 보존하고 검토를 기다립니다.

등록 상태는 `npx context-duet@5.3.1 always status`로 확인하고, 연결은 `npx context-duet@5.3.1 always off`로 해제합니다. [상대 코드 조회와 메뉴바 관리](docs/always.ko.md) · [충돌 검토와 복구](docs/duet.ko.md)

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

## 다른 작업 방식

| 하고 싶은 일 | 시작 방법 |
| --- | --- |
| 개발 중인 웹에서 담당자 확인 | [웹 오버레이](docs/overlay.ko.md)를 Chromium 확장 또는 React용 Vite·Next.js 연동으로 설정하세요. 원본, 각 작업본, 병합 결과를 전환할 수 있습니다. |
| 하나의 목표를 두 CLI에 분담 | `npx context-duet@5.3.1 duet booking`을 실행하고 터미널에 표시된 비공개 로컬 주소를 여세요. [직접 작업과 자동 실행](docs/duet.ko.md) |
| 같은 원본 폴더에서 편집 | 새 프로젝트에서 `--parallel` 없이 `setup`을 실행하세요. [공유 모드](docs/always.ko.md)에서는 원본을 직접 수정합니다. |
| 기존 대화 사이에 맥락 공유 | [이름으로 두 대화를 연결](docs/usage.ko.md#두-대화를-직접-지정하기)하세요. 같은 작업 폴더와 브랜치의 이후 대화도 연결하려면 Codex에 `$relay live auto on` 또는 Claude Code에 `/relay live auto on`을 입력하세요. |

## 수동 인계

MCP 등록 후 Codex 앱을 평소처럼 열고 `$relay send weekly`를 입력하세요. Claude Code에서 `/relay resume weekly`로 이어받고 `/relay send weekly`로 돌려줍니다. Codex에서 `$relay resume weekly`로 최신 판을 확인하세요. 등록을 건너뛰었다면 `npx context-duet@5.3.1 mcp-install`을 실행한 뒤 새 대화를 여세요.

**MCP만 연결하려면** Git 작업 폴더에서 `npx -y context-duet@5.3.1 mcp`를 stdio 명령으로 사용하세요. [공식 MCP 레지스트리의 ContextDuet](https://registry.modelcontextprotocol.io/?q=ContextDuet)은 수동 인계 도구 세 개를 제공합니다. 이 방식은 훅이나 메뉴바를 설치하지 않습니다.

![Codex와 Claude Code가 주간 차트 작업과 빠진 일요일 테스트를 주고받습니다.](docs/assets/live-ko.svg)

### 채팅 명령어

Codex에서는 `$relay`, Claude Code에서는 `/relay` 뒤에 다음 명령을 한 줄씩 입력하세요.

| 하고 싶은 일 | 명령 |
| --- | --- |
| 자동 연결 확인 | `live auto status` |
| 프로젝트 자동 연결 끄기 | `live auto off` |
| 결정과 남은 작업을 이름으로 저장 | `send weekly` |
| 저장한 인계문 읽기 | `resume weekly` |
| 중단된 대화 찾기 | `recover --list` |

`resume`과 `recover`는 작업 맥락을 불러옵니다. 파일을 이전 버전으로 되돌리려면 [파일 백업과 복구](docs/protection.ko.md#파일-백업과-복구)를 사용하세요.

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

## 기록과 개인정보

ContextDuet은 `~/.relay/`에 기록을 암호화 없이 저장합니다. ContextDuet을 사용한 작업 폴더에서는 **연결하지 않은 대화도 자동 저장**될 수 있습니다. 민감한 내용은 입력하지 마세요.

- [자동 연결과 자동 저장의 차이 · 보관 기간 · 훅 제거](docs/usage.ko.md)
- [덮어쓰기 방지 · 백업 · 프로젝트 스냅샷](docs/protection.ko.md)
- [연결이 안 될 때](docs/usage.ko.md#문제-해결과-훅-제거)

## 라이선스

ContextDuet은 [MIT 라이선스](https://github.com/seongwon030/context-duet/blob/main/LICENSE)로 배포됩니다. 소프트웨어의 전부 또는 상당 부분을 복사하거나 배포할 때는 저작권 표시와 허가 문구를 함께 포함하세요.
