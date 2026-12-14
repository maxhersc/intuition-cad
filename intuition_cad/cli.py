"""The `intuition-cad` command (PACKAGING.md): `install`, `doctor`, `serve`,
`try`, `kernel`, `update`, `uninstall`.

Puts the product's tree on `sys.path` and hands over to
`athena_mcp_cli.main`, which knows every command. Nothing here prints: `serve`
speaks MCP on stdout.
"""
import sys

from intuition_cad import __version__, source_root


def main(argv=None) -> int:
    root = str(source_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    import athena_mcp_cli
    return athena_mcp_cli.main(argv, prog="intuition-cad", version=__version__)


if __name__ == "__main__":
    raise SystemExit(main())
