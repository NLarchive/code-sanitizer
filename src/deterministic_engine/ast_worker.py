"""Private isolated parser worker; reads JSON on stdin, never executes source."""

import ast
import hashlib
import json
import sys


def main():
    request = json.loads(sys.stdin.read())
    source = request["code"]
    try:
        tree = ast.parse(source, filename="submitted.py")
        if request["mode"] == "compile":
            compile(tree, "submitted.py", "exec", dont_inherit=True)
        fingerprint = hashlib.sha256(
            ast.dump(tree, include_attributes=False).encode()
        ).hexdigest()
        # A module consisting only of docstrings/pass is not a useful repair.
        substantive = any(
            not isinstance(node, ast.Pass)
            and not (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            )
            for node in tree.body
        )
        definitions = {}

        def collect(nodes, prefix=""):
            for node in nodes:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    signature = [
                        type(node).__name__,
                        ast.dump(node.args, include_attributes=False),
                        ast.dump(node.returns, include_attributes=False)
                        if node.returns
                        else None,
                        [
                            ast.dump(d, include_attributes=False)
                            for d in node.decorator_list
                        ],
                    ]
                    definitions[prefix + node.name] = json.dumps(signature)
                elif isinstance(node, ast.ClassDef):
                    definitions[prefix + node.name] = json.dumps(
                        [
                            "class",
                            [ast.dump(b, include_attributes=False) for b in node.bases],
                            [
                                ast.dump(k, include_attributes=False)
                                for k in node.keywords
                            ],
                            [
                                ast.dump(d, include_attributes=False)
                                for d in node.decorator_list
                            ],
                        ]
                    )
                    collect(node.body, prefix + node.name + ".")

        collect(tree.body)
        result = {
            "ok": True,
            "fingerprint": fingerprint,
            "substantive": substantive,
            "definitions": definitions,
        }
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        line = getattr(exc, "lineno", 0) or 0
        lines = source.splitlines()
        context = "\n".join(
            f"{i + 1}: {lines[i][:200]}"
            for i in range(max(0, line - 3), min(len(lines), line + 2))
        )
        result = {
            "ok": False,
            "code": type(exc).__name__,
            "message": str(exc)[:500],
            "line": line,
            "column": getattr(exc, "offset", 0) or 0,
            "context": context,
        }
    print(json.dumps(result))


if __name__ == "__main__":
    main()
