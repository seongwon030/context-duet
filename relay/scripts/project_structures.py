"""Non-executing Python AST and limited Java method analysis for project mode."""
import ast
from pathlib import Path
import re


def python_info(source):
    tree = ast.parse(source)
    imports, exports, fields, uses = [], [], [], []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            exports.append(node.name)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    exports.append(target.id)
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            exports.extend(alias.asname or alias.name.split('.')[0] for alias in node.names)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            prefix = '.' * node.level
            if node.module:
                imports.append((prefix + node.module, [a.name for a in node.names if a.name != '*']))
            else:
                imports.extend((prefix + a.name, []) for a in node.names)
        if isinstance(node, ast.Import):
            imports.extend((alias.name, []) for alias in node.names)
        if isinstance(node, ast.Dict):
            fields.extend((key.value, None) for key in node.keys
                          if isinstance(key, ast.Constant) and isinstance(key.value, str))
        if isinstance(node, ast.Attribute):
            uses.append(node.attr)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            if isinstance(node.slice.value, str):
                uses.append(node.slice.value)
    return dict(imports=imports, exports=exports, fields=fields, uses=uses)


def _python_spans(source):
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    for item in ast.parse(source.decode()).body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.decorator_list:
            first = item.body[0]
            yield item.name, offsets[first.lineno-1] + first.col_offset, offsets[item.end_lineno-1] + item.end_col_offset


# Keep byte positions, including non-ASCII comments and strings. Reject escapes
# that change Java tokenization, text blocks and unbalanced delimiters.
_JAVA = re.compile(rb"""//[^\r\n]*|/\*[\s\S]*?\*/|"(?:[^"\\\r\n]|\\.)*"|'(?:[^'\\\r\n]|\\.)*'|[A-Za-z_$][\w$]*|\S""")


def _java(source):
    if re.search(rb'\\u|"""', source):
        raise ValueError
    stack, tokens, spans = [], [], []
    for token in _JAVA.finditer(source):
        text = token[0]
        if text.startswith((b'//', b'/*')):
            continue
        if text in (b'"', b"'"):
            raise ValueError
        if text in (b'(', b'{', b'['):
            stack.append(len(tokens))
        elif text in (b')', b'}', b']'):
            if not stack:
                raise ValueError
            pos = stack.pop()
            if tokens[pos][0] != {b')':b'(', b'}':b'{', b']':b'['}[text]:
                raise ValueError
            if text == b')':
                tokens.append((text, pos))
                continue
            if text == b'}' and len(stack) == 1 and pos and tokens[pos-1][0] == b')':
                head = tokens[pos-1][1]
                if head and re.fullmatch(rb'[A-Za-z_$][\w$]*', tokens[head-1][0]):
                    spans.append((tokens[head-1][0].decode(), tokens[pos][1], token.start()))
        tokens.append((text, token.end()))
    if stack:
        raise ValueError
    return tokens, spans


def java_info(source):
    tokens, spans = _java(source)
    refs = set()
    for i, (name, _) in enumerate(tokens):
        if re.fullmatch(rb'[A-Z][\w$]*', name):
            member = ()
            if i+3 < len(tokens) and tokens[i+1][0] == b'.' and tokens[i+3][0] == b'(':
                member = (tokens[i+2][0].decode(),)
            refs.add((name.decode(), member))
    return dict(imports=sorted(refs), exports=[key for key, _, _ in spans])


def _partition(source, python):
    spans = _python_spans(source) if python else _java(source)[1]
    gaps, bodies, start = [], {}, 0
    for key, left, right in spans:
        if key in bodies or left < start:
            raise ValueError
        gaps.append(source[start:left])
        bodies[key] = source[left:right]
        start = right
    gaps.append(source[start:])
    return gaps, bodies


def candidate(name, old, a, b):
    """Splice disjoint, uniquely named method bodies with identical signatures."""
    ext = Path(name).suffix
    if ext not in ('.py','.java') or None in (old,a,b):
        return None
    try:
        pieces = [_partition(data, ext == '.py') for data in (old,a,b)]
        gaps, base = pieces[0]
        if not base or any(g != gaps or list(d) != list(base) for g,d in pieces[1:]):
            return None
        output = bytearray(gaps[0])
        for i,key in enumerate(base):
            versions = {d[key] for _,d in pieces[1:] if d[key] != base[key]}
            if len(versions) > 1:
                return None
            output.extend(versions.pop() if versions else base[key])
            output.extend(gaps[i+1])
        result = bytes(output)
        _partition(result, ext == '.py')
        return result
    except (ValueError, SyntaxError, RecursionError):
        return None
