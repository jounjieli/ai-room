"""A name is given to one function (or class) in a module, and to one method in a class. A second
`def` of the same name replaces the first without a word: every caller of the first then runs the
second. Build 97 added a registered(entry) to plugin_setup.py that already had a
registered(side, sid): steps 7 and 8 of the setup then stopped with a TypeError, and only the whole
of test_setup (half an hour) said so. In a test class the same mistake leaves the earlier helper,
or the earlier test, never run.

Read from the source as written (ast), nothing is imported or run. Looked at: the body of each
module and of each class, in every .py the repository keeps by hand (plugins/ holds copies the
build makes, checked against these by the build's own --check).

    python -m unittest tests.test_one_name_once -v
"""
import ast
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parent.parent
FOLDERS = ("core", "plugin", "codex", "manager", "claude", "tools", "tests")
FILES = sorted(p for d in FOLDERS for p in (REPO / d).rglob("*.py"))
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def same_on_purpose(node):
    """A property's setter, deleter or getter, and a typing overload, are written under the name
    they add to."""
    for d in getattr(node, "decorator_list", []):
        if isinstance(d, ast.Attribute) and d.attr in ("setter", "deleter", "getter"):
            return True
        if (isinstance(d, ast.Name) and d.id == "overload") or (isinstance(d, ast.Attribute) and d.attr == "overload"):
            return True
    return False


def twice(body):
    """Names a body gives to more than one def or class: [(name, [lines])]."""
    seen = {}
    for node in body:
        if isinstance(node, DEFS) and not same_on_purpose(node):
            seen.setdefault(node.name, []).append(node.lineno)
    return sorted((name, lines) for name, lines in seen.items() if len(lines) > 1)


def found(source):
    """Every name defined twice in a module's own body or in a class's: [(where, name, [lines])]."""
    tree = ast.parse(source)
    out = [("module", name, lines) for name, lines in twice(tree.body)]
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            out += [(f"class {node.name}", name, lines) for name, lines in twice(node.body)]
    return out


class OneNameOnce(unittest.TestCase):
    def test_the_look_tells_a_second_def_and_leaves_what_is_meant(self):
        sample = "\n".join([
            "def registered(side, sid):", "    return 1", "",
            "def other():", "    return 2", "",
            "def registered(entry):", "    return 3", "",
            "class Setup:",
            "    def room_files(self):", "        return 1",
            "    def room_files(self):", "        return 2",
            "    @property",
            "    def name(self):", "        return 1",
            "    @name.setter",
            "    def name(self, value):", "        pass",
            "if True:",
            "    def other():", "        return 4"])
        self.assertEqual(found(sample), [("module", "registered", [1, 7]), ("class Setup", "room_files", [11, 13])])

    def test_the_files_looked_at_are_the_ones_kept_by_hand(self):
        names = {p.relative_to(REPO).as_posix() for p in FILES}
        for kept in ("core/ai_room.py", "plugin/plugin_setup.py", "plugin/plugin_life.py", "codex/ai_room_codex.py",
                     "manager/ai_room_manager.py", "tools/build_plugins.py", "tests/test_setup.py"):
            self.assertIn(kept, names)
        self.assertFalse([n for n in names if n.startswith("plugins/")])

    def test_no_name_is_defined_twice(self):
        said = []
        for path in FILES:
            for where, name, lines in found(path.read_text(encoding="utf-8")):
                said.append(f"{path.relative_to(REPO).as_posix()}: {where} defines {name} at lines {lines}")
        self.assertEqual(said, [])


if __name__ == "__main__":
    unittest.main()
