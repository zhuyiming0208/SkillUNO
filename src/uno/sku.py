# sku.py —— SkillUNO 模组格式 .sku 的 lexer / parser / runtime / sku2py 编译器
import argparse
import ast
import sys
from pathlib import Path

SYM_CHARS = {'{', '}', ';', ':', ',', '(', ')', '='}


class SKUError(Exception):
    pass


# ─────────────────────────── 1. 词法 ───────────────────────────
def lex(text):
    tokens, buf, i, n = [], [], 0, len(text)

    def flush():
        if buf:
            tokens.append(('TEXT', ''.join(buf)))
            buf.clear()

    while i < n:
        ch = text[i]
        if text.startswith('py$', i):
            flush(); i += 3
            code = []
            while i < n:
                if text[i] == '\\' and i + 1 < n and text[i + 1] == '$':
                    code.append('$'); i += 2
                elif text[i] == '$':
                    i += 1; break
                else:
                    code.append(text[i]); i += 1
            else:
                raise SKUError("未闭合的 py$...$")
            tokens.append(('CODE', ''.join(code)))
        elif ch == '"':
            flush(); i += 1
            s = []
            while i < n:
                if text[i] == '\\' and i + 1 < n:
                    s.append(text[i:i + 2]); i += 2
                elif text[i] == '"':
                    i += 1; break
                else:
                    s.append(text[i]); i += 1
            else:
                raise SKUError("未闭合的字符串")
            tokens.append(('STR', ''.join(s)))
        elif text.startswith('->', i):
            flush(); tokens.append(('SYM', '->')); i += 2
        elif text.startswith('=>', i):
            flush(); tokens.append(('SYM', '=>')); i += 2
        elif ch in SYM_CHARS:
            flush(); tokens.append(('SYM', ch)); i += 1
        elif ch == '@':
            flush(); tokens.append(('AT', '@')); i += 1
        elif ch.isspace():
            flush(); i += 1
        else:
            buf.append(ch); i += 1

    flush()
    return tokens


# ─────────────────────────── 2. 数据模型 ───────────────────────────
class Rule:
    __slots__ = ('event', 'cond', 'effects')
    def __init__(self, event, cond, effects):
        self.event, self.cond, self.effects = event, cond, effects


class Skill:
    __slots__ = ('name', 'type', 'fields', 'vars', 'rules')
    def __init__(self, name, stype):
        self.name, self.type = name, stype
        self.fields, self.vars, self.rules = {}, {}, []


class Achi:
    __slots__ = ('name', 'hidden', 'fields', 'rules')
    def __init__(self, name, hidden):
        self.name, self.hidden = name, hidden
        self.fields, self.rules = {}, []


class SKU:
    __slots__ = ('meta', 'usekeys', 'skills', 'achis')
    def __init__(self):
        self.meta, self.usekeys = {}, {}
        self.skills, self.achis = [], []


# ─────────────────────────── 3. 语法 ───────────────────────────
class Parser:
    def __init__(self, tokens):
        self.t, self.p = tokens, 0

    def peek(self):
        return self.t[self.p] if self.p < len(self.t) else None

    def take(self):
        tok = self.peek()
        if tok is None:
            raise SKUError("意外文件末尾")
        self.p += 1
        return tok

    def expect(self, kind, val=None):
        tok = self.take()
        if tok[0] != kind or (val is not None and tok[1] != val):
            raise SKUError(f"期待 {kind}{val or ''}，得到 {tok}")
        return tok

    def parse(self):
        sku = SKU()
        while self.peek():
            tok = self.peek()
            if tok[0] == 'AT':
                self.parse_at(sku)
            elif tok == ('TEXT', 'skill'):
                sku.skills.append(self.parse_skill())
            elif tok == ('TEXT', 'achi'):
                self.take()
                sku.achis.append(self.parse_achi(hidden=False))
            elif tok == ('TEXT', 'hidachi'):
                self.take()
                sku.achis.append(self.parse_achi(hidden=True))
            else:
                raise SKUError(f"顶层意外 token：{tok}")
        return sku

    def parse_at(self, sku):
        self.expect('AT')
        name = self.expect('TEXT')[1]
        self.expect('SYM', '(')
        args = []
        while self.peek() != ('SYM', ')'):
            tok = self.take()
            if tok[0] in ('STR', 'TEXT'):
                args.append(tok[1])
            elif tok != ('SYM', ','):
                raise SKUError(f"@参数意外：{tok}")
        self.expect('SYM', ')')
        if self.peek() == ('SYM', '{'):
            self.take()
            table = {}
            while self.peek() != ('SYM', '}'):
                key = self.expect('TEXT')[1]
                if key in table:
                    raise SKUError(f"宏 {key!r} 在 {args[0]!r} 组中重复定义")
                self.expect('SYM', '->')
                table[key] = self.expect('CODE')[1]
                self.expect('SYM', ';')
            self.expect('SYM', '}')
            sku.usekeys[args[0]] = table
        else:
            sku.meta[name] = args

    def parse_skill(self):
        self.expect('TEXT', 'skill')
        name = self.expect('TEXT')[1]
        self.expect('SYM', ':')
        skill = Skill(name, self.expect('TEXT')[1])
        self.expect('SYM', '{')
        while self.peek() != ('SYM', '}'):
            tok = self.peek()
            if tok == ('TEXT', 'var'):
                self.take()
                k = self.expect('TEXT')[1]
                self.expect('SYM', '=')
                skill.vars[k] = self.parse_value()
                self.expect('SYM', ';')
            elif tok == ('TEXT', 'on'):
                skill.rules.append(self.parse_rule())
            else:
                k = self.expect('TEXT')[1]
                self.expect('SYM', ':')
                skill.fields[k] = self.parse_value()
                self.expect('SYM', ';')
        self.expect('SYM', '}')
        return skill

    def parse_achi(self, hidden):
        name = self.expect('TEXT')[1]
        achi = Achi(name, hidden)
        self.expect('SYM', '{')
        while self.peek() != ('SYM', '}'):
            tok = self.peek()
            if tok == ('TEXT', 'on'):
                achi.rules.append(self.parse_rule())
            else:
                k = self.expect('TEXT')[1]
                self.expect('SYM', ':')
                achi.fields[k] = self.parse_value()
                self.expect('SYM', ';')
        self.expect('SYM', '}')
        return achi

    def parse_rule(self):
        self.expect('TEXT', 'on')
        event = self.expect('TEXT')[1]
        cond = None
        if self.peek() == ('TEXT', 'if'):
            self.take()
            cond = self.expect('CODE')[1]
        self.expect('SYM', '{')
        effects = []
        while self.peek() != ('SYM', '}'):
            self.expect('SYM', '=>')
            effects.append(self.expect('CODE')[1])
            self.expect('SYM', ';')
        self.expect('SYM', '}')
        return Rule(event, cond, effects)

    def parse_value(self):
        tok = self.take()
        if tok[0] == 'STR':   return tok[1]
        if tok[0] == 'CODE':  return ('code', tok[1])
        if tok[0] == 'TEXT':
            t = tok[1]
            if t in ('true', 'false'): return t == 'true'
            if t == 'null':            return None
            try: return int(t)
            except ValueError: pass
            try: return float(t)
            except ValueError: pass
            return ('word', t)
        raise SKUError(f"期待值，得到 {tok}")


# ─────────────────────────── 4. 宏展开 ───────────────────────────
class Expand(ast.NodeTransformer):
    def __init__(self, table):
        self.table = table

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id in self.table:
            return ast.copy_location(self.table[node.id], node)
        return node


def build_macros(sku):
    table = {}
    for group, entries in sku.usekeys.items():
        for k, src in entries.items():
            if k in table:
                raise SKUError(f"宏 {k!r} 在 {group!r} 组中重复定义")
            table[k] = ast.parse(src, mode='eval').body
    return table


def compile_expr(src, macros):
    return Expand(macros).visit(ast.parse(src, mode='eval')).body


def compile_stmts(src, macros):
    return Expand(macros).visit(ast.parse(src, mode='exec')).body


class CompiledRule:
    __slots__ = ('event_name', 'event', 'cond', 'effects')
    def __init__(self, event_name, event, cond, effects):
        self.event_name = event_name
        self.event, self.cond, self.effects = event, cond, effects


def compile_rules(rules, macros):
    out = []
    for r in rules:
        out.append(CompiledRule(
            r.event,
            compile_expr(r.event, macros),
            compile_expr(r.cond, macros) if r.cond else None,
            [compile_stmts(e, macros) for e in r.effects],
        ))
    return out


# ─────────────────────────── 5. 运行时 ───────────────────────────
def _eval_expr(expr_node, context):
    return eval(compile(ast.Expression(expr_node), '<expr>', 'eval'), {}, context)


def _exec_stmts(stmts, context):
    if not stmts:
        return None
    body = list(stmts) + [ast.Return(ast.Constant(None))]
    func = ast.FunctionDef(
        name='__sku_run__',
        args=ast.arguments(posonlyargs=[], args=[], kwonlyargs=[], kw_defaults=[], defaults=[]),
        body=body, decorator_list=[],
    )
    module = ast.Module(body=[func], type_ignores=[])
    ast.fix_missing_locations(module)
    local = {}
    exec(compile(module, '<stmts>', 'exec'), context, local)
    return local['__sku_run__']()


def run_rule(rule, event, context):
    if _eval_expr(rule.event, context) != event:
        return False
    if rule.cond and not _eval_expr(rule.cond, context):
        return False
    return _exec_stmts([s for group in rule.effects for s in group], context) is not False


def dispatch(compiled_rules, event, context):
    return [r for r in compiled_rules if run_rule(r, event, context)]


def load(text):
    sku = Parser(lex(text)).parse()
    macros = build_macros(sku)
    skills = {s.name: compile_rules(s.rules, macros) for s in sku.skills}
    achis = {a.name: compile_rules(a.rules, macros) for a in sku.achis}
    return sku, skills, achis


# ─────────────────────────── 6. sku2py 组装器 ───────────────────────────
def _attr(parts):
    node = ast.Name(id=parts[0], ctx=ast.Load())
    for p in parts[1:]:
        node = ast.Attribute(value=node, attr=p, ctx=ast.Load())
    return node


def _event_eq(event_node):
    return ast.Compare(
        left=ast.Name(id='event', ctx=ast.Load()),
        ops=[ast.Eq()],
        comparators=[event_node],
    )


def _func_args(*names):
    return ast.arguments(
        posonlyargs=[],
        args=[ast.arg(arg=n) for n in names],
        kwonlyargs=[], kw_defaults=[], defaults=[],
    )


def build_can_trigger(rules):
    body = [ast.If(
        test=_attr(['self', 'is_deleted']),
        body=[ast.Return(ast.Constant(False))],
        orelse=[],
    )]
    for rule in rules:
        cond = rule.cond if rule.cond else ast.Constant(True)
        body.append(ast.If(
            test=_event_eq(rule.event),
            body=[ast.Return(cond)],
            orelse=[],
        ))
    body.append(ast.Return(ast.Constant(False)))
    return body


def build_activate(rules):
    if not rules:
        return [ast.Return(ast.Constant(False))]
    body, prev = [], None
    for rule in rules:
        stmts = [s for group in rule.effects for s in group]
        stmts.append(ast.Return(ast.Constant(True)))
        new_if = ast.If(test=_event_eq(rule.event), body=stmts, orelse=[])
        if prev is None:
            body.append(new_if)
        else:
            prev.orelse = [new_if]
        prev = new_if
    body.append(ast.Return(ast.Constant(False)))
    return body


def build_skill_class(skill, rules, class_name):
    init_body = [ast.Expr(ast.Call(
        func=ast.Attribute(ast.Name('super', ast.Load()), '__init__', ast.Load()),
        args=[
            ast.Constant(skill.name),
            _attr(['SkillType', skill.type]),
            ast.Constant(skill.fields.get('desc', '')),
            ast.Constant(skill.fields.get('help_text', '')),
            ast.Name('owner', ast.Load()),
            ast.Name('game', ast.Load()),
        ],
        keywords=[ast.keyword(
            arg='urgency_weight',
            value=ast.Constant(skill.fields.get('urgency', 40)),
        )],
    ))]
    for name, value in skill.vars.items():
        init_body.append(ast.Assign(
            targets=[ast.Attribute(ast.Name('self', ast.Load()), name, ast.Store())],
            value=ast.Constant(value),
        ))

    return ast.ClassDef(
        name=class_name,
        bases=[ast.Name('Skill', ast.Load())],
        keywords=[],
        body=[
            ast.FunctionDef(name='__init__', args=_func_args('self', 'owner', 'game'),
                            body=init_body, decorator_list=[]),
            ast.FunctionDef(name='can_trigger', args=_func_args('self', 'event', 'context'),
                            body=build_can_trigger(rules), decorator_list=[]),
            ast.FunctionDef(name='activate', args=_func_args('self', 'event', 'context'),
                            body=build_activate(rules), decorator_list=[]),
        ],
        decorator_list=[],
    )


def build_achi_class(achi, rules, class_name):
    init_call = ast.Call(
        func=ast.Attribute(ast.Name('super', ast.Load()), '__init__', ast.Load()),
        args=[
            ast.Constant(achi.fields.get('id', '')),
            ast.Constant(achi.fields.get('name', '')),
            ast.Constant(achi.fields.get('desc', '')),
        ],
        keywords=[],
    )
    if achi.hidden:
        init_call.keywords.append(ast.keyword(arg='hidden', value=ast.Constant(True)))

    check_stmts = []
    for rule in rules:
        for group in rule.effects:
            check_stmts.extend(group)
    if not (check_stmts and isinstance(check_stmts[-1], ast.Return)):
        check_stmts.append(ast.Return(ast.Constant(False)))

    return ast.ClassDef(
        name=class_name,
        bases=[ast.Name('Achievement', ast.Load())],
        keywords=[],
        body=[
            ast.FunctionDef(name='__init__', args=_func_args('self'),
                            body=[ast.Expr(init_call)], decorator_list=[]),
            ast.FunctionDef(name='check', args=_func_args('self', 'game', 'events'),
                            body=check_stmts, decorator_list=[]),
        ],
        decorator_list=[],
    )


_HELPER_SRC = (
    "def _is_owner_turn(event, context, owner):\n"
    "    return event == GameEvent.TURN_START and context.get('player') is owner\n"
)


def _py_sources(sku):
    for s in sku.skills:
        for r in s.rules:
            if r.cond: yield r.cond
            for e in r.effects: yield e
    for a in sku.achis:
        for r in a.rules:
            if r.cond: yield r.cond
            for e in r.effects: yield e


def build_module(sku, skills, achis):
    body = []
    if any('random.' in src for src in _py_sources(sku)):
        body.append(ast.Import(names=[ast.alias(name='random')]))
    core_names = ['Skill', 'SkillType', 'GameEvent']
    body.append(ast.ImportFrom(
        module='uno.core',
        names=[ast.alias(name=n) for n in core_names],
        level=0,
    ))
    if sku.achis:
        body.append(ast.ImportFrom(
            module='uno.achievements',
            names=[ast.alias(name='Achievement')],
            level=0,
        ))
    if sku.skills:
        body.append(ast.parse(_HELPER_SRC).body[0])

    if sku.meta.get('id'):
        body.append(ast.Assign(
            targets=[ast.Name('SEASON_ID', ast.Store())],
            value=ast.Constant(sku.meta['id'][0]),
        ))
    if sku.meta.get('name'):
        body.append(ast.Assign(
            targets=[ast.Name('SEASON_NAME', ast.Store())],
            value=ast.Constant(sku.meta['name'][0]),
        ))

    skill_names, achi_names = [], []
    for i, s in enumerate(sku.skills):
        cls_name = s.fields.get('class') or f'Skill_{i}'
        skill_names.append(cls_name)
        body.append(build_skill_class(s, skills[s.name], cls_name))
    for i, a in enumerate(sku.achis):
        cls_name = a.fields.get('class') or f'Achievement_{i}'
        achi_names.append(cls_name)
        body.append(build_achi_class(a, achis[a.name], cls_name))

    if skill_names:
        body.append(ast.Assign(
            targets=[ast.Name('SKILL_CLASSES', ast.Store())],
            value=ast.List(elts=[ast.Name(n, ast.Load()) for n in skill_names], ctx=ast.Load()),
        ))
    if achi_names:
        body.append(ast.Assign(
            targets=[ast.Name('ACHIEVEMENTS', ast.Store())],
            value=ast.List(elts=[ast.Name(n, ast.Load()) for n in achi_names], ctx=ast.Load()),
        ))
    return ast.Module(body=body, type_ignores=[])


def compile_to_py(text):
    sku, skills, achis = load(text)
    module = build_module(sku, skills, achis)
    ast.fix_missing_locations(module)
    return ast.unparse(module)


# ─────────────────────────── 7. CLI ───────────────────────────
def _cmd_check(files):
    ok = 0
    for f in files:
        try:
            compile_to_py(Path(f).read_text(encoding='utf-8'))
            print(f"  ok  {f}")
            ok += 1
        except SKUError as e:
            print(f" FAIL {f}: {e}")
        except SyntaxError as e:
            print(f" FAIL {f}: py$ 内语法错误: {e}")
        except Exception as e:
            print(f" FAIL {f}: {type(e).__name__}: {e}")
    return 0 if ok == len(files) else 1


def _cmd_build(src, out):
    try:
        py_src = compile_to_py(Path(src).read_text(encoding='utf-8'))
    except (SKUError, SyntaxError) as e:
        print(f"FAIL {src}: {e}", file=sys.stderr)
        return 1
    Path(out).write_text(py_src, encoding='utf-8')
    print(f"wrote {out} ({len(py_src)} bytes)")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog='sku', description='SkillUNO .sku 编译器')
    sub = p.add_subparsers(dest='cmd', required=True)
    ck = sub.add_parser('check', help='检查 .sku 语法与宏展开，不写文件')
    ck.add_argument('files', nargs='+')
    bd = sub.add_parser('build', help='编译为 .py')
    bd.add_argument('src')
    bd.add_argument('-o', '--output', required=True)
    args = p.parse_args(argv)
    if args.cmd == 'check':
        return _cmd_check(args.files)
    if args.cmd == 'build':
        return _cmd_build(args.src, args.output)
    return 2


if __name__ == '__main__':
    sys.exit(main())
