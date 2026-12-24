"""Which line of the project's own code an error came from, and its code read fresh at every run.
Shared by `controller_host.py` and the programs' `_intuition_clock.py`; any Python from 3.9."""
import os
import traceback

#: Folders inside a project that hold other people's code.
OTHERS = ("site-packages", "dist-packages", ".venv", "venv", "node_modules")


def own(path, root):
    """Is *path* a file of the project at *root*, and not of an environment inside it?"""
    if not root or not path:
        return False
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path.startswith(root + os.sep) and not set(
        path[len(root):].split(os.sep)) & set(OTHERS)


def where(exc, root, main=None):
    """{line, code, where: "file:line", file} of the deepest frame of *exc* in the project (or in the
    file *main*); line None when none is."""
    line, code, file = None, "", None
    if isinstance(exc, SyntaxError) and exc.lineno and exc.filename and (
            own(exc.filename, root) or os.path.abspath(exc.filename) == main):
        line, code, file = exc.lineno, (exc.text or "").strip(), os.path.abspath(exc.filename)
    else:
        for frame in traceback.extract_tb(exc.__traceback__):
            path = os.path.abspath(frame.filename)
            if path == main or own(path, root):
                line, code, file = frame.lineno, (frame.line or "").strip(), path
    said = None
    if line:
        said = (os.path.relpath(os.path.realpath(file), os.path.realpath(root)) if own(file, root)
                else os.path.basename(file)) + f":{line}"
    return {"line": line, "code": code, "where": said, "file": file}


def fresh_sources(root):
    """Compile the project's own modules from their source at every import. Python's cached bytecode
    is trusted when the source's size and its time in whole seconds match, so an edit of the same
    length made in the same second as the last run would not be seen."""
    from importlib.machinery import SourceFileLoader
    real = SourceFileLoader.path_stats

    def path_stats(self, path):
        if own(path, root):
            raise OSError("the project's code is not cached")   # `get_code` then compiles it
        return real(self, path)
    SourceFileLoader.path_stats = path_stats
