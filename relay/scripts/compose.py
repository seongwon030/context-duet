"""Conservative Python return-value composition. No worker code runs here."""
import ast
from dataclasses import dataclass
from typing import Optional


_CALLS = {"max", "min", "abs"}
_ALLOWED = (ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.IfExp, ast.Compare, ast.Load,
            ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod, ast.USub, ast.UAdd,
            ast.And, ast.Or, ast.Not, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)


def _require(condition):
    if not condition:
        raise ValueError("Unsupported calculation")


def _expression(expr, available):
    """Trace dependencies back to parameters, excluding arbitrary calls and lookups."""
    dependencies = set()
    for node in ast.walk(expr):
        if isinstance(node, ast.Call):
            _require(isinstance(node.func, ast.Name) and node.func.id in _CALLS
                     and node.args and not node.keywords)
        elif isinstance(node, ast.Name):
            if node.id not in _CALLS:
                _require(node.id in available)
                dependencies.update(available[node.id])
        elif isinstance(node, ast.Constant):
            _require(type(node.value) in (int, bool))
        else:
            _require(isinstance(node, _ALLOWED))
    return dependencies


def _block(statements, available, reserved, locals_):
    available = available.copy()
    for stmt in statements:
        if isinstance(stmt, ast.If):
            condition = _expression(stmt.test, available)
            yes = _block(stmt.body, available, reserved, locals_)
            no = _block(stmt.orelse, available, reserved, locals_)
            for name in yes.keys() & no.keys():
                # Only assignments controlled by the branch depend on its condition.
                if yes[name] is not available.get(name) or no[name] is not available.get(name):
                    available[name] = yes[name] | no[name] | condition
            continue
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target = stmt.targets[0]
            dependencies = _expression(stmt.value, available)
        elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.op, (ast.Add, ast.Sub)):
            target = stmt.target
            _require(isinstance(target, ast.Name) and target.id in available)
            dependencies = available[target.id] | _expression(stmt.value, available)
        else:
            raise ValueError("Unsupported statement")
        _require(isinstance(target, ast.Name) and target.id not in reserved)
        locals_.add(target.id)
        available[target.id] = dependencies
    return available


@dataclass
class _Edit:
    setup: bytes
    result: bytes
    inputs: set
    locals: set
    operand: Optional[int]


def _edit(source, function, start, prefix, suffix, params, reserved, original):
    result = function.body[-1]
    _require(isinstance(result, ast.Return) and result.value and len(function.body) > start)
    lines = source.splitlines(True)
    first = len(prefix.splitlines())
    _require(b"".join(lines[:first]) == prefix and b"".join(lines[result.end_lineno:]) == suffix)
    _require(function.body[start].lineno > first and
             (not start or function.body[start-1].end_lineno <= first))
    _require(not lines[result.lineno-1][:result.col_offset].strip())
    local = set()
    setup = function.body[start:-1]
    available = _block(setup, {p: {p} for p in params}, reserved, local)
    inputs = _expression(result.value, available)
    _require(original in inputs and inputs - {original})
    expression = result.value
    if (isinstance(expression, ast.Name) and setup and isinstance(setup[-1], ast.Assign)
            and setup[-1].targets[0].id == expression.id):
        expression = setup[-1].value
    operand = expression
    while isinstance(operand, ast.BinOp) and isinstance(operand.op, ast.Add):
        operand = operand.left
    offset = None
    if isinstance(operand, ast.Name) and operand.id == original and operand is not expression:
        offset = sum(map(len, lines[first:operand.lineno-1])) + operand.col_offset
    return _Edit(b"".join(lines[first:result.lineno-1]),
                 b"".join(lines[result.lineno-1:result.end_lineno]), inputs, local, offset)


def _compose(base, a, b):
    modules = [ast.parse(data.decode("utf-8")) for data in (base, a, b)]
    funcs, = [group for group in zip(*(m.body for m in modules))
              if len({ast.dump(stmt) for stmt in group}) > 1]
    _require(all(isinstance(f, ast.FunctionDef) and not f.decorator_list for f in funcs))
    function, left, right = funcs
    result = function.body[-1]
    _require(isinstance(result, ast.Return) and isinstance(result.value, ast.Name))
    original = result.value.id
    args = function.args
    params = {p.arg for p in args.posonlyargs + args.args + args.kwonlyargs}
    _require(original in params and not args.vararg and not args.kwarg)
    # Only permit numeric builtins when the original doesn't bind or import them.
    for node in ast.walk(modules[0]):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _require(node.name not in _CALLS)
        elif isinstance(node, ast.alias):
            _require((node.asname or node.name.split(".")[0]) not in _CALLS | {"*"})
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            _require(node.id not in _CALLS)
    _require(not params & _CALLS)
    reserved = params | _CALLS | {n.id for n in ast.walk(function) if isinstance(n, ast.Name)}
    lines = base.splitlines(True)
    _require(not lines[result.lineno-1][:result.col_offset].strip())
    prefix = b"".join(lines[:result.lineno-1])
    suffix = b"".join(lines[result.end_lineno:])
    edits = [_edit(data, f, len(function.body)-1, prefix, suffix, params, reserved, original)
             for data, f in ((a, left), (b, right))]
    value, = [e for e in edits if e.operand is None]
    delta, = [e for e in edits if e.operand is not None]
    _require(not value.locals & delta.locals and value.inputs & delta.inputs == {original})
    # Splice only the original operand, preserving comments and unrelated source.
    expression = value.result.strip()[len(b"return"):].strip()
    pos = delta.operand
    addition = delta.setup + delta.result
    _require(addition[pos:].startswith(original.encode()))
    merged = (prefix + value.setup + addition[:pos] + b"(" + expression
              + b")" + addition[pos + len(original.encode()):] + suffix)
    ast.parse(merged.decode("utf-8"))
    return merged


def candidate(base, a, b):
    """Return bytes for a single independent transform + additive change, else defer."""
    if None in (base, a, b):
        return None
    try:
        return _compose(base, a, b)
    except (SyntaxError, UnicodeError, ValueError, RecursionError, OverflowError):
        return None
