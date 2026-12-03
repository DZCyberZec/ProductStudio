# Neutral governance templates

`scripts/install_engine.py` copies these files into a new engine home and commits them: the engine pins them (`ops/installation.json`) and reads them
at every run. They are neutral: no owner, client or project is named. Edit them in the **installed copy** to state your own rules, then run
`python3 scripts/regen_pins.py` there; never edit them in the source repository for personal use. `README.md` is not copied.

- `AGENTS.md`, `CLAUDE.md`: the engine's safety rules (level 1 of the skill's priorities). Do not weaken them to get past a block.
- `studio/OWNER.md`: your general preferences (inputs to the analysis, not binding decisions).
- `studio/DECISIONS.md`: decisions you have taken, with scope (binding only inside it).
- `studio/STRATEGY.md`: optional additions to the method in `skills/productlab/`.
- `studio/policy.json`, `projects/project-alpha|beta`, `studio/ACCEPTANCE.md`, `studio/BENCHMARK.md`: used by the acceptance fixtures and the limits of the engine.
