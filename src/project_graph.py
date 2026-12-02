"""Deterministic project contract gates. Never imports or executes submitted code."""

import ast
import inspect
import sys
from html.parser import HTMLParser
from time import perf_counter
from .assessment import assess_attempts, fingerprint


class Forms(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self.current = None
        self.labels = set()
        self.ids = set()
        self.controls = []
        self.select = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "label" and a.get("for"):
            self.labels.add(a["for"])
        if tag == "form":
            self.current = {
                "action": a.get("action", ""),
                "method": a.get("method", "get").lower(),
                "controls": [],
            }
            self.forms.append(self.current)
        if tag in ("input", "select", "textarea") and self.current is not None:
            control = {"tag": tag, **a}
            self.current["controls"].append(control)
            self.controls.append(control)
            if tag == "select":
                self.select = control
                control["options"] = []
        if tag == "option" and self.select is not None:
            self.select["options"].append(a)

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None
        if tag == "select":
            self.select = None


def _signature(node):
    args = node.args
    params = []
    positional = args.posonlyargs + args.args
    required = len(positional) - len(args.defaults)
    for i, arg in enumerate(positional):
        kind = (
            inspect.Parameter.POSITIONAL_ONLY
            if i < len(args.posonlyargs)
            else inspect.Parameter.POSITIONAL_OR_KEYWORD
        )
        params.append(
            inspect.Parameter(
                arg.arg, kind, default=inspect.Parameter.empty if i < required else None
            )
        )
    if args.vararg:
        params.append(
            inspect.Parameter(args.vararg.arg, inspect.Parameter.VAR_POSITIONAL)
        )
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append(
            inspect.Parameter(
                arg.arg,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty if default is None else None,
            )
        )
    if args.kwarg:
        params.append(inspect.Parameter(args.kwarg.arg, inspect.Parameter.VAR_KEYWORD))
    return inspect.Signature(params)


def validate_project(
    files, contracts, requirements, evidence=None, rendered_html=None, attempts=None
):
    """Evidence is caller-attested; acceptance certifies gate coverage, not safe execution."""
    evidence = evidence or {}
    issues, steps, trees = [], [], {}
    graph_valid = True

    def issue(category, code, message, file="", line=0):
        issues.append(
            dict(category=category, code=code, message=message, file=file, line=line)
        )

    def step(number, name, operation):
        started = perf_counter()
        before = len(issues)
        operation()
        steps.append(
            dict(
                number=number,
                name=name,
                status="failed" if len(issues) > before else "passed",
                duration_ms=round((perf_counter() - started) * 1000, 3),
            )
        )

    def bounds():
        nonlocal graph_valid
        if not files or not contracts or not requirements:
            graph_valid = False
            issue(
                "system",
                "MISSING_CONTRACT",
                "files, contracts and requirements must all be nonempty",
            )
        if len(files) > 32 or sum(len(s.encode()) for s in files.values()) > 1048576:
            graph_valid = False
            issue("system", "PROJECT_SIZE", "Project exceeds 32 files or 1 MiB")
        ids = [r.get("id") for r in requirements]
        if not all(isinstance(i, str) and i for i in ids) or len(ids) != len(set(ids)):
            graph_valid = False
            issue("system", "REQUIREMENT_IDS", "Requirements need unique nonempty IDs")

    step(1, "bound_contract", bounds)
    if not graph_valid:
        return {
            "schema_version": "1.0",
            "accepted": False,
            "steps": steps,
            "issues": issues,
            "assessment": assess_attempts(
                [], coverage_complete=False, tools_ready=False, graph_valid=False
            ),
        }

    def parse():
        for file, source in files.items():
            if not file.endswith(".py"):
                continue
            try:
                tree = ast.parse(source)
                compile(tree, file, "exec")
                trees[file] = tree
            except (SyntaxError, ValueError, TypeError, RecursionError) as exc:
                issue(
                    "model_response",
                    "SYNTAX",
                    str(exc),
                    file,
                    getattr(exc, "lineno", 0) or 0,
                )

    step(2, "parse_compile", parse)

    def interfaces():
        for file, expected in contracts.items():
            tree = trees.get(file)
            if tree is None:
                issue("model_response", "MISSING_COMPONENT", file, file)
                continue
            actual = {
                n.name: n
                for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            for name, sig in expected.items():
                try:
                    node = ast.parse(sig + "\n    pass\n").body[0]
                except (SyntaxError, ValueError):
                    issue("system", "INVALID_SIGNATURE", name, file)
                    continue
                if name not in actual or ast.dump(
                    actual[name].args, include_attributes=False
                ) != ast.dump(node.args, include_attributes=False):
                    issue("model_response", "INTERFACE_MISMATCH", name, file)

    step(3, "protect_interfaces", interfaces)

    def dependencies():
        definitions = {
            f.removesuffix(".py").replace("/", "."): {
                n.name: n
                for n in t.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            }
            for f, t in trees.items()
        }
        for file, tree in trees.items():
            imported = {}
            modules = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module in definitions:
                    for a in node.names:
                        if a.name not in definitions[node.module]:
                            issue(
                                "model_response",
                                "IMPORT_MISSING",
                                f"{node.module}.{a.name}",
                                file,
                                node.lineno,
                            )
                        else:
                            imported[a.asname or a.name] = definitions[node.module][
                                a.name
                            ]
                elif isinstance(node, ast.Import):
                    for a in node.names:
                        if a.name in definitions:
                            modules[a.asname or a.name] = a.name
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                target = None
                if isinstance(node.func, ast.Name):
                    target = imported.get(node.func.id)
                elif (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in modules
                ):
                    target = definitions[modules[node.func.value.id]].get(
                        node.func.attr
                    )
                    if target is None:
                        issue(
                            "model_response",
                            "CALL_TARGET_MISSING",
                            node.func.attr,
                            file,
                            node.lineno,
                        )
                if isinstance(target, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if any(isinstance(a, ast.Starred) for a in node.args) or any(
                        k.arg is None for k in node.keywords
                    ):
                        issue(
                            "system",
                            "DYNAMIC_CALL_UNVERIFIED",
                            "Star arguments require runtime contract evidence",
                            file,
                            node.lineno,
                        )
                        continue
                    try:
                        _signature(target).bind(
                            *([None] * len(node.args)),
                            **{k.arg: None for k in node.keywords},
                        )
                    except TypeError as exc:
                        issue(
                            "model_response",
                            "CALL_SIGNATURE",
                            str(exc),
                            file,
                            node.lineno,
                        )

    step(4, "bind_component_calls", dependencies)

    def substantive():
        for file, tree in trees.items():
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and all(
                    isinstance(n, ast.Pass)
                    or isinstance(n, ast.Expr)
                    and isinstance(n.value, ast.Constant)
                    for n in node.body
                ):
                    issue("model_response", "STUB_ONLY", node.name, file, node.lineno)

    step(5, "reject_stubs", substantive)

    def imports():
        local = {f.split("/")[0].removesuffix(".py") for f in files}
        for file, tree in trees.items():
            for node in ast.walk(tree):
                names = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else []
                )
                for name in names:
                    root = name.split(".")[0]
                    if (
                        root
                        and root not in local
                        and root not in sys.stdlib_module_names
                    ):
                        issue(
                            "model_response",
                            "DEPENDENCY_UNDECLARED",
                            name,
                            file,
                            node.lineno,
                        )

    step(6, "stdlib_dependencies", imports)

    def forms():
        if rendered_html is None:
            return
        parser = Forms()
        parser.feed(rendered_html)
        for c in parser.controls:
            if c.get("type") in ("hidden", "submit", "button"):
                continue
            if not c.get("id") or c["id"] not in parser.labels:
                issue(
                    "model_response",
                    "FORM_LABEL",
                    "Control lacks an explicit associated label: " + c.get("name", ""),
                )
        for form in parser.forms:
            fields = {c.get("name"): c for c in form["controls"]}
            if form["action"] == "/tasks/save" and "task_id" not in fields:
                if not {"title", "description", "priority", "due_date"}.issubset(
                    fields
                ):
                    issue(
                        "model_response",
                        "FORM_FIELDS",
                        "Create form missing required fields",
                    )
                if "priority" in fields:
                    opts = fields["priority"].get("options", [])
                    selected = next(
                        (o.get("value") for o in opts if "selected" in o),
                        opts[0].get("value") if opts else None,
                    )
                    if selected != "medium":
                        issue(
                            "model_response",
                            "FORM_DEFAULT",
                            "Create form default priority must be medium",
                        )

    step(7, "rendered_form_contract", forms)
    coverage = []

    def requirements_gate():
        for req in requirements:
            checks = req.get("checks", [])
            if not checks:
                issue("system", "UNCOVERED_REQUIREMENT", req["id"])
            status = "passed"
            for check in checks:
                item = evidence.get(check)
                if (
                    not isinstance(item, dict)
                    or item.get("status") not in ("passed", "failed")
                    or not item.get("artifact_sha256")
                ):
                    status = "unverified"
                    issue("system", "MISSING_EVIDENCE", req["id"] + ":" + check)
                elif item.get("source_sha256") != fingerprint(files):
                    status = "unverified"
                    issue("system", "STALE_EVIDENCE", req["id"] + ":" + check)
                elif item["status"] == "failed":
                    status = "failed"
                    issue(
                        "model_response", "REQUIREMENT_FAILED", req["id"] + ":" + check
                    )
            coverage.append(
                {
                    "id": req["id"],
                    "description": req.get("description", ""),
                    "checks": checks,
                    "status": status if checks else "unverified",
                }
            )

    step(8, "requirement_evidence", requirements_gate)

    def tools():
        for check in ("typecheck", "browser_layout", "behavioral_tests"):
            item = evidence.get(check, {})
            if item.get("status") == "failed":
                issue("model_response", "QUALITY_CHECK_FAILED", check)
            elif item.get("status") != "passed" or not item.get("artifact_sha256"):
                issue("tool", "QUALITY_CHECK_UNAVAILABLE", check)

    step(9, "required_quality_tools", tools)
    result = {}

    def finalize():
        result.update(
            schema_version="1.0",
            accepted=not issues,
            issues=issues,
            coverage=coverage,
            source_sha256=fingerprint(files),
            contract_sha256=fingerprint(contracts),
            evidence_trust="caller_attested_not_execution_proof",
            assessment=assess_attempts(
                attempts or [],
                coverage_complete=all(c["status"] != "unverified" for c in coverage),
                tools_ready=not any(i["category"] == "tool" for i in issues),
                graph_valid=not any(i["category"] == "system" for i in issues),
            ),
        )

    step(10, "attribute_and_finalize", finalize)
    if not issues:
        result["assessment"] = {
            "category": "passed",
            "action": "deliver_with_declared_evidence_scope",
            "recommend_model_upgrade": False,
        }
    result["steps"] = steps
    return result
