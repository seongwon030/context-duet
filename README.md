<h1 align="center">
  <a href="https://seongwon030.github.io/context-duet/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark-dark.svg">
      <img src="site/assets/wordmark-light.svg" width="330" alt="ContextDuet">
    </picture>
  </a>
</h1>

**Codex와 Claude Code에 각자 일을 맡기세요. 두 작업은 ContextDuet이 합칩니다.**

평소 쓰던 두 앱에서 같은 프로젝트를 열면 각자 별도 Git 작업 폴더에서 편집합니다. 작업 중에는 결정과 코드 일부를 공유하고, 두 앱이 일을 마치면 검사를 통과한 변경을 원본에 자동으로 반영합니다.

**한국어** · [English](README.en.md) · [홈페이지](https://seongwon030.github.io/context-duet/) · [사용 가이드](docs/always.ko.md)

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet) ![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931) [![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet) [![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

[![Codex와 Claude Code가 배송과 쿠폰 조건을 공유하고 같은 파일의 두 변경을 병합하는 과정](site/assets/demo-ko.gif)](https://seongwon030.github.io/context-duet/media/duet-ko.mp4)

**[▶ 30초 데모 보기](https://seongwon030.github.io/context-duet/media/duet-ko.mp4)** · 7.0.2 실행 사례를 재구성한 무음 영상입니다.

## Orca와 어떻게 다른가요?

같은 결제 화면을 두 방식으로 개발했습니다. **재실험에서 양쪽 모두 파일 3개의 충돌을 해결하고 검사 54개를 통과했습니다.** 차이는 누가 병합을 맡았는지입니다.

| 도구 | 작업 환경 | 이번 실험에서 병합한 방식 |
| --- | --- | --- |
| [Orca](https://orca.dev/docs) | 한 IDE에서 여러 에이전트의 변경을 비교 | Codex에 Claude의 변경을 가져와 합치도록 요청했습니다. |
| **ContextDuet** | 기존 두 앱을 훅으로 연결 | 병합 서비스가 JSON과 CSS를 합쳤습니다. 같은 함수의 계산 충돌은 Codex가 해결하고 별도 호출로 검토했습니다. |

[프로젝트 단위 병합](docs/always.ko.md#프로젝트-단위-병합)을 켜고 최종 검사를 등록하면, 검사 실패 시 최대 두 번 수정을 시도하고 다시 검사합니다. 요구사항이 모호하면 양쪽 변경을 보존하고 검토를 요청합니다. [실험 조건과 첫 실행 결과](https://seongwon030.github.io/context-duet/#comparison)

## 설치

Git, Python 3.9 이상, Node.js와 npm이 필요합니다. 두 앱에 로그인하세요. macOS 메뉴바에는 Xcode Command Line Tools도 필요합니다.

```sh
npx context-duet@8.1.0 preview
npx context-duet@8.1.0 install
npx context-duet@8.1.0 doctor
```

Codex 훅은 샌드박스 밖에서 실행됩니다. [훅 5개](docs/reference.ko.md#설치)를 검토한 뒤 승인하세요. `doctor`에서 Codex와 Claude Code가 모두 **5/5**인지 확인하세요.

**프로젝트 연결**은 작업할 브랜치에서 한 번만 설정하세요. 원본 폴더에 커밋이 하나 이상 있고 `git status`에 변경 사항이 없는지 먼저 확인하세요. 웹 프로젝트라면 원본에 개발 의존성도 설치하세요.

> 기본 설정은 대화를 `~/.relay/`에 암호화 없이 자동 저장하고, 대화와 코드 일부를 상대 모델에 전달합니다. 공유를 새로 켜지 않으려면 `--no-share`를 추가하세요. [저장 및 공유 범위](docs/usage.ko.md#개인정보와-한계)

```sh
npx context-duet@8.1.0 setup --parallel
```

**선택 사항** · 여러 파일의 충돌을 함께 처리하려면 작업 시작 전에 아래 두 명령을 실행하세요. `node verify.mjs`는 프로젝트의 실제 검사 명령으로 바꾸세요. 관련 코드와 요구사항 일부가 Codex에 전송되며 작업당 최대 4회 추가 호출로 비용이 발생할 수 있습니다.

```sh
npx context-duet@8.1.0 verify set -- node verify.mjs
npx context-duet@8.1.0 verify project-on
```

## 두 앱에서 작업하기

두 앱에서 **같은 원본 폴더와 브랜치**를 열고 새 대화에 각각 요청하세요. 매번 연결 명령을 입력할 필요는 없습니다.

| 앱 | 요청 예시 |
| --- | --- |
| Codex | 결제 화면에 배송비와 최종 금액을 표시해 줘. |
| Claude Code | 주문 API에 회원 할인을 적용하고 응답 필드를 `NOTES.md`에 적어 줘. |

예를 들어 Claude Code가 `NOTES.md`에 새 필드명 `amountKRW`를 적으면, Codex는 다음 입력이나 도구 실행 직후에 그 내용을 받아 화면에 반영할 수 있습니다.

`npx context-duet@8.1.0 always menu`가 알려주는 주소에서 진행 상황을 확인하고 충돌을 해결하세요. 프로젝트 테스트는 [미리 등록](docs/reference.ko.md#병합-전-테스트-등록)한 경우에만 실행됩니다. 병합 결과는 직접 검토하고 커밋하세요.

[같은 변수 충돌 해결](docs/always.ko.md#같은-변수) · [웹 미리보기](docs/overlay.ko.md) · [수동 인계와 MCP](docs/reference.ko.md#수동-인계와-mcp) · [충돌 해결과 복구](docs/duet.ko.md) · [ContextRelay 등과 비교](docs/reference.ko.md#다른-도구와의-차이) · [문제 해결](docs/usage.ko.md#문제-해결과-훅-제거)
