"""Bounded, non-executing inspection of direct Python and Node file writes."""
import ast
import os
from pathlib import Path
import re
import stat

import portable_fs

LIMIT = 128 * 1024
PYTHON = re.compile(r"python(?:[23](?:\.\d+)?)?")
NODE = {"node", "nodejs"}


class Unresolved(ValueError):
    """A target or script cannot be checked statically."""


class Isolate(Exception):
    """A direct invocation that must run in a disposable copy."""


def dynamic(source, python):
    if python:
        tree = ast.parse(source)
        names = {"exec", "eval", "system", "popen", "Popen", "execv", "execve", "spawnv",
                 "posix_spawn", "posix_spawnp", "fork", "run_module", "run_path"}
        names.update("exec"+suffix for suffix in ("l","le","lp","lpe","vp","vpe"))
        names.update("spawn"+suffix for suffix in ("l","le","lp","lpe","ve","vp","vpe"))
        aliases = {"subprocess", "multiprocessing"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for item in node.names:
                    if item.name in names or node.module in aliases:
                        names.add(item.asname or item.name)
            if isinstance(node, ast.Import):
                aliases.update(item.asname or item.name for item in node.names if item.name in aliases)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                if _name(f) in names or (isinstance(f, ast.Attribute) and _name(f.value) in aliases):
                    return True
        return False
    tokens = [m[0] for m in _JS.finditer(source) if not m[1]]
    names = {"eval", "Function", "execSync", "execFile", "execFileSync", "spawn", "spawnSync",
             "fork", "runInNewContext", "runInContext", "runInThisContext", "Worker"}
    return any(t.strip("'\"" + chr(96)) in ("child_process", "node:child_process", "node:vm", "vm")
               or (t in names and tokens[i+1:i+2] == ["("]) for i,t in enumerate(tokens))


def _source(path, root):
    # Do not open project-supplied devices, pipes, or files outside the tree.
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        return None
    info = resolved.lstat()
    if portable_fs.is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
        raise Unresolved
    fd = portable_fs.open_read(resolved)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise Unresolved
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise Unresolved
    return data.decode("utf-8-sig")


def inspect(tool, args, cwd, root, stdin=None, isolate=True):
    python = PYTHON.fullmatch(tool)
    if not python and tool not in NODE:
        return []
    source = None
    filename = None
    inline = ("-c",) if python else ("-e", "--eval", "-p", "--print")
    rest = iter(args)
    try:
        for arg in rest:
            if arg in inline:
                source = next(rest)
                break
            flag = next((f for f in inline if arg.startswith(f + "=" if f.startswith("--") else f)), None)
            if flag:
                source = arg[len(flag):].removeprefix("=")
                break
            if python and arg == "-m":
                return []
            if arg in (("-X", "-W") if python else ("-r", "--require", "--input-type", "--import")):
                next(rest)
                continue
            if arg == "-":
                source = stdin
                break
            if arg == "--":
                arg = next(rest)
            elif arg.startswith("-"):
                continue
            if any(c in arg for c in "$*?" + chr(96)):
                raise Unresolved
            filename = cwd / os.path.expanduser(arg)
            source = _source(filename, root)
            break
        else:
            source = stdin
        if source is None:
            return []
        if len(source.encode()) > LIMIT:
            raise Unresolved
        if isolate and dynamic(source, python):
            if filename:
                # Absolute script paths must execute the copy, never the original.
                rel = filename.resolve().relative_to(root.resolve())
                args = list(args)
                local = os.path.relpath(filename.resolve(), cwd.resolve()).replace(os.sep, '/')
                if local.startswith("-"):
                    raise Unresolved
                args[args.index(arg)] = local
                raise Isolate([tool, *args], rel.as_posix(), source)
            if stdin is not None:
                if args not in ([], ["-"]):
                    raise Unresolved
                args = ["-c" if python else "-e", source]
            raise Isolate([tool, *args], None, source)
        if python:
            return _python(source, filename)
        return _node(source, filename)
    except (OSError, SyntaxError, ValueError, RuntimeError, StopIteration, IndexError, OverflowError) as exc:
        raise Unresolved from exc


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""


def _python(source, filename):
    tree = ast.parse(source)
    # Resolve only simple, uniquely assigned constants. No imports or evaluation.
    bindings = {}
    aliases = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            bindings[stmt.targets[0].id] = stmt.value
        if isinstance(stmt, ast.ImportFrom) and stmt.module in ("os", "pathlib", "shutil", "io"):
            aliases.update({item.asname or item.name:item.name for item in stmt.names})
        if isinstance(stmt, ast.Import):
            aliases.update({item.asname:item.name for item in stmt.names if item.asname})

    def name(node):
        return aliases.get(node.id, node.id) if isinstance(node, ast.Name) else _name(node)

    stores = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg):
            bindings.pop(node.arg, None)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            if node.id in stores:
                bindings.pop(node.id, None)
            stores.add(node.id)

    def literal(node, depth=0):
        if depth > 10:
            raise Unresolved
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            if node.id == "__file__" and filename:
                return str(filename)
            if node.id in bindings:
                return literal(bindings[node.id], depth+1)
        if isinstance(node, ast.Call) and name(node.func) in ("Path", "PosixPath", "join") and node.args:
            return os.path.join(*(literal(n, depth+1) for n in node.args))
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return str(Path(literal(node.value, depth+1)).parent)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return os.path.join(literal(node.left, depth+1), literal(node.right, depth+1))
        raise Unresolved

    paths = []
    changed_dir = False
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        func = name(call.func)
        obj = call.func.value if isinstance(call.func, ast.Attribute) else None
        args = call.args
        kw = {k.arg:k.value for k in call.keywords}
        if func == "chdir":
            changed_dir = True
        elif func == "open":
            if None in kw:
                raise Unresolved
            method = obj is not None and name(obj) not in ("io", "builtins", "os", "codecs")
            target = obj if method else kw.get("file", args[0] if args else None)
            pos = 0 if method else 1
            mode = kw.get("mode", args[pos] if len(args) > pos else None)
            if name(obj) == "os" or (mode and re.search("[wxa+]", literal(mode))):
                paths.append(literal(target))
        elif func in ("write_text", "write_bytes", "touch"):
            paths.append(literal(obj))
        elif func in ("unlink", "remove", "truncate", "rename", "replace", "move"):
            # Ordinary str.replace is not a filesystem operation.
            val = bindings.get(obj.id, obj) if isinstance(obj, ast.Name) else obj
            method = ((isinstance(val, ast.Call) and name(val.func) in ("Path", "PosixPath"))
                      or (isinstance(val, ast.BinOp) and isinstance(val.op, ast.Div)))
            if func == "replace" and not method and obj is not None and name(obj) != "os":
                continue
            src = obj if method else kw.get("src", kw.get("path", args[0] if args else None))
            paths.append(literal(src))
            if func in ("rename", "replace", "move"):
                paths.append(literal(kw.get("dst") or args[0 if method else 1]))
        elif func in ("copy", "copy2", "copyfile") and (name(obj) == "shutil" or obj is None):
            paths.append(literal(kw.get("dst") or args[1]))
    if paths and changed_dir:
        raise Unresolved
    return paths


# Lex a small JS subset, ignoring comments and the contents of string literals.
# Never launch the project runtime (including NODE_OPTIONS) from a hook.
_JS = re.compile(r"""(\s+|//[^\n]*|/\*[\s\S]*?\*/)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|""" +
                 r"""`(?:\\.|[^`\\])*`)|([a-zA-Z_$][\w$]*|.)""")
_WRITES = {"writeFile", "appendFile", "createWriteStream", "truncate", "unlink", "rm", "open",
           "rename", "copyFile", "cp"}


def _node(source, filename):
    matches = [m for m in _JS.finditer(source) if not m[1]]
    tokens = [m[0] for m in matches]
    tokens.extend([""] * 5)
    constants = {}
    declared = set()
    for i, token in enumerate(tokens):
        if token not in ("const", "let", "var"):
            continue
        var = tokens[i+1]
        if var in declared:
            constants.pop(var, None)
            continue
        declared.add(var)
        if token == "const" and tokens[i+2] == "=" and (tokens[i+4] in (";", ",", "")
                or (tokens[i+4].isidentifier() and "\n" in source[matches[i+3].end():matches[i+4].start()])):
            constants[var] = tokens[i+3]

    def literal(token):
        token = constants.get(token, token)
        if token == "__dirname" and filename:
            return str(filename.parent)
        if token and token[0] in "'\"" + chr(96) and token[-1] == token[0]:
            if "\\" in token or "$" in token:
                raise Unresolved
            return token[1:-1]
        raise Unresolved

    def argument(i):
        if tokens[i:i+4] == ["path", ".", "join", "("]:
            i += 4
        elif tokens[i:i+7] in (["require", "(", "'path'", ")", ".", "join", "("],
                               ["require", "(", '"path"', ")", ".", "join", "("]):
            i += 7
        else:
            if tokens[i+1] not in (",", ")"):
                raise Unresolved
            return literal(tokens[i]), i+1
        parts = [literal(tokens[i])]
        while tokens[i+1] == ",":
            i += 2
            parts.append(literal(tokens[i]))
        if tokens[i+1] != ")" or tokens[i+2] not in (",", ")") or any(os.path.isabs(p) for p in parts[1:]):
            raise Unresolved
        return os.path.join(*parts), i+2

    paths = []
    for i, token in enumerate(tokens):
        func = token.removesuffix("Sync")
        if func not in _WRITES or tokens[i+1] != "(":
            continue
        if func == "open":
            # A dynamic file name is fine when the flags are unambiguously read-only.
            j = i+2
            while j < len(tokens) and tokens[j] not in ("(", ")", ","):
                j += 1
            if j < len(tokens) and tokens[j] == "," and tokens[j+1] in ("'r'", '"r"') and tokens[j+2] in (",", ")"):
                continue
        first, end = argument(i+2)
        if func == "open":
            if tokens[end] == ")" or not re.search("[wxa+]", literal(tokens[end+1])):
                continue
        if func not in ("copyFile", "cp"):
            paths.append(first)
        if func in ("copyFile", "cp", "rename"):
            paths.append(argument(end+1)[0])
    if paths and "chdir" in tokens:
        raise Unresolved
    return paths
