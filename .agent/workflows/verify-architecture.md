# Playbook: verify architecture

```bash
python tools/validate_registry.py        # registry + task DAG are sound
python -m pytest -q tests/architecture   # guardian: import rules hold
python tools/smoke_units.py              # every unit's own tests
python tools/release_check.py            # full publish gate
```

All four must exit 0 before a task is marked `done`.
