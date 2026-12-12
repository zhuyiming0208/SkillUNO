import ast
from pathlib import Path

import pytest

from uno.sku import SKUError, compile_to_py

GOLDEN = Path(__file__).parent / 'golden' / 'get_away.py'
LOD_SKU = Path(__file__).parent.parent / 'mods' / 'LOD.sku'


def _norm(src: str) -> str:
    """把源码规范化成无位置信息的 AST dump，用于结构比对。"""
    return ast.dump(ast.parse(src), include_attributes=False)


def test_get_away_matches_golden():
    actual = compile_to_py(LOD_SKU.read_text(encoding='utf-8'))
    expected = GOLDEN.read_text(encoding='utf-8')
    assert _norm(actual) == _norm(expected)


def test_compiled_output_is_valid_python():
    """产物本身可被 ast.parse，且 unparse 后再 parse 稳定。"""
    out = compile_to_py(LOD_SKU.read_text(encoding='utf-8'))
    tree = ast.parse(out)
    assert ast.unparse(tree) == out


def test_unclosed_py_block():
    with pytest.raises(SKUError, match="未闭合"):
        compile_to_py('skill X : ACTIVE{ on A if py$oops; }')


def test_bad_python_in_py_block():
    with pytest.raises(SyntaxError):
        compile_to_py('skill X : ACTIVE{ on A if py$not valid python${ => py$pass$; } }')


def test_duplicate_macro():
    with pytest.raises(SKUError, match="重复"):
        compile_to_py('@usekeys("effect"){ X -> py$1$; X -> py$2$; }')


def test_top_level_garbage():
    with pytest.raises(SKUError):
        compile_to_py('garbage')


def test_empty_skill_compiles():
    """没有规则的技能也要能生成 __init__ / can_trigger / activate。"""
    out = compile_to_py('skill Empty : PASSIVE{ desc:"空"; }')
    tree = ast.parse(out)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    names = {m.name for m in cls.body if isinstance(m, ast.FunctionDef)}
    assert names == {'__init__', 'can_trigger', 'activate'}