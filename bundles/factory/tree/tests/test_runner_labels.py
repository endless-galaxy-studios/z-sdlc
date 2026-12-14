"""The labels GitHub gives every self-hosted runner (self-hosted, its OS, its architecture), which the factory treats as
GitHub's own: setup refuses a tier with no label beyond them, the workflow policy never takes one for a hosted label,
and the runner audit leaves them out of its comparison. Each of those runs where no shared file reaches it (the audit
written whole into a workflow, setup in bash), so each keeps its own copy, and this test holds the copies to one
set."""
import ast
import pathlib
import re
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]


def python_set(path, name):
    """A module-level set literal, as written in the file."""
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{path.name} has no {name}")


def setup_set():
    """setup.sh's refusal of a tier without a label of its own: its inline Python's defaults, in every label check
    (the tier's, and the general tier's two kinds), which must agree."""
    found = re.findall(r"^defaults = (\{[^}\n]*\})$", (FACTORY / "host" / "setup.sh").read_text(), re.M)
    assert len(found) >= 2, "setup.sh has no defaults = {...} in its label checks"
    sets = [ast.literal_eval(s) for s in found]
    assert all(s == sets[0] for s in sets), f"setup.sh's label checks disagree: {sets}"
    return sets[0]


class RunnerLabels(unittest.TestCase):
    def test_every_copy_names_the_same_labels(self):
        policy = python_set(FACTORY / "workflow_policy.py", "SELF_HOSTED_DEFAULTS")
        self.assertEqual(policy, {"self-hosted", "linux", "windows", "macos", "x64", "x86", "arm", "arm64"})
        self.assertEqual(python_set(FACTORY / "runner_audit.py", "DEFAULT_LABELS_OF_RUNNERS"), policy)
        self.assertEqual(setup_set(), policy)


if __name__ == "__main__":
    unittest.main()
