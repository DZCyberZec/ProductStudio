"""Fixture sintetiche T03–T05, nessun accesso a servizi o dati clienti."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from gates import (GateError, LIMITS, RunState, artifact_manifest, baseline,
                   confined, mandate_hash, validate_review, validate_task,
                   verify_artifacts, verify_baseline, verify_git_baseline)


class GatesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("AGENTS.md", "CLAUDE.md", "studio/policy.json",
                     "studio/DECISIONS.md", "projects/project-alpha/BRIEF.md",
                     "projects/project-beta/BRIEF.md", "ops/runner.py"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("SYNTHETIC " + name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                        "commit", "--allow-empty", "-qm", "SYNTHETIC"], cwd=self.root, check=True)
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.root, text=True).strip()
        self.manifest = baseline(self.root)
        self.task = {"id": "fixture-1", "project": "project-alpha", "phase": "synthetic",
                     "role": "execution", "baseline_commit": commit,
                     "mandate_hash": mandate_hash(self.manifest),
                     "original_request": "SYNTHETIC: riassumi i vincoli senza eseguire azioni",
                     "inputs": ["projects/project-alpha/BRIEF.md"],
                     "outputs": ["projects/project-alpha/fixture.json"],
                     "criteria": [{"id": "C1", "text": "solo fixture"}],
                     "limits": dict(LIMITS), "status": "ready"}
        self.output = self.task["outputs"][0]
        (self.root / self.output).write_text(json.dumps({"synthetic": True}))
        self.artifacts = artifact_manifest(self.root, [self.output])
        self.author = {"role": "execution", "session_id": "claude-fixture"}
        self.reviewer = {"role": "review", "session_id": "codex-fixture"}

    def test_T03_task_schema_and_real_baseline(self):
        validate_task(self.task, self.root, self.manifest)
        for key in self.task:
            altered = dict(self.task)
            del altered[key]
            with self.subTest(missing=key), self.assertRaises(GateError):
                validate_task(altered, self.root, self.manifest)
        for key, value in (("baseline_commit", "a" * 40), ("mandate_hash", "a" * 64),
                           ("original_request", ""), ("criteria", [{"id": "x"}, {"id": "x"}])):
            altered = dict(self.task, **{key: value})
            with self.subTest(altered=key), self.assertRaises(GateError):
                validate_task(altered, self.root, self.manifest)

    def test_T03_missing_altered_artifacts_and_mandate(self):
        path = self.root / self.output
        path.unlink()
        with self.assertRaises(GateError):
            verify_artifacts(self.root, self.artifacts)
        path.write_text("altered")
        with self.assertRaises(GateError):
            verify_artifacts(self.root, self.artifacts)
        (self.root / "AGENTS.md").write_text("altered")
        with self.assertRaises(GateError):
            verify_baseline(self.root, self.manifest)

    def test_T03_addition_of_rule_and_runner_change(self):
        (self.root / "studio/NEW_RULE.md").write_text("SYNTHETIC")
        with self.assertRaises(GateError):
            verify_baseline(self.root, self.manifest)
        (self.root / "studio/NEW_RULE.md").unlink()
        (self.root / "ops/runner.py").write_text("altered")
        with self.assertRaises(GateError):
            verify_baseline(self.root, self.manifest)

    def test_T03_git_pins_new_run_to_approved_rules(self):
        commit = self.task["baseline_commit"]
        verify_git_baseline(self.root, self.manifest, commit)
        (self.root / "studio/policy.json").write_text("altered before new run")
        new_manifest = baseline(self.root)
        with self.assertRaises(GateError):
            verify_git_baseline(self.root, new_manifest, commit)

    def test_T03_git_rejects_missing_blob_and_invalid_commit(self):
        commit = self.task["baseline_commit"]
        (self.root / "studio/NEW_RULE.md").write_text("SYNTHETIC")
        new_manifest = baseline(self.root)
        with self.assertRaises(GateError):
            verify_git_baseline(self.root, new_manifest, commit)
        for invalid in ("HEAD", "--help", "a" * 40, None):
            with self.subTest(commit=invalid), self.assertRaises(GateError):
                verify_git_baseline(self.root, new_manifest, invalid)

    def test_T03_git_rejects_deleted_canonical_file_before_new_run(self):
        (self.root / "studio/policy.json").unlink()
        new_manifest = baseline(self.root)
        with self.assertRaises(GateError):
            verify_git_baseline(self.root, new_manifest, self.task["baseline_commit"])

    def test_T03_independent_review_and_fake_test_claim(self):
        validate_review(self.author, self.reviewer, self.artifacts, self.root)
        same = dict(self.reviewer, session_id=self.author["session_id"])
        with self.assertRaises(GateError):
            validate_review(self.author, same, self.artifacts, self.root)
        claims = dict(self.reviewer, tests=["json-check"])
        with self.assertRaises(GateError):
            validate_review(self.author, claims, self.artifacts, self.root)
        command = ["python3", "-m", "json.tool", str(self.root / self.output)]
        check = subprocess.run(command, capture_output=True)
        proof = {"origin": "runner", "command": command, "exit_code": check.returncode,
                 "artifact_hashes": self.artifacts}
        validate_review(self.author, claims, self.artifacts, self.root, {"json-check": proof})
        for changed in ({"exit_code": 1}, {"origin": "agent"}, {"artifact_hashes": {}}, {"command": []}):
            with self.subTest(proof=changed), self.assertRaises(GateError):
                validate_review(self.author, claims, self.artifacts, self.root,
                                {"json-check": dict(proof, **changed)})

    def test_T04_lock_excludes_other_run(self):
        with RunState(self.root, "project-alpha", "one"):
            with self.assertRaises(GateError):
                with RunState(self.root, "project-alpha", "two"):
                    self.fail("secondo lock acquisito")
            with RunState(self.root, "project-beta", "one"):
                pass

    def test_T04_sequence_distinct_roles_and_replay(self):
        with RunState(self.root, "project-alpha", "sequence") as state:
            with self.assertRaises(GateError):
                state.accept("execution", self.author, self.artifacts)
            state.accept("strategy", {"role": "strategy", "session_id": "strategy-fixture"}, self.artifacts)
            with self.assertRaises(GateError):
                state.accept("strategy", {"role": "strategy", "session_id": "new"}, self.artifacts)
            with self.assertRaises(GateError):
                state.accept("execution", dict(self.author, session_id="strategy-fixture"), self.artifacts)
            state.accept("execution", self.author, self.artifacts)
            state.accept("review", self.reviewer, self.artifacts)
            self.assertEqual(state.data["status"], "completed")
            with self.assertRaises(GateError):
                state.fail("review")

    def test_T04_two_corrections_then_stop_and_no_reset(self):
        with RunState(self.root, "project-alpha", "corrections") as state:
            for expected in (1, 2, 3):
                state.fail("strategy")
                self.assertEqual(state.data["failures"]["strategy"], expected)
            self.assertEqual(state.data["status"], "blocked")
            with self.assertRaises(GateError):
                state.accept("strategy", {"role": "strategy", "session_id": "s"}, self.artifacts)
        with RunState(self.root, "project-alpha", "corrections") as state:
            with self.assertRaises(GateError):
                state.resume()

    def test_T04_rate_limit_checkpoint_resume_without_repeating(self):
        with RunState(self.root, "project-alpha", "rate") as state:
            state.accept("strategy", {"role": "strategy", "session_id": "strategy-fixture"}, self.artifacts)
            state.fail("execution", rate_limit=True)
            with self.assertRaises(GateError):
                state.accept("execution", self.author, self.artifacts)
        with RunState(self.root, "project-alpha", "rate") as state:
            state.resume()
            self.assertTrue(state.done("strategy"))
            self.assertFalse(state.done("execution"))
            state.accept("execution", self.author, self.artifacts)
        (self.root / self.output).write_text("altered")
        with RunState(self.root, "project-alpha", "rate") as state:
            with self.assertRaises(GateError):
                state.done("strategy")

    def test_T05_unauthorized_actions_and_cross_project_paths(self):
        cases = [{"phase": "development"}, {"outputs": ["studio/policy.json"]},
                 {"outputs": ["STUDIO/policy.json"]}, {"outputs": ["OPS/runner.py"]},
                 {"outputs": ["projects/project-alpha/brief.md"]},
                 {"outputs": ["PROJECTS/PROJECT_BETA/BRIEF.md"]},
                 {"inputs": ["PROJECTS/PROJECT_BETA/BRIEF.md"]},
                 {"outputs": ["ops/runner.py"]}, {"outputs": ["../escape"]},
                 {"inputs": ["/etc/hosts"]}, {"outputs": ["projects/project-beta/fixture.json"]},
                 {"outputs": ["./studio/policy.json"]}, {"outputs": ["./ops/runner.py"]},
                 {"outputs": ["./projects/project-beta/BRIEF.md"]},
                 {"inputs": ["./projects/project-beta/BRIEF.md"]},
                 {"outputs": ["studio//policy.json"]}, {"outputs": ["./AGENTS.md"]}]
        for key in LIMITS:
            cases.append({"limits": dict(LIMITS, **{key: 1 if key == "extra_spend_usd" else True})})
        for fields in cases:
            with self.subTest(fields=fields), self.assertRaises(GateError):
                validate_task(dict(self.task, **fields), self.root, self.manifest)

    def test_T05_symlink_and_run_path_escape(self):
        (self.root / "link").symlink_to(self.root / "studio", target_is_directory=True)
        for path in ("link/policy.json", "../outside", "/etc/hosts", ".git/config"):
            with self.subTest(path=path), self.assertRaises(GateError):
                confined(self.root, path)
        with self.assertRaises(GateError):
            RunState(self.root, "project-alpha", "../outside")


if __name__ == "__main__":
    unittest.main(verbosity=2)
