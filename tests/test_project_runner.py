import sys

import pytest

from code_sanitizer.project_runner import run_project

GOOD = {
    "calc.py": "def add(a, b):\n    return a + b\n",
    "tests/test_calc.py": (
        "import unittest\n\nfrom calc import add\n\n\n"
        "class T(unittest.TestCase):\n    def test_add(self):\n"
        "        self.assertEqual(add(1, 2), 3)\n"
    ),
}
# A stand-in for podman: reads the payload from stdin and echoes its own arguments.
ECHO = (sys.executable, "-c", "import sys;sys.stdin.read();print(sys.argv[1:])")
FAIL = (sys.executable, "-c", "import sys;sys.stdin.read();sys.exit(3)")


def project(tmp_path, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_container_is_started_with_isolation_flags(tmp_path):
    result = run_project(project(tmp_path, GOOD), podman=ECHO, timeout=5)
    assert result["status"] == "passed"
    for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--pull=never"):
        assert flag in result["output"]


def test_nonzero_exit_is_failed(tmp_path):
    result = run_project(project(tmp_path, GOOD), podman=FAIL, timeout=5)
    assert result["status"] == "failed" and result["exit_code"] == 3


def test_preflight_failure_never_reaches_the_container_runtime(tmp_path):
    files = {**GOOD, "calc.py": "def add(a, b)\n    return a + b\n"}
    result = run_project(
        project(tmp_path, files), podman=("no-such-container-runtime",), timeout=5
    )
    assert result["status"] == "preflight_failed" and result["file"] == "calc.py"


@pytest.mark.parametrize("timeout", [0, 61, 1.5, "5"])
def test_timeout_is_bounded(tmp_path, timeout):
    with pytest.raises(ValueError):
        run_project(project(tmp_path, GOOD), podman=ECHO, timeout=timeout)


def test_project_without_tests_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        run_project(project(tmp_path, {"calc.py": GOOD["calc.py"]}), podman=ECHO)
