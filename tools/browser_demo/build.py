"""Builds the click through demo: the real application, running inside the visitor's browser.

    python tools/browser_demo/build.py <pyodide package folder> <seeded sqlite file> <output folder>

Nothing is ported or simulated. The Python code, the templates and the synthetic database are the
ones in this repository; only the web server is replaced by a small bridge (worker.js).
"""
import importlib.util
import json
import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path

HERE, ROOT = Path(__file__).parent, Path(__file__).parents[2]
PACKAGES = ["sqlalchemy", "starlette", "anyio", "idna", "jinja2", "python_multipart", "typing_extensions"]
SKIP = ("/testing/", "/mypy", "/dialects/mssql", "/dialects/oracle", "/dialects/mysql", "/dialects/postgresql/asyncpg", "/_backends/_trio", "/__pycache__/")
MARKUPSAFE = "markupsafe"


def sources(name: str) -> dict[str, str]:
    spec = importlib.util.find_spec(name)
    assert spec and spec.origin, name
    origin = Path(spec.origin)
    if origin.name != "__init__.py":
        return {origin.name: origin.read_text()}
    base = origin.parent
    return {str(p.relative_to(base.parent)): p.read_text() for p in sorted(base.rglob("*.py")) if not any(s in f"/{p.relative_to(base.parent)}" for s in SKIP)}


def main(pyodide: Path, database: Path, out: Path) -> None:
    shutil.rmtree(out, ignore_errors=True)
    (out / "py").mkdir(parents=True)
    (out / "static").mkdir()
    libs: dict[str, str] = {}
    for p in [*PACKAGES, MARKUPSAFE]:
        libs |= sources(p)
    app = {str(p.relative_to(ROOT)): p.read_text() for p in sorted((ROOT / "precisiongate").rglob("*"))
           if p.suffix in (".py", ".html", ".css", ".js", ".svg") and "migrations" not in p.parts and "__pycache__" not in p.parts}
    (out / "libraries.json").write_text(json.dumps(libs))
    (out / "app.json").write_text(json.dumps(app))
    for f in (ROOT / "precisiongate/web/static").iterdir():
        shutil.copy(f, out / "static" / f.name)
    for name in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "pyodide-lock.json"):
        shutil.copy(pyodide / name, out / "py" / name)
    # Everything beside the page is plain readable text, so that whoever hosts it can review it.
    with zipfile.ZipFile(pyodide / "python_stdlib.zip") as z:
        (out / "python.json").write_text(json.dumps({n: z.read(n).decode() for n in z.namelist() if not n.endswith("/")}))
    with sqlite3.connect(database) as db:
        (out / "demo.json").write_text(json.dumps(list(db.iterdump())))
    for name in ("index.html", "worker.js"):
        shutil.copy(HERE / name, out / name)
    for f in sorted(out.rglob("*")):
        if f.is_file():
            print(f"{f.stat().st_size / 1e6:7.2f} MB  {f.relative_to(out)}")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]))
