from code_sanitizer.project_graph import validate_project
from code_sanitizer.assessment import fingerprint
from code_sanitizer.server.app import create_app
from fastapi.testclient import TestClient


def inputs():
    args = dict(
        files={
            "store.py": "def save(db, title):\n    return 1\n",
            "server.py": 'from store import save\ndef handle(db):\n    return save(db, "x")\n',
        },
        contracts={
            "store.py": {"save": "def save(db, title):"},
            "server.py": {"handle": "def handle(db):"},
        },
        requirements=[{"id": "create", "checks": ["create"]}],
        evidence={
            key: {"status": "passed", "artifact_sha256": "a" * 64}
            for key in ["create", "typecheck", "browser_layout", "behavioral_tests"]
        },
    )

    for item in args["evidence"].values():
        item["source_sha256"] = fingerprint(args["files"])
    return args


def test_correct_bound_calls_and_ten_gates():
    report = validate_project(**inputs())
    assert report["accepted"] and len(report["steps"]) == 10


def test_dependency_mismatch_caught_before_runtime():
    args = inputs()
    args["files"]["server.py"] = (
        'from store import save\ndef handle(db):\n    return save("x")\n'
    )
    report = validate_project(**args)
    assert any(i["code"] == "CALL_SIGNATURE" for i in report["issues"])
    assert not report["accepted"]


def test_missing_evidence_is_system_gap_not_model_upgrade():
    args = inputs()
    args["evidence"].pop("create")
    report = validate_project(**args)
    assert report["assessment"]["category"] == "system"
    assert not report["assessment"]["recommend_model_upgrade"]


def test_rendered_browser_default_and_labels():
    args = inputs()
    args["rendered_html"] = (
        '<form action="/tasks/save"><input name="title"><textarea name="description"></textarea><select name="priority"><option value="low">Low</option><option value="medium">Medium</option></select><input name="due_date"></form>'
    )
    report = validate_project(**args)
    assert {"FORM_LABEL", "FORM_DEFAULT"}.issubset(
        {i["code"] for i in report["issues"]}
    )


def test_http_schema_and_auth():
    token = "a" * 32
    with TestClient(create_app(token=token), base_url="http://127.0.0.1") as client:
        assert client.post("/api/v1/project/validate", json=inputs()).status_code == 401
        response = client.post(
            "/api/v1/project/validate",
            json=inputs(),
            headers={"Authorization": "Bearer " + token},
        )
        assert response.status_code == 200 and response.json()["accepted"]
        assert client.get("/openapi.json").json()["paths"]["/api/v1/project/validate"][
            "post"
        ]["security"]
