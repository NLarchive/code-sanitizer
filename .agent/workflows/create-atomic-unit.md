# Playbook: add a unit

1. Pick the layer from the table in `AGENT.md`; if you need an import the table forbids,
   the design is wrong: introduce a port in `core/ports.py` instead.
2. Create the module or sub-package under `src/`.
3. Register it in `src/registry.json` (`id`, `layer`, `path`, `description`, `tests`).
4. Write its tests under `tests/` and list them in the registry entry.
5. Add a task to `tasks.dag.json` with a `verify` command.
6. Run the loop in `AGENT.md` (red, implement, green, gate).
