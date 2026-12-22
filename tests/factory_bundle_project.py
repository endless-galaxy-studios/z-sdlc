#!/usr/bin/env python3
"""Install the factory bundle, as this checkout has it, into a new empty project:

    python3 tests/factory_bundle_project.py <new-directory>

The bundle's tests read a project's settings and rendered workflows, so they can't run in bundles/factory/tree/. CI
runs them in the project this makes (.github/workflows/factory-bundle.yml). It is the empty project of
zsdlc-import-factory's --prove, whose CODEOWNERS it uses, without the incubator's clone that needs.
"""
import importlib.util
import json
import pathlib
import shlex
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
IMPORTER = ROOT / ".claude/skills/zsdlc-import-factory/scripts/import_factory.py"


def importer():
    spec = importlib.util.spec_from_file_location("import_factory", IMPORTER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["import_factory"] = module
    spec.loader.exec_module(module)
    return module


def make(project):
    bundle = json.loads((ROOT / "skeleton/manifest.json").read_text())["bundles"]["factory"]
    factory = project / bundle["tree"]["to"]
    (project / ".github/workflows").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=project, check=True)
    (project / ".github/CODEOWNERS").write_text(importer().PROOF_CODEOWNERS)
    # The bundle code, then each seed the project doesn't have, as an install lays them.
    for source in (ROOT / bundle["tree"]["from"], ROOT / bundle["seed"]["from"]):
        for path in sorted(source.rglob("*")):
            dest = factory / path.relative_to(source)
            if path.is_file() and "__pycache__" not in path.parts and not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
    subprocess.run(shlex.split(bundle["render"]), cwd=project, check=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    make(pathlib.Path(sys.argv[1]).resolve())
