"""Extract common literal write targets without shell evaluation."""
from pathlib import Path
import re
import shlex

import script_targets
from script_targets import Unresolved


class UnsafeInvocation(Unresolved):
    """A dynamic script embedded in a compound command."""


# Keep quoted operators as arguments. shlex alone loses that distinction.
TOKEN = re.compile(r"""(?P<space>[ \t\r]+)|(?P<op>\d*>&\d+|&>>?|\d*(?:>\||>>?|<<<|<<-?|<)|[;&|()\n])|(?P<word>(?:[^\\\s"';&|()<>]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+)""")
DYNAMIC = re.compile(r"[$`*?\[{}]|^~|^:\(")


def _operands(args, values=()):
    paths = []
    it = iter(args)
    for arg in it:
        if arg == "--":
            return paths + list(it)
        if arg in values:
            next(it, None)
        elif not arg.startswith("-") or arg == "-":
            paths.append(arg)
    return paths


def _command(words, cwd, depth, root, stdin, isolate):
    while words and (words[0] in ("command", "builtin", "sudo", "env", "exec", "if", "then", "else", "do", "!")
                     or re.match(r"^[A-Za-z_]\w*=", words[0])):
        words = words[1:]
    if not words:
        return []
    tool = Path(words[0]).name
    args = words[1:]
    if tool in ("sh", "bash", "zsh", "dash") and args and re.fullmatch("-[a-z]*c", args[0]):
        if depth or len(args) < 2:
            raise Unresolved
        return parse(args[1], cwd, depth+1, root, isolate)
    if tool in ("tee", "rm", "unlink", "touch", "truncate"):
        return _operands(args, ("-s", "--size", "-r", "--reference", "-t", "-d") if tool in ("touch","truncate") else ())
    if tool in ("cp", "mv"):
        paths = _operands(args)
        if len(paths) < 2 or any(a.startswith(("-t", "--target-directory")) for a in args):
            raise Unresolved
        sources, dest = paths[:-1], paths[-1]
        output = [dest]
        if (cwd / dest).is_dir():
            output = [str(Path(dest)/Path(src).name) for src in sources]
        return (sources if tool == "mv" else []) + output
    if tool == "sed" and any(re.match(r"^-\w*i|^--in-place", a) for a in args):
        paths = _operands(args, ("-e", "-f", "--expression", "--file"))
        if paths[:1] == [""]:
            paths.pop(0)
        if not any(a.startswith(("-e", "-f", "--expression", "--file")) for a in args):
            paths = paths[1:]
        if not paths:
            raise Unresolved
        for arg in args:
            if arg.startswith("-i") and len(arg) > 2:
                paths += [p + arg[2:] for p in paths]
                break
            if arg.startswith("--in-place="):
                paths += [p + arg.partition("=")[2] for p in paths]
                break
        return paths
    if tool == "git" and args:
        while args[:1] == ["-c"]:
            args = args[2:]
        if not args:
            return []
        if args[0] in ("checkout", "restore", "rm") and any(
                p.startswith((":", "--pathspec-from-file")) or DYNAMIC.search(p) for p in args[1:]):
            raise Unresolved
        if args[0] in ("restore", "checkout"):
            if "--" in args:
                paths = args[args.index("--")+1:]
            elif args[0] == "restore":
                paths = _operands(args[1:], ("-s", "--source"))
            else:
                paths = [p for p in _operands(args[1:]) if (cwd / p).exists()]
            if args[0] == "restore" and (not paths or any(a.startswith("--pathspec-from-file") for a in args)):
                raise Unresolved
            return paths
        if args[0] == "rm":
            return _operands(args[1:])
        if "-C" in args and set(args) & {"restore", "checkout", "rm"}:
            raise Unresolved
    return script_targets.inspect(tool, args, cwd, root, stdin, isolate)


def parse(command, cwd, depth=0, root=None, isolate=True):
    """Return direct shell operands and statically visible script targets."""
    if not command:
        return []
    cwd = Path(cwd)
    root = root or cwd
    words, paths = [], []
    redirect = ""
    heredocs = []
    changed_dir = False
    compound = False
    segments = 0
    pos = 0
    command = command.replace("\\\n", "") + "\n"
    while pos < len(command):
        token = TOKEN.match(command, pos)
        if not token:
            raise Unresolved
        pos = token.end()
        raw = token.group()
        if token.lastgroup == "space":
            continue
        if token.lastgroup == "op":
            if raw not in ("\n", "<<", "<<-"):
                compound = True
            if ">&" in raw:
                continue
            if ">" in raw or "<" in raw:
                redirect = raw.lstrip("0123456789")
                continue
            if redirect:
                raise Unresolved
            if words and words[0] in ("cd", "pushd", "popd"):
                changed_dir = True
            stdin = None
            if heredocs and raw != "\n" and words and (
                    script_targets.PYTHON.fullmatch(Path(words[0]).name) or Path(words[0]).name in script_targets.NODE):
                raise Unresolved
            if raw == "\n" and heredocs:
                for delim, strip in heredocs:
                    body = []
                    while pos < len(command):
                        end = command.index("\n", pos)
                        line = command[pos:end]
                        pos = end + 1
                        if (line.lstrip("\t") if strip else line) == delim:
                            break
                        body.append(line.lstrip("\t") if strip else line)
                    else:
                        raise Unresolved
                    stdin = "\n".join(body)
                heredocs.clear()
            if words:
                segments += 1
            try:
                paths.extend(_command(words, cwd, depth, root, stdin, isolate))
            except script_targets.Isolate as request:
                if (depth or compound or segments != 1 or command[pos:].strip()
                        or not words or Path(words[0]).name != request.args[0][0]):
                    raise UnsafeInvocation
                request.args[0][0] = words[0]
                raise
            words = []
            continue
        if raw.startswith("#") and not redirect:
            pos = command.index("\n", token.start())
            continue
        try:
            word, = shlex.split(raw)
        except ValueError as exc:
            raise Unresolved from exc
        if redirect:
            if redirect in ("<<", "<<-"):
                heredocs.append((word, redirect == "<<-"))
            elif ">" in redirect and word not in ("/dev/null", "/dev/stderr", "/dev/stdout"):
                paths.append(word)
            redirect = ""
        else:
            words.append(word)
    if paths and (changed_dir or len(paths) > 256):
        raise Unresolved
    for path in paths:
        if not path or DYNAMIC.search(path) or (cwd / path).is_dir():
            raise Unresolved
    return list(dict.fromkeys(paths))
