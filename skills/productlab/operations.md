# ProductLab: engine operations

Read this file only when you are about to use the engine: a consultation with GPT, a structured research, a status, or resuming a piece of work. In a discussion you do not need it.
`PL` below is `python3 "$ENGINE/ops/productlab.py"` with `ENGINE="$PRODUCTSTUDIO_HOME"`. All paths passed to the engine (`--brief`, `--question-file`, `--context-file`, `--attach`) are
**relative to the engine root** (for example `projects/<topic>/consult/inbox/brief.json`): absolute paths or paths outside the engine are rejected and that protection is not to be bypassed. Write
those files with the write tool, not with heredocs. Engine state lives in `$ENGINE/projects/<topic>/`. The terminal is an Orca terminal created in the project workspace (`$PWD`); the engine must
not be a registered worktree. The engine neither reads nor writes the project workspace.

Status of the engine: its gates, schemas and budgets are covered by deterministic tests. A real research run calls the `codex` and `claude` CLIs with the owner's subscriptions and was certified only
in the private installation this code comes from: in a fresh copy `PL doctor` reports `certified: false` until the owner runs and approves their own acceptance run.

## 0. Choose the mode from the request
Start from the lightest one that solves the request; GPT only when its contribution is worth the call. If the request changes,
change mode and reuse what has already emerged.

| Mode | When | How it works | GPT |
|---|---|---|---|
| **Discussion** | Free exchange, ideas, questions, "what do you think" | You answer in chat, with the method and context above. No project, briefing or engine command | 0 by default (a consultation can be added at any moment, section 1b) |
| **Strategic consulting** | The independent opinion really changes an important choice or contests a conclusion, at any phase of the work | `PL consult --brief` (section 1b), iterable | 1 per turn, proportionate ceiling, never to be used up |
| **Quick research** | Narrow question, few sources, an informational result is enough | Project with `verification: "none"` and `gpt_calls: 0`: acquisition and analysis by the researcher. Outcome `delivered_unreviewed`. Requires `certified: true` | 0 |
| **In-depth research** | Important decision, several parts, verification needed | Strategy (or agreed plan), modules, consolidated independent review. Requires `certified: true` | 1-5 by size (section 2) |
| **Audit** | Critically evaluate existing material | First your own critical analysis in chat. If the decision is important, a brief with `attach` for an independent opinion | 0-1 |
| **Resume** | "Resume", "where are we" | `PL list`, `PL status`, `PL consult <topic> --show`, section 6 | 0 until something is restarted |

A research that requires independent review is never approved by you.

## 1. Check
Run `PL doctor` before starting anything that calls models. Check that `engine_home` matches
`$ENGINE` and that `pin_ok` is true: otherwise stop and say so. If the file does not exist, the engine is not installed in that
folder: stop. If `certified` is `false` you may discuss, consult GPT and prepare the briefing, but do not start **any
research**, not even the quick one (`research.run` requires `certified`): report `reason`. Acceptance consumes quota and requires a
separate, explicit authorization from the owner. Do not work around the block. Consulting requires only `pin_ok`. A
research with no GPT does not require the Codex login.

## 1b. Strategic consulting (targeted GPT, no research)
**When to involve GPT** (the value of the contribution, not saving calls): relevant economic consequences;
alternatives with hard trade-offs; reasoning that a bias of yours may distort; an independent point of view or
complementary skills are needed; the conclusion rests on contestable assumptions; disagreements or emerged facts that require
deeper study. Not for every request, nor to have your own conclusion confirmed, nor for questions you answer well on your own.

**Any phase, no pipeline.** GPT can join before research (generating opportunities, shaping the research plan), during it (a
hypothesis that the evidence has changed, a number that does not add up) or after it (contesting your conclusions), by the nature of the
uncertainty and the value the contribution adds. A first call to plan and a second to challenge is one possible arc, not a procedure:
no call is mandatory, no sequence is fixed, and a good single call beats three by habit.

**Authorization and budget.** At the first consultation of a topic propose a proportionate, reasoned ceiling (normally 1 for a
single opinion, 2 if you expect a second turn with new information, 3 only for several distinct questions; never three out of habit).
With the owner's yes, launch with `--gpt-calls N` always explicit (if you omit it the engine sets 3). From then on you handle the relevant
consultations within the ceiling, without new consent. A yes is instead always required for structured research, budget
extensions, external actions, binding commercial decisions.

**Specialist roles.** GPT is not only a reviewer: in the `question` assign it the role the question needs
(financial analyst building scenarios or the economic model, go-to-market and positioning expert, independent product
strategist, market analyst designing the research plan, devil's advocate contesting a conclusion, generator of alternatives), consistently with `methods/`. No permanent agent per role and no mandatory
call per area: the criteria and ceiling of this section apply. The engine already imposes on it not to invent data: for a role that produces figures ask for scenarios only from the inputs in `context`, with declared
assumptions. A method file is not to be attached as an instruction; summarize in `context` the criteria that are needed.
To contest a position, show it without naming whose it is and ask for the flaws, with an explicit outcome (keep it, or revise it and how): independent critique, not agreement. Do not
require consensus; judge a critique by its substance, not by whether it followed the requested form. Ask GPT also to generate (options, angles, synergies), not only to judge what exists.

**Before calling.** Write a substantial preliminary reasoning (`reasoning`), except when the value lies in the
independent generation of alternatives: then leave `reasoning` and `alternatives` empty (optional fields), so GPT is not
anchored to your recommendation; ask for options, criteria and blind spots, and only if new information emerges do a second
turn with your position. Then check the privacy of the brief (below).

**What you pass to GPT** (`brief.json`; keys `question`, `reason`, `context`, `alternatives`, `reasoning`, `open_points`, `decisions`, `attach`):
the real goal; relevant, documented context, with facts, hypotheses and assumptions labeled (up to 12000 characters; do not
paste the chat, do not cut what is needed); constraints; alternatives; preliminary reasoning if useful; assumptions and
uncertainties in `open_points`; `decisions` **only** if explicitly approved by the owner, once only (never your own
hypotheses); `attach` for the files to evaluate (copied into `inbox/`). The `question` asks for a precise contribution (generate, criticize,
choose between criteria), not a confirmation. The registry cannot yet revoke a decision: if one already recorded is wrong or
superseded, write it in `open_points` ("D2 superseded: reason") and tell the owner. The engine rejects texts that look like credentials.

Every value is **text**, except `decisions` and `attach`, which are lists of text. Minimal valid example:
`{"question": "...", "reason": "...", "context": "...", "open_points": "first doubt; second doubt"}`.
A list of lines is accepted in `alternatives`, `reasoning` and `open_points`; anything else that is not text is rejected before any call.

**Privacy.** Always pass an explicit `context` (if missing the engine resends the saved one). Before launching, reread everything that goes out: brief,
content of the `attach` files, saved `context` and decisions already recorded (`PL consult <topic> --show`): no names of people, clients or companies, identifying references, confidential
data or client materials that the contribution does not require; replace them with roles or labels. Do not pass the whole profile
nor parts of the notes folder: a relevant, anonymized professional summary. The engine's credential filter is not a
privacy check.

**Fixed procedure** (do not improvise other commands, `clear`, quoting or monitors):
1. First check the status: `PL consult <topic> --show` (skip for a new topic). If a consultation is `submitted`/`running`, wait for
   that one (point 4), do not send another.
2. Write `$ENGINE/projects/<topic>/consult/inbox/brief.json` with the write tool (content: "What you pass to GPT").
3. Launch in an Orca terminal of the project workspace, a single command:
   `orca terminal create --environment local --worktree "path:$PWD" --title "ProductLab <topic>" --command '<PL> consult <topic> --brief projects/<topic>/consult/inbox/brief.json [--gpt-calls N]' --json`
   with `<PL>` written out in full. If the folder is not an Orca workspace and the terminal cannot be created, run the same command with the shell in the
   background (same `ORCA_TERMINAL_HANDLE` as the session) and say so. Do not use another engine. Do not change account or model.
4. Wait with a single background command, which ends when **that** consultation has an outcome from the engine:
   `PL consult <topic> --wait --brief projects/<topic>/consult/inbox/brief.json`. It reads only the engine's state (identity and receipts),
   never the terminal or the provider; after 330 s it answers `in_progress` and this is not an error: repeat the same wait. A consultation lasts
   about 1-2 minutes, the timeout is 300 s.
5. Read `status` and `answer`; the full outcome is in `consult.json` and `ANSWER.md`. Exit codes: 0 completed, 2 uncertain or not
   compliant, 3 quota exhausted, 4 in progress.

**State and identity.** Every turn has an `id`, a `key` (hash of request and inputs), a time, a timeout and a receipt. An identical request already completed
returns the saved answer without using quota (`reused`). Redoing an identical consultation **at the owner's choice**: `--again`.
Never infer "interrupted" from elapsed time, from an ANSWER.md still missing, from a process not found in a listing or from a
scrollback: only the engine's state counts. `stopped_uncertain` (with `evidence`) holds only when the engine declares it, and is never
resent on your own. One submission at a time per topic: a second start while one is active answers `in_progress`.

**After the answer.** Critically compare GPT's opinion with yours: where you agree, where you do not, and why. Contest it with
reasons when you disagree, explain substantial disagreements to the owner and integrate a synthesis of your own, never GPT's text
alone: develop the strongest elements from both sides, including opportunities only one of you raised, instead of summarizing the answers. It is an **unverified opinion** and agreement between models is not proof: report it that way. Update the `context` of the next
turn (state of the discussion, not the whole answer). GPT does not remember the ChatGPT chat, it sees only what the engine
sends it. Do not ask the same question again: a second turn is made only with new information.

**GPT unavailable** (quota, error, uncertain outcome): continue the independent work yourself and say so in one line.

**Quota exhausted** (`pending`, code 3): continue the discussion and the independent work yourself. Do not check the quota at intervals,
do not start other consultations, do not change account or model. A new attempt only at the owner's request:
`--retry-quota` with the same brief. A request with different inputs replaces the suspended one.

`PL consult <topic> --show` shows context, decisions and turns with their real status, without any call.

## 2. Research project
Clarify the goal, the research question, the territory or scope, the constraints and when to consider the
result sufficient. Ask only the questions that change the briefing: a simple request does not require a
complex briefing. Then `PL list`.

- Existing project: `PL show <id>`.
- New project: write a JSON file in your temporary folder with `name`, `request` (original request,
  in the owner's words), `criteria` (1 to 8 verifiable sentences), `brief_text` (Markdown) and, only if
  agreed, `budget`. Optional: `work` (agreed plan: `objective`, `steps`, `stop_conditions`; it skips the
  call to the strategist even without modules), `verification` (`"none"` for quick research), `synthesis`
  (`true` for the base of the final synthesis). Run `PL new <id> --spec <file>`, then `PL show <id>`. An
  existing profile is never overwritten.
- The plan (`work`) is written by you and the owner approves it in the briefing: it counts as an agreed plan. If GPT
  is not needed for strategic decisions, do not call the strategist.

Pick the budget from the request, never the maximum "to be safe". Values are ceilings, not targets.

| Size | web_calls_research / correction / hard_per_call / total | total_tokens | gpt_calls |
|---|---|---|---|
| Simple: narrow question, few sources | 12 / 6 / 20 / 30 | 1000000 | 2 |
| Medium: comparing alternatives, one territory | 25 / 10 / 35 / 50 | 2000000 | 3 |
| Wide: several territories or international analysis (maximum) | 40 / 15 / 60 / 90 | 3000000 | 5 |

`gpt_calls` and `model_calls` are **global** ceilings of the run, even with several modules: the modules use the remainder
as needed and the engine always reserves the mandatory review before spending calls on corrections.
If you omit `budget` the defaults apply (`model_calls` 8, at least 2 per module; `gpt_calls` 4): for a simple request set a lower `gpt_calls` yourself. The budget never grows on its own and
is fixed at creation. With `verification: "none"` set `gpt_calls: 0` (`work` is required). A research with independent
review requires `gpt_calls` ≥ 1 (≥ number of modules). Inside a structured research run GPT is used only for the initial strategy (if there is no agreed
plan), the independent review and substantial disagreements, never for formal checks, parsing, ids, grammar.

| Complexity | How it works | gpt_calls |
|---|---|---|
| Quick | Acquisition and analysis by the researcher, no review, informational outcome | 0 |
| Simple | Agreed plan, analysis by the researcher, one final GPT review | 1-2 |
| Articulated | Strategy (or agreed plan), independent modules, consolidated review per module | 3-4 |
| Critical | Further deep dives and reviews only if justified | 5 |

## 2b. Primary sources, modules and preview
Before proposing the plan identify the relevant databases: `PL sources --tag <need> --territory <country>`
(labels: procurement, competitors, reviews, pricing, public-demand). Add the primary sources the
catalog does not cover (regulations, registers, statistics) as addresses. Do not assume the topic concerns apps,
tenders or reviews: choose sources and modules from the request.

If the request has independent parts add `modules` to the spec. Each module: `id`, `title`, `criteria`
(each criterion in one module only), `primary_sources`, `work` (it skips the strategist call),
`acquisitions` ({id, connector, params} or {id, url}), `terms` to choose the passages and an optional
`budget` (it can only narrow the global ceiling). The automatic browser is off: dynamic pages
remain static text and ANAC is a manual source (tell the owner, who consults it by hand). In
an API acquisition you can add `variants` (another language or terminology, up to 6). Example:
`ops/ACQUISITION.md`.

Then `PL acquire <id>`: it runs only the acquisitions, with no models and no quota. Read totals and gaps and fix the
queries before asking for confirmation. Zero results does not mean absence of demand. During the run the
researcher can ask the engine for omitted records or sections (`evidence_requests`, one round, read-only).

## 3. Confirmation
Show briefly: chosen mode, request, criteria, scope, output, prohibitions (no paid API,
spending, contact, publication or development), models, budget (web calls, models, tokens), how many GPT calls
are planned (`gpt_calls` ceiling, reason for each) or that there are none, and that the run consumes the subscription
quota, with at most two automatic corrections. For quick research say clearly that the result will be
**informational, not reviewed**. Ask for an explicit yes. Without a yes for this briefing, do not start.

## 4. Start
Operational runs (`start`, `resume`) refuse to run unless the process was launched from an Orca terminal
(the `ORCA_TERMINAL_HANDLE` variable is set) and the `orca` CLI is installed. This is a hard dependency
of the current engine, not an option. The run can last tens of minutes: use a visible Orca terminal created in the project
workspace (not on the engine folder, which is not a registered worktree). The terminal uses the Codex account selected in Orca: do not
change it and do not change models.

1. `orca terminal create --environment local --worktree "path:$PWD" --title "ProductLab <id>" --command '<PL> start <id> --confirm <confirm_code>' --json`
   Write `<PL>` out in full with the absolute path, with no `clear` and no additional variables. If the terminal cannot be created,
   report the error to the owner: do not look for another folder or another engine.
2. Follow progress from the engine's state, not from the terminal: `PL status <id>`. Do not repeat `start` while the run is `active`.
   Use a long background wait (a few minutes) between one reading and the next, never a continuous polling loop.

If `show` returns a different `confirm_code`, the briefing changed: go back to confirmation. Corrections and findings
pass between agents automatically: do not intervene.

## 5. Outcome
Read with `PL status <id>` and open the indicated document. Every outcome has a `kind` field with the cause: `provider_quota`,
`internal_budget`, `malformed_output`, `uncertain_outcome`, `quality_rejection`, `security_violation`,
`not_reviewed`. Report state and cause without embellishing them:

| State | What to say |
|---|---|
| `completed` | Accepted by the independent review. `REPORT.md` |
| `completed_with_notes` | Accepted with non-blocking notes, list them |
| `delivered_unreviewed` | **Informational result, NOT reviewed.** Sources verified by the engine, conclusions not validated. Never present it as verified research |
| `delivered_not_approved` | **Not approved.** `DELIVERY.md`, reason and remaining findings (`quality_rejection` or `malformed_output`) |
| `stopped_uncertain` | **Not approved**, a call ended with an uncertain outcome or an unexpected tool event. No resend, no retry |
| `budget_exhausted` | **Internal** budget exhausted, work preserved, nothing to repeat. Ask the owner whether to extend (section 6) |
| `rate_limited` | Provider quota exhausted, paused. After restoration: `PL resume <id> <run>` the same way. Do not check the quota at intervals |
| `awaiting_review` | Preliminary results **not reviewed** (GPT quota exhausted): show them as such. The other modules with an agreed plan proceed without GPT. `PL resume` when Codex is available again |
| `review_pending` | As above, for the single module with a pending review |
| `awaiting_strategy` | Module without an agreed plan and GPT unavailable: no binding strategic decision. You may prepare in chat a provisional **non-binding** plan, to be approved by the owner |
| `active` | Interrupted: `resume` reuses the answers already received and does not resend uncertain calls |

With modules the document is `MODULES.md`: report module by module. The research is approved only if all modules
are; the approved ones count for their own criteria. With `synthesis: true` you also find `SYNTHESIS.md`: the base
generated by the code that sorts the modules into verified, informational not reviewed, gaps and not approved.

**Final strategic synthesis** (only if requested): write it yourself in chat from the `SYNTHESIS.md` base and the module
documents, with four distinct blocks: verified data, hypotheses, gaps, conclusions not reviewed. The
engine's planned review already covers the run; a separate consultation (section 1b, with its own ceiling) to contest the conclusions is possible only if a real uncertainty justifies it. Do not declare it
verified if the modules are not.

A `GO` in the research is a proposal and does not authorize development. Give absolute links to the documents. Do not start a
second run to get a better verdict without the owner's request.

## 6. Resume and budget extension
- Resume: `PL list` for projects, `PL status [<id>]` for runs, `PL consult <topic> --show` for context and
  decisions, `PL memory` for the derived view of projects. Resume only the pending activity.
- Internal budget exhausted (`budget_exhausted`): propose the minimum extension and the reason. Only after an explicit yes
  from the owner: `PL extend <id> <run> --reason "..." [--model-calls N] [--gpt-calls N] [--tokens N] [--web-calls N]`, then
  `PL resume <id> <run>` in an Orca terminal (section 4). The briefing, evidence and verdicts stay unchanged,
  the research already completed and the acquisitions are not repeated. Never extend on your own.
- GPT quota exhausted during a research: the researcher's independent work continues, the rest stays waiting.
  No automatic change of account or model.
