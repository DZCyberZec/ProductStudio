# Worktrees

## Stable behaviour (ProductDev S and M)

A development run never touches your main checkout.

1. You (or the coordinating Claude session) create a **dedicated worktree** from the repository, on a branch named for the run:
   `git -C <repo> worktree add -b productdev/<run> <folder> <base>`. Do not place it under the ProductDev state folder.
2. `verify` and `review` accept only the root of a worktree that:
   - is different from the main checkout and belongs to the same repository (same git common directory);
   - is clean (no uncommitted changes, no stray untracked files other than recorded test leftovers);
   - has a `HEAD` that descends from the approved base commit.
3. The first `verify` on the base commit records the baseline. Later commits are verified once each; repeating a verified commit is refused.
4. The repository root registered with `PD project --repo` must be a git root, not your home folder and not inside or around the state folder. A repository can belong to one project.
5. Nothing is merged, pushed or deleted by ProductDev. Integration is yours, after your own test and `close`.

Test commands run inside the worktree in the sandbox, with the worktree's `.git` read-only. A worktree has no dependencies installed and an empty home: if `setup` downloads packages, the SPEC must say `setup_network: true`.

## What Stable does not do

Automatic placement or reuse of folders, lifecycle classification, cleanup, an integration branch, replay of commits from parallel workers, and delivery into the main checkout. All of that belongs to the Experimental level L (`PD worktree`, `PD worktrees`, `PD deliver`, `PD paths`), documented on the `experimental` branch and not validated end to end. See [multi-agent.md](multi-agent.md).
