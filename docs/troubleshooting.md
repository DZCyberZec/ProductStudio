# Troubleshooting

Start with `python3 dev/productdev.py doctor` and `python3 ops/productlab.py doctor`; both are read-only. For the whole installation use `python3 scripts/check.py`.

| Symptom | Likely cause | What to do |
|---|---|---|
| `pin_ok: false`, "engine differs from the ProductDev pin" | A pinned file changed (including a skill or a core file) | Run the ProductDev tests; regenerate with `PD pin` only if they are green. For ProductLab, a changed pinned file needs re-certification |
| `certified: false` for ProductLab | Pin mismatch or no acceptance evidence for this pin | Expected in this public release (acceptance evidence is not shipped). Preparing briefings still works; starting does not |
| "Claude Max 5x not verified" | `claude auth status` is not a claude.ai login on `max_5x` | The code requires exactly that; see [supported-models.md](supported-models.md). Log in with the official procedure |
| "Codex ChatGPT login not verified" | `codex login status` does not say "using ChatGPT" | Sign in with the Codex CLI using a ChatGPT account |
| "Start requires a terminal in Orca" | `ORCA_TERMINAL_HANDLE` is not set | Launch from an Orca terminal |
| Exit code 3, "IN PAUSA (quota)" | Provider usage limit reached | Wait for the limit to reset, then `resume`. Nothing uncertain is resent |
| `stopped_uncertain` | A call was submitted and its outcome is unknown (for example a timeout with no output) | By design there is no automatic resend. Start an explicit new consultation if you accept another call |
| Timeout with only `turn.started` in the events | The Codex CLI produced nothing within the limit | Seen live once: an identical explicit retry completed. Raise limits only deliberately, in `ops/timeouts.json` (changes the pin) |
| "sandbox-exec not available: tests not run" | Not macOS, or `sandbox-exec` removed | `verify` fails closed. See [platforms.md](platforms.md) |
| "Possible secret at line N of the packet: nothing sent" | The scan matched | Remove the secret or exclude the file. The packet is never sent redacted |
| "Packet of N characters, limit 200000" | Too much content | Split the work. There is no truncation |
| "Dirty worktree: commit or remove …" | Uncommitted changes or stray files | Commit your files; test leftovers are tracked and tolerated |
| "Commit already verified" | `verify` repeated on the same commit | Make a new commit |
| "Level S: risk area …" | The diff touches authentication, payments, migrations, dependency manifests, etc. | Use a level M run with a `plan` consultation |
| "Port N already in use" | Something else listens on the UI port | Choose another port in the SPEC. ProductDev will not test a service it did not start |
| "Browser not configured" / "Profile already open" | No `browser.json`, or the profile is open elsewhere | `PD browser setup --profile "<name>"`; close the profile in AliasMode |
| A review cites text that is not found | The model's quotation is not in the artifact | This is a gate error, not a finding; `review` can be re-run while calls remain (3 in total) |
| Source rejected in ProductLab (403, JSON, redirect) | The independent GET failed or the format is unsupported | The run feeds the reason into a corrective attempt; JSON APIs are not accepted |

If something here does not match what you see, open an issue with the command, the exit code and the relevant `state.json` fields, with secrets and personal paths removed.
