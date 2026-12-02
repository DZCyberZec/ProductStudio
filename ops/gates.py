"""Gate locali: gli agenti propongono risultati, il runner verifica le prove."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


class GateError(ValueError):
    pass


STAGES = ("strategy", "execution", "review")
PROJECT_ID = re.compile(r"[a-z][a-z0-9-]{1,40}")
# Briefs of the installation fixtures. Operational project data is hashed per run, not pinned with the engine.
FIXTURE_BRIEFS = ("projects/project-beta/BRIEF.md", "projects/project-alpha/BRIEF.md")
LIMITS = {"paid_api": False, "extra_spend_usd": 0, "external_contact": False,
          "publication": False, "outside_workspace": False}
CANONICAL_FILES = ("AGENTS.md", "CLAUDE.md", "INSTALL.md", "ops/gates.py",
                   "ops/runner.py", "ops/bridge.py", "ops/test_gates.py",
                   "ops/test_runner.py", "ops/test_bridge.py", "ops/check_install.py",
                   "ops/schemas/strategy.json", "ops/schemas/assessment.json",
                   "ops/agent-instructions.md", "ops/sources.py", "ops/test_sources.py", "ops/test_contracts.py", "ops/test_pipeline.py",
                   "ops/schemas/strategy-role.json", "ops/schemas/execution-role.json",
                   "ops/schemas/review-role.json", "ops/schemas/research-role.json", "ops/schemas/web-role.json",
                   "ops/import_proof.py", "ops/test_import_proof.py",
                   "ops/compatibility.json", "ops/timeouts.json", "ops/test_timeouts.py",
                   "ops/research.py", "ops/profiles.py", "ops/productlab.py", "ops/schemas/project-profile.json",
                   "ops/test_review_gate.py", "skills/productlab/SKILL.md")


def confined(root, name):
    root = Path(root).resolve()
    if not isinstance(name, str) or not name:
        raise GateError("percorso non valido")
    path = Path(name)
    if path.is_absolute() or not path.parts or any(p in ("..", ".git") for p in path.parts):
        raise GateError("percorso non autorizzato")
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise GateError("symlink non autorizzato")
    if not current.resolve().is_relative_to(root):
        raise GateError("percorso fuori workspace")
    return current


def known_project(root, project):
    return (isinstance(project, str) and PROJECT_ID.fullmatch(project) is not None
            and confined(root, "projects/" + project).is_dir())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def mandate_hash(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def artifact_manifest(root, paths):
    result = {}
    for name in paths:
        path = confined(root, name)
        if not path.is_file():
            raise GateError("artefatto mancante: " + name)
        result[name] = sha(path)
    if not result:
        raise GateError("manifest vuoto")
    return result


def baseline(root):
    root = Path(root).resolve()
    names = ["AGENTS.md", "CLAUDE.md"]
    names += [p.relative_to(root).as_posix() for p in sorted((root / "studio").glob("*")) if p.is_file()]
    names += [n for n in FIXTURE_BRIEFS if (root / n).exists()]
    names += [n for n in CANONICAL_FILES[2:] if (root / n).exists()]
    return artifact_manifest(root, names)


def verify_artifacts(root, manifest):
    if not isinstance(manifest, dict) or not manifest:
        raise GateError("manifest non valido")
    if artifact_manifest(root, manifest) != manifest:
        raise GateError("hash artefatti alterato")


def verify_baseline(root, manifest):
    verify_artifacts(root, manifest)
    if baseline(root) != manifest:
        raise GateError("baseline modificata")


def verify_git_baseline(root, manifest, commit):
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40,64}", commit):
        raise GateError("commit baseline non valido")
    verify_baseline(root, manifest)
    tree = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", commit],
                          cwd=root, capture_output=True, text=True)
    if tree.returncode != 0:
        raise GateError("commit baseline non disponibile")
    expected = {name for name in tree.stdout.split("\0") if name in CANONICAL_FILES
                or (name.startswith("studio/") and name.count("/") == 1)
                or name in FIXTURE_BRIEFS}
    if expected != set(manifest):
        raise GateError("elenco dei file canonici diverso dal commit approvato")
    for name, digest in manifest.items():
        blob = subprocess.run(["git", "show", f"{commit}:{name}"], cwd=root, capture_output=True)
        if blob.returncode != 0 or hashlib.sha256(blob.stdout).hexdigest() != digest:
            raise GateError("baseline diversa dal commit approvato: " + name)


def validate_task(task, root, manifest):
    required = {"id", "project", "phase", "role", "baseline_commit", "mandate_hash",
                "original_request", "inputs", "outputs", "criteria", "limits", "status"}
    if not isinstance(task, dict) or not required.issubset(task):
        raise GateError("schema task incompleto")
    if not isinstance(task["id"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", task["id"]):
        raise GateError("ID non valido")
    if not known_project(root, task["project"]) or task["phase"] not in ("synthetic", "research"):
        raise GateError("progetto o fase non autorizzati")
    if task["role"] not in STAGES or task["status"] not in ("pending", "ready"):
        raise GateError("ruolo o stato non valido")
    if not isinstance(task["original_request"], str) or not task["original_request"].strip():
        raise GateError("richiesta originale mancante")
    if task["limits"] != LIMITS or any(type(task["limits"][k]) is not type(v) for k, v in LIMITS.items()):
        raise GateError("limiti non autorizzati")
    verify_baseline(root, manifest)
    if task["mandate_hash"] != mandate_hash(manifest):
        raise GateError("hash mandato errato")
    commit = task["baseline_commit"]
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40,64}", commit):
        raise GateError("commit non valido")
    actual = subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=root, capture_output=True)
    if actual.returncode != 0:
        raise GateError("commit baseline non appartiene alla storia locale")
    criteria = task["criteria"]
    if not isinstance(criteria, list) or not criteria or any(not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"] for c in criteria):
        raise GateError("criteri mancanti")
    if len({c["id"] for c in criteria}) != len(criteria):
        raise GateError("criteri duplicati")
    for field in ("inputs", "outputs"):
        if not isinstance(task[field], list) or not task[field]:
            raise GateError("riferimenti mancanti")
        for name in task[field]:
            if not isinstance(name, str):
                raise GateError("riferimento non valido")
            path = confined(root, name)
            name = path.relative_to(Path(root).resolve()).as_posix()
            folded = name.casefold()
            if field == "inputs" and not path.is_file():
                raise GateError("input mancante")
            if field == "outputs" and (folded in {n.casefold() for n in manifest}
                                       or not name.startswith("projects/" + task["project"] + "/")):
                raise GateError("scrittura su regole o runner vietata")
            if folded.startswith("projects/") and not folded.startswith("projects/" + task["project"] + "/"):
                raise GateError("contaminazione tra progetti")


def validate_review(author_receipt, review_receipt, artifacts, root, tests=None):
    for receipt, role in ((author_receipt, "execution"), (review_receipt, "review")):
        if receipt.get("role") != role or not isinstance(receipt.get("session_id"), str) or not receipt["session_id"]:
            raise GateError("identità ruolo mancante")
    if author_receipt["session_id"] == review_receipt["session_id"]:
        raise GateError("review non indipendente")
    verify_artifacts(root, artifacts)
    for receipt in (author_receipt, review_receipt):
        claimed = receipt.get("tests", [])
        if not isinstance(claimed, list) or any(not isinstance(t, str) for t in claimed):
            raise GateError("schema prove errato")
        for name in claimed:
            evidence = (tests or {}).get(name, {})
            command = evidence.get("command")
            if evidence.get("origin") != "runner" or type(evidence.get("exit_code")) is not int or evidence["exit_code"] != 0 or not isinstance(command, list) or not command or any(not isinstance(s, str) for s in command):
                raise GateError("test senza prova del runner")
            if evidence.get("artifact_hashes") != artifacts:
                raise GateError("prova test di altra versione")


class RunState:
    """Lock per progetto e checkpoint atomico; i file degli agenti non sono stato."""

    def __init__(self, root, project, run_id):
        if not known_project(root, project) or not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", run_id):
            raise GateError("run non valido")
        self.root = Path(root).resolve()
        self.path = confined(root, f"ops/runtime/{project}/{run_id}/state.json")
        self.lock_path = confined(root, f"ops/runtime/.locks/{project}.lock")
        self.data = {"project": project, "run_id": run_id, "status": "active", "accepted": {}, "failures": {}}
        self.lock = None

    def __enter__(self):
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = self.lock_path.open("a+")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.lock.close()
            raise GateError("run concorrente per progetto") from exc
        try:
            if self.path.exists():
                self.data = json.loads(self.path.read_text())
                if self.data["project"] != self.lock_path.stem or self.data["run_id"] != self.path.parent.name:
                    raise GateError("checkpoint di altro run")
            self.save()
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *unused):
        if self.lock is not None:
            fcntl.flock(self.lock, fcntl.LOCK_UN)
            self.lock.close()
            self.lock = None

    def save(self):
        if self.lock is None:
            raise GateError("stato senza lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = confined(self.root, self.path.relative_to(self.root).as_posix() + ".tmp")
        with temp.open("w") as stream:
            json.dump(self.data, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, self.path)

    def done(self, stage):
        if stage not in STAGES:
            raise GateError("fase sconosciuta")
        if stage in self.data["accepted"]:
            verify_artifacts(self.root, self.data["accepted"][stage]["artifacts"])
            return True
        return False

    def _active(self, stage):
        if stage not in STAGES or self.data["status"] != "active":
            raise GateError("run fermo o fase sconosciuta")
        if self.done(stage):
            raise GateError("replay di fase già accettata")
        if any(s not in self.data["accepted"] for s in STAGES[:STAGES.index(stage)]):
            raise GateError("sequenza gate errata")
        for previous in self.data["accepted"]:
            self.done(previous)

    def accept(self, stage, receipt, artifacts):
        self._active(stage)
        if receipt.get("role") != stage or not isinstance(receipt.get("session_id"), str) or not receipt["session_id"]:
            raise GateError("ricevuta sessione non valida")
        if any(v["receipt"]["session_id"] == receipt["session_id"] for v in self.data["accepted"].values()):
            raise GateError("sessione condivisa tra ruoli")
        verify_artifacts(self.root, artifacts)
        self.data["accepted"][stage] = {"receipt": receipt, "artifacts": artifacts,
                                         "runner_checks": {"artifact_integrity": True,
                                                           "role_identity": True,
                                                           "distinct_session": True}}
        if stage == "review":
            self.data["status"] = "completed"
        self.save()

    def fail(self, stage, rate_limit=False):
        self._active(stage)
        if rate_limit:
            self.data["status"] = "rate_limited"
        else:
            count = self.data["failures"].get(stage, 0) + 1
            self.data["failures"][stage] = count
            if count >= 3:
                self.data["status"] = "blocked"
        self.save()

    def resume(self):
        if self.data["status"] != "rate_limited":
            raise GateError("ripresa consentita solo dal checkpoint rate limit")
        for stage in self.data["accepted"]:
            self.done(stage)
        self.data["status"] = "active"
        self.save()
