> ILLUSTRATIVE SAMPLE OUTPUT, hand-written, not from a real run.
> It mimics the kind of information `product status` reports. Field names and values are invented for this example.

```
product p-001 "notes"      status: approved
budget: gpt_calls 3/9 used, increments 2/3 started

increment   state          review    owns
storage     implementing   pending   notes/storage/**, tests/storage/**
render      implementing   pending   notes/render/**, tests/render/**
cli         pending        -         notes/cli/**, tests/cli/**   (needs storage, render)

next action: implement  (write code in the worktree of each increment, commit, call advance again)
```
