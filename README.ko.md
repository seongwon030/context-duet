# ContextDuet

[![MIT 라이선스](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/seongwon030/context-duet/blob/main/LICENSE)

[English](README.md) · **한국어** · [설치](#설치) · [첫 연결](#첫-연결) · [명령어](docs/usage.ko.md) · [파일 보호](docs/protection.ko.md)

**Codex에서 구현하고, Claude Code에서 검토하고, 다시 Codex에서 이어가세요.** ContextDuet은 같은 Git 작업 폴더에서 두 앱이 최근 대화의 일부를 주고받도록 연결하는 로컬 플러그인입니다.

![Codex가 월요일 시작 규칙을 공유하고 Claude Code가 빠진 일요일 테스트를 짚으면 Codex가 테스트를 추가합니다.](docs/assets/live-ko.svg)

## 다른 도구와의 차이

**ContextDuet은 두 대화를 열어 두고 같은 작업을 번갈아 진행할 때 유용합니다.** Live로 연결하면 별도 서버 없이 새 요청과 답변의 발췌를 양방향으로 공유합니다.

| 관련 프로젝트 | ContextDuet과 어떻게 다른가요? |
| --- | --- |
| [ContextRelay](https://github.com/alber70g/contextrelay#readme) | 로컬 데몬과 MCP를 통해 두 에이전트가 서로 작업을 요청하고 처리 상태를 기록합니다. ContextDuet은 상대 앱이 새 요청을 받거나 도구 실행을 마칠 때 훅으로 대화 발췌를 전달합니다. 대기 중인 앱은 깨우지 않습니다. |
| [OpenAI Codex 플러그인](https://github.com/openai/codex-plugin-cc#readme) | Claude Code 안에서 Codex에 작업을 맡깁니다. ContextDuet에서는 각 앱에 직접 요청하고 상대의 검토 결과를 이어받습니다. |
| [session-handoff](https://github.com/yuzushi-dev/session-handoff#readme) | 새 세션에 인계문이나 대화 기록을 넘깁니다. ContextDuet Live는 두 세션을 유지하며 연결 이후의 발췌를 전달합니다. |
| [CoordKit](https://github.com/angantakpe/coordkit#readme) | 여러 에이전트의 작업을 조율하며 충돌 시 기본은 경고, 차단은 선택입니다. ContextDuet Live는 읽은 뒤 파일이 바뀌면 기본적으로 편집을 차단합니다. |
| [seCall](https://github.com/hang-in/seCall#readme) | 지난 대화를 검색하고 로컬 위키로 정리합니다. ContextDuet은 최근 결정을 상대 대화에 전달하며 seCall 없이도 동작합니다. |

한 달 전 **왜 월요일을 선택했는지** 찾을 때는 seCall을, **방금 정한 월요일 기준으로 다른 앱에 테스트를 맡길 때**는 ContextDuet을 쓸 수 있습니다.

## 설치

> 기존 Relay 사용자는 `$relay`와 `/relay` 명령을 그대로 사용할 수 있습니다. 4.2.2 이하에서 업데이트했다면 [필요한 이전 기록을 선택해 가져오고](docs/usage.ko.md#저장-기록-관리) Live를 다시 연결하세요. 백업은 기존 위치에 남습니다.

같은 macOS 사용자 계정에 Git, Python 3.9 이상, Codex CLI와 Claude Code CLI가 필요합니다.

**1. 터미널에서 설치 내용을 확인하세요.** 두 앱에 먼저 로그인하세요. 미리보기는 설정을 쓰지 않습니다. 설치할 때 `~/.codex/hooks.json`과 `~/.claude/settings.json`이 없으면 자동으로 만들고, 기존 설정은 유지합니다.

```sh
npx context-duet@4.3.0 preview
```

**2. [설치 프로그램](install.py)과 [훅 코드](relay/scripts/autosave.py)를 확인한 뒤 설치하세요.**

```sh
npx context-duet@4.3.0 install
```

**MCP만 연결하려면** Git 작업 폴더를 시작 경로로 지정하고 `npx -y context-duet@4.3.0 mcp`를 stdio 명령으로 사용하세요. [공식 MCP 레지스트리](https://registry.modelcontextprotocol.io/?q=ContextDuet)에서 `ContextDuet`으로 검색하면 `io.github.seongwon030/contextduet`을 찾을 수 있습니다. Codex에서 수동 인계 도구 3개를 제공하며 스킬이나 훅을 설치하지 않습니다. 전체 설치에서 MCP를 등록했다면 이 단계는 건너뛰세요.

<details>
<summary>npm 없이 Git으로 설치하기</summary>

```sh
git clone https://github.com/seongwon030/context-duet.git
cd context-duet
python3 install.py preview
```

설치할 파일을 확인한 뒤 같은 폴더에서 `python3 install.py install`을 실행하세요.

</details>

**3. 설치 화면에서 Codex 훅을 한 번에 검토하세요.** 아래 5개와 설치 경로가 맞으면 `y`를 입력하세요. 이 훅은 Codex 샌드박스 밖에서 실행됩니다. 기본값은 거절이며 다른 훅의 승인 상태는 유지됩니다.

**4. Codex 앱에서 인계하려면** 두 번째 질문에서 `y`를 입력하세요. 로컬 `contextduet` MCP가 한 번 등록됩니다. 설치를 마치고 같은 Git 작업 폴더에서 두 앱의 새 대화를 여세요. 건너뛰었다면 `npx context-duet@4.3.0 mcp-install`로 등록할 수 있습니다.

나중에 승인하려면 `npx context-duet@4.3.0 trust`를 실행하세요. 설치 상태는 `npx context-duet@4.3.0 doctor`로 확인할 수 있습니다. 자동 확인을 지원하지 않는 Codex에서는 `/hooks`를 열고 이 설치본의 `relay/scripts/autosave.py` 항목만 승인하세요.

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

## 첫 연결

두 앱에서 **작업할 프로젝트의 같은 폴더와 브랜치**를 여세요. 자동 연결은 기본으로 꺼져 있습니다.

> [!IMPORTANT]
> 자동 연결을 켜면 다음 대화도 공유 대상이 됩니다. 발췌는 상대 AI 서비스의 입력에 포함됩니다. 특정 대화 두 개만 공유하려면 [이름으로 연결](docs/usage.ko.md#두-대화를-직접-지정하기)하세요.

**한쪽 채팅창에 한 번만** 입력하세요. Codex에서는 아래 명령을, Claude Code에서는 `/relay live auto on`을 사용합니다.

```text
$relay live auto on
```

자동 연결이 켜졌다는 응답을 확인한 뒤 한쪽의 작업이 끝날 때마다 앱을 바꿔 보세요.

| 순서 | 채팅창 | 입력 예시 |
| --- | --- | --- |
| 1 | Codex | 주간 차트를 추가해줘. 한 주는 월요일부터 시작하고 저장 형식은 유지해줘. |
| 2 | Claude Code | 방금 만든 차트를 검토해줘. 주가 바뀌는 시점에 빠진 테스트가 있어? |
| 3 | Codex | 검토에서 빠졌다고 한 테스트를 추가해줘. |

상대 앱은 다음 요청을 받거나 도구 실행을 마칠 때 새 발췌를 받습니다. 대기 중인 앱이 저절로 실행되지는 않습니다.

브랜치마다 앱별로 대화 하나씩 연결합니다. 이전 대화가 작업 중이면 교체를 보류합니다. 작업이 끝나고 다음 요청을 보내면 다시 연결을 시도합니다.

## 자주 쓰는 명령

**수동 인계** · MCP 등록 후 평소처럼 Codex 앱을 열고 `$relay send weekly`를 입력하세요. Claude Code에서 `/relay resume weekly`로 이어받고 `/relay send weekly`로 돌려주세요. Codex 앱에서 `$relay resume weekly`로 최신 판을 읽습니다.

채팅창에 한 줄씩 입력하세요. Codex에서는 `$relay`, Claude Code에서는 `/relay` 뒤에 아래 명령을 붙입니다. 예를 들어 Codex에서 `$relay send weekly`로 저장하고 Claude Code에서 `/relay resume weekly`로 이어받을 수 있습니다.

| 하고 싶은 일 | 명령 |
| --- | --- |
| 자동 연결 확인 | `live auto status` |
| 프로젝트 자동 연결 끄기 | `live auto off` |
| 결정과 남은 작업을 이름으로 저장 | `send weekly` |
| 저장한 인계문 읽기 | `resume weekly` |
| 중단된 대화 찾기 | `recover --list` |

`resume`과 `recover`는 작업 맥락을 불러옵니다. 파일을 이전 버전으로 되돌리려면 [파일 백업과 복구](docs/protection.ko.md#파일-백업과-복구)를 사용하세요.

## 두 앱이 같은 파일을 수정할 때

Live의 기본 모드인 **guard**는 한 앱이 파일을 읽은 뒤 다른 앱이 수정하면 이전 버전을 기준으로 한 편집을 차단합니다. 차단되면 최신 파일 전체를 다시 읽고 상대 변경을 유지한 채 필요한 부분만 수정하세요.

![Codex가 파일을 읽은 뒤 Claude Code가 시작일을 월요일로 바꿉니다. ContextDuet이 오래된 편집을 차단하고 Codex가 다시 읽어 월요일 설정을 유지합니다.](docs/assets/guard-ko.gif)

동작을 설명하기 위해 만든 예시입니다. Codex는 단독 `cat 파일경로`, Claude Code는 전체 `Read`로 최신 버전을 확인합니다.

기본 훅은 외부 터미널의 쓰기나 다시 읽은 뒤의 잘못된 편집까지 막지 못합니다. [보호 모드 비교](docs/protection.ko.md)에서 셸 격리와 macOS 전용 쓰기 서비스의 차이를 확인하세요.

## 기록과 개인정보

ContextDuet은 `~/.relay/`에 기록을 암호화 없이 저장합니다. ContextDuet을 사용한 작업 폴더에서는 **연결하지 않은 대화도 자동 저장**될 수 있습니다. 민감한 내용은 입력하지 마세요.

- [자동 연결과 자동 저장의 차이 · 보관 기간 · 훅 제거](docs/usage.ko.md)
- [덮어쓰기 방지 · 백업 · 프로젝트 스냅샷](docs/protection.ko.md)
- [연결이 안 될 때](docs/usage.ko.md#문제-해결과-훅-제거)

## 라이선스

ContextDuet은 [MIT 라이선스](https://github.com/seongwon030/context-duet/blob/main/LICENSE)로 배포됩니다. 소프트웨어의 전부 또는 상당 부분을 복사하거나 배포할 때는 저작권 표시와 허가 문구를 함께 포함하세요.
