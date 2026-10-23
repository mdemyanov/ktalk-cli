# AGENTS.md — ktalk-cli

Каталог ролей и контракт вызова субагентов. Правила рассуждения и границы проекта — в `CLAUDE.md`.

<!-- nauta:managed:begin protocol=1 — блок до строки nauta:managed:end целиком перезаписывается командой /nauta:init: правка внутри него не переживает следующий прогон, свой текст держите снаружи блока. -->

## Каталог ролей

A role prompt is a universal contract **in the plugin** `nauta` that reads the local context
at runtime. The paths of the "Prompt" column live inside the plugin, not in the project
tree; per-project copies of prompts do not exist.

| Role | Command | Prompt (in the plugin) | Zone |
|---|---|---|---|
| researcher | `/nauta:research` | `agents/researcher-agent.md` | Context building: domain, competitors, foreign code. Writes no requirements and no ADRs |
| ba | `/nauta:ba` | `agents/ba-agent.md` | JTBD, FR/NFR, business rules, acceptance criteria |
| sa | `/nauta:sa` | `agents/sa-agent.md` | Components, ADRs, data models, API contracts |
| qa | `/nauta:qa --mode=author`, `--mode=runner` | `agents/qa-author-agent.md`, `agents/qa-runner-agent.md` | Test design before Dev; suite runs and failure classification |
| dev | `/nauta:dev` | `agents/dev-agent.md` | Implementation from the SA architecture via TDD |
| devops | `/nauta:devops` | `agents/devops-agent.md` | Runbook, deploy, monitoring, rollback. Optional |
| tech-writer | `/nauta:tech-writer` | `agents/tech-writer-agent.md` | Presentation for the audience. Does not change the substance |
| devsecops | `/nauta:devsecops` | `agents/devsecops-agent.md` | Secrets, SAST, supply chain. **Opt-in** |
| compliance | `/nauta:compliance` | `agents/compliance-agent.md` | Gap analysis against the **passed** standard. **Opt-in** |

Coordination is held by the main context via `/nauta:pm`; there is no `pm` subagent file —
the human gate is held only by the interactive session. Two roles are enabled by an explicit
decision, not by a guess from the topic: devsecops — in the Dev phase, on secrets, SAST and
supply-chain triggers; compliance — only when a concrete standard is named, it has no
built-in regulations of its own.

## Subagent call contract

Subagent prompts are English and every role thinks in English (Think in English); replies to
the user and `content/` files stay Russian.

Four points are mandatory in every brief:

1. **Goal** in one phrase.
2. **Input files** — paths to the context; the subagent reads them itself and does not search
   "around". One file — one executor for the time of parallel work: the intersection is
   resolved **at task issue** by an interface contract at the boundary, not by
   `git commit --only` discipline after the fact. The precedent is the lesson-journal entry
   of 2026-05-07 (W4c-A) in `nauta`, not a hypothesis.
3. **Expected artefact** — which file must appear or change.
4. **Acceptance criteria** — how to check that the task is done.

Three rules on top of these four:

- **The right to stop.** A conflict between the task and an accepted decision is not resolved
  alone: stop that branch, record both sides verbatim in the report, finish the rest.
- **A measurement instead of a carry-over.** Foreign numbers are not reused: measure
  yourself, name the command, pin the measurement to a commit inside the command itself.
- **A mutation instead of green.** Break the implementation and show the check falling. A
  test that cannot fall looks exactly like a test that passes.

**Isolation.** Parallel writing subagents in one tree produce a race: either disjoint file
lists declared in the brief, or a separate worktree for the writer. Reviewers read and work
in parallel with anyone.

## Pipeline catalogue

| Pipeline | Purpose | Command |
|---|---|---|
| project-planning | Epic orchestrator: Researcher → BA → SA → QA-author → Dev → QA-runner → acceptance | `/nauta:pipelines:project-planning <epic>` |
| ba-acceptance | Gate: checks acceptance criteria against the implementation, verdict | `/nauta:pipelines:ba-acceptance <requirement>` |
| critical-path | Epic task dependencies: the critical path | `/nauta:pipelines:critical-path <epic>` |

## Where a role writes

The three-homes rule lives in `CLAUDE.md`. Never written to `content/`: test-report,
acceptance log, round counter, stage status, epic plan, open questions, backlog items.

## Self-improvement

The lesson journal is append-only; artefacts of this class are compacted periodically; the
working sample of the procedure is the header of that very journal.

<!-- nauta:managed:end -->
