"""Handles changes since PY315

handle
- lazy imports (PEP 810)
"""

# v313 is skipped by mypy as a whole, so it does not see the class there
from xonsh.parsers.v313 import (  # type: ignore[attr-defined]
    Parser as ThreeThirteenParser,
)


class Parser(ThreeThirteenParser):
    def p_import_stmt(self, p):
        """
        import_stmt    : import_name
                       | import_from
                       | lazy_tok import_name
                       | lazy_tok import_from
        """
        # Where a lazy import is allowed (not in functions, classes, try
        # blocks, nor with ``*``) is checked by the Python compiler.
        p[0] = node = p[len(p) - 1]
        node.is_lazy = int(len(p) == 3)
        if node.is_lazy:
            node.lineno, node.col_offset = p[1].lineno, p[1].lexpos
