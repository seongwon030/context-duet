"""Shared, local checks for credentials and personal data. Never return matched text."""
import re

SENSITIVE = re.compile(
    r"""(?ix)
    \b(?:bearer|basic)\s+[a-z0-9._+/=-]{8,}
    |-----BEGIN[ A-Z]*PRIVATE[ ]KEY
    |(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{12,}
    |://[^/\s]+:[^/\s]+@
    |(?:password|passwd|secret|api[_\ -]?key|access[_-]?key|private[_-]?key|
       authorization|cookie|token|\bpwd|_pass|\bpass)["']?\s*[:=]\s*\S
    |(?:^|\s)(?:--(?:password|passwd|secret|token|api-key|user)|-u|-p)(?:\s+|=)\S+
    |(?<![\w.+-])[\w.+-]{1,128}@[\w.-]{1,253}\.\w+
    |비밀번호|비번|비밀키|인증번호|암호는
    |(?<!\d)(?:\d[- ]?){10,}(?!\d)
    """
)

# Conversation fragments may contain pasted environment blocks, instructions or
# opaque identifiers. These alone are common in source files and test commands.
# Only exempt unmistakable uses of the lowercase shell command. Never
# consume a suffix here: the rest of the prompt still needs to be scanned.
PWD_FIELD = (
    r"\b(?!pwd[ \t]+(?:"
    r"(?:한[ \t]*번[ \t]+)?실행(?:하고|해줘|해주세요|하세요|해)?[.!?,]?(?=\s|$)"
    r"|&&[ \t]|-[LP](?=[ \t]*(?:&&|$))))"
    r"(?!(?<=run )pwd[ \t]+first[.!]?(?=\s|$))(?i:pwd)\s+"
)
EXCERPT = re.compile(
    r"(?m)(?:^\s*(?:export\s+)?[A-Z_][A-Z_0-9]{1,}\s*=|"
    rf"{PWD_FIELD}|"
    r"(?i:\b(?:password|passwd|secret|token|api[_ -]?key)\s+|"
    r"[a-z0-9_+/=-]{36,}|<(?:environment_context|system-reminder|instructions)>|BEGIN [^\n]*KEY))"
)


def sensitive(text):
    return bool(SENSITIVE.search(text))


def check_command(argv):
    if not argv or not all(isinstance(x, str) and "\x00" not in x for x in argv):
        raise ValueError("검증 명령을 확인하세요.")
    if sensitive(" ".join(argv)) or any(EXCERPT.search(part) for part in argv[1:]):
        raise ValueError("민감정보로 보이는 명령 인자는 저장하거나 실행할 수 없습니다.")
