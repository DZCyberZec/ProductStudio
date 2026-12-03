# Installation notes

This copy of the engine was created by `scripts/install_engine.py`. Its governance files were committed at installation and are pinned in `ops/installation.json`.
After editing a governance file, run `python3 scripts/regen_pins.py` here and commit the change; a mismatch makes `doctor` report the pin as not verified.
Consultations need a verified pin; structured research also needs an acceptance run of your own (`certified: true`), which is not part of the installation.
