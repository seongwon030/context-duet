<h1 align="center">
  <a href="https://contextduet.pages.dev/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="site/assets/wordmark-dark.svg">
      <img src="site/assets/wordmark-light.svg" width="330" alt="ContextDuet">
    </picture>
  </a>
</h1>

**Codex와 Claude Code에 각자 일을 맡기세요. 검사와 병합은 ContextDuet이 처리합니다.**

두 앱은 같은 프로젝트를 서로 다른 Git 작업 폴더에서 편집합니다. ContextDuet이 작업 중 바뀐 결정과 코드 일부를 두 앱에 전달하고, 두 작업이 끝나면 등록한 검사를 실행해 통과한 변경을 합칩니다.

**한국어** · [English](README.en.md) · [홈페이지](https://contextduet.pages.dev/) · [사용 가이드](docs/always.ko.md)

[![npm](https://img.shields.io/npm/v/context-duet?color=cb3837)](https://www.npmjs.com/package/context-duet) ![macOS, Windows, Linux](https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-252931) [![MCP Registry](https://img.shields.io/badge/MCP-Registry-5a67d8)](https://registry.modelcontextprotocol.io/?q=ContextDuet) [![MIT License](https://img.shields.io/badge/license-MIT-16856a)](LICENSE)

[30초 데모 보기](https://contextduet.pages.dev/media/duet-ko.mp4) · [Orca 등 다른 도구와의 차이](https://contextduet.pages.dev/#tools)

## 설치

Git, Python 3.9 이상, Node.js와 npm이 필요합니다. 두 앱에 로그인하세요. macOS 메뉴바에는 Xcode Command Line Tools도 필요합니다.

```sh
npx context-duet@8.1.1 preview
npx context-duet@8.1.1 install
npx context-duet@8.1.1 doctor
```

Codex 훅은 샌드박스 밖에서 실행됩니다. [훅 5개](docs/reference.ko.md#설치)를 검토한 뒤 승인하세요. `doctor`에서 Codex와 Claude Code가 모두 **5/5**인지 확인하세요.

**프로젝트 연결**은 작업할 브랜치에서 한 번만 설정하세요. 원본 폴더에 커밋이 하나 이상 있고 `git status`에 변경 사항이 없는지 먼저 확인하세요. 웹 프로젝트라면 원본에 개발 의존성도 설치하세요.

> 기본 설정은 대화를 `~/.relay/`에 암호화 없이 자동 저장하고, 대화와 코드 일부를 상대 모델에 전달합니다. 공유를 새로 켜지 않으려면 `--no-share`를 추가하세요. [저장 및 공유 범위](docs/usage.ko.md#개인정보와-한계)

```sh
npx context-duet@8.1.1 setup --parallel
```

**선택 사항** · [프로젝트 단위 병합](docs/always.ko.md#프로젝트-단위-병합)을 켜면 충돌 해결과 오류 수정을 시도하고 다시 검사합니다. Live 공유를 켜고 검사 명령을 미리 등록하세요. 코드와 요구사항 일부를 Codex에 보내며 작업당 최대 4회 추가 호출로 비용이 발생할 수 있습니다.

## 두 앱에서 작업하기

두 앱에서 **같은 원본 폴더와 브랜치**를 열고 새 대화에 각각 요청하세요. 매번 연결 명령을 입력할 필요는 없습니다.

`npx context-duet@8.1.1 always menu`로 대시보드 주소를 확인하세요. 판단이 어려운 충돌은 양쪽 변경을 보존하고 대시보드에 표시합니다. 최종 변경은 직접 검토하고 커밋하세요.

[같은 변수 충돌 해결](docs/always.ko.md#같은-변수) · [웹 미리보기](docs/overlay.ko.md) · [수동 인계와 MCP](docs/reference.ko.md#수동-인계와-mcp) · [충돌 해결과 복구](docs/duet.ko.md) · [ContextRelay 등과 비교](docs/reference.ko.md#다른-도구와의-차이) · [문제 해결](docs/usage.ko.md#문제-해결과-훅-제거)
