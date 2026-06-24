# ClaudeTokenAdvisor Consolidated Plan Builder Prompt

your working repo is C:\Data\repo\claudetokenadvisor\
C:\Data\repo\claudetokenadvisor\docs is where your current documents and plans are
You are acting as a senior product architect, technical lead, token-efficiency auditor, and Claude Code workflow designer.

I have two planning sources for the ClaudeTokenAdvisor project:

1. The original agent-reviewed plan.
2. The newer advisor/trends/statistics feature export.

Your job is to merge both into one clean, optimized, implementation-ready consolidated plan.

The final plan must preserve the strongest ideas from both sources, remove duplicate or vague ideas, reduce token waste, and create a roadmap that future Claude Code agents can execute in small controlled phases.

---

## Mission

Create a consolidated plan for ClaudeTokenAdvisor that turns it from a passive usage dashboard into an active advisor.

The advisor should help answer:

- What happened?
- Why did usage spike?
- Which repo, branch, session, model, agent, or automation caused the spike?
- What is wasting tokens?
- Was the spend worth the output?
- Should I continue, compact, clear, split, pause, change models, or stop automation?
- How can future Claude Code sessions implement features without wasting context?

---

## Input Sources

Read both planning sources before writing anything.

Use these files or attached documents:

```text
<ORIGINAL_PLAN_PATH_OR_ATTACHMENT>
<NEW_TRENDS_EXPORT_PATH_OR_ATTACHMENT>
```

If filenames differ, infer the correct files from the attached context.

Do not start coding. This is a planning and consolidation task only.

---

## Required Output Files

Create or update these files:

```text
docs/plans/consolidated-advisor-plan.md
docs/plans/consolidated-advisor-backlog.json
docs/plans/consolidated-advisor-agent-prompts.md
docs/plans/consolidated-advisor-token-guardrails.md
```

Create `docs/plans/` if it does not exist.

Put the detailed work into the files, not into chat.

---

## Source Review Instructions

First, inspect both plans and extract:

* Feature ideas
* Metrics/statistics ideas
* Advisor recommendation ideas
* Chart/dashboard ideas
* Data model requirements
* Token-efficiency requirements
* Automation guardrails
* Agent workflow requirements
* Risks
* Gaps
* Duplicate ideas
* Conflicting recommendations

Then add a compact comparison section to:

```text
docs/plans/consolidated-advisor-plan.md
```

Use this structure:

```markdown
## Source Comparison

### Original Plan Strengths
...

### New Trends Plan Strengths
...

### Overlap / Duplicate Ideas
...

### Conflicts or Ambiguities
...

### Missing Pieces
...
```

Keep this section useful but not bloated.

---

## Consolidation Rules

When merging the two plans:

1. Keep the strongest version of each idea.
2. Deduplicate aggressively.
3. Merge related features under one parent capability.
4. Convert vague ideas into concrete requirements.
5. Remove filler, buzzwords, and generic "AI-powered" language.
6. Prefer deterministic logic before LLM-generated advice.
7. Prefer local-first analytics before complex ML.
8. Prioritize features by user value, token-savings impact, and implementation complexity.
9. Keep phases small enough for Claude Code to implement without giant context growth.
10. Build in stop conditions and handoff summaries for future agents.

Every feature must include:

* Purpose
* Inputs/data needed
* Output shown to user
* Recommendation logic, if applicable
* Acceptance criteria
* Priority
* Phase
* Risks or dependencies

Use these priority labels:

```text
MVP
Phase 2
Phase 3
Later / Experimental
```

---

## Required Product Capabilities

The consolidated plan must include these capabilities unless there is a strong reason to defer one.

### 1. Usage Forecasting

Include:
which repos are burning tokens
which sessions are expensive
when usage spikes happen - visuals
how much cache is being reused
whether subagents are the culprit
drill down into subagent usage and optimization graphs
* Weekly burn-rate forecast
* Session burn-rate forecast
* Time to 50%, 80%, 90%, and 100%
* Reset-aware guidance
* Safe-to-continue recommendation

Example user-facing output:

```text
Weekly usage is currently 22%.
At your current 24h pace, projected weekly usage is 71%.
Safe to continue focused bugfixing.
Avoid overnight subagent-heavy runs until reset.
```

---

### 2. Session Risk Scoring

Include a scoring system for active and recent sessions.

Signals should include:

* Context size
* Event count
* Session age
* Subagent count
* Cache write spikes
* Cost growth
* Repeated failed commands
* Same error repeated
* High cost with low artifact output
* Repo/branch budget risk

Risk levels:

```text
Low
Medium
High
Critical
```

Each score must produce a plain-English recommendation.

---

### 3. Context Bloat Tracker

Include:

* Context growth over time
* Warnings around 50k, 100k, 150k, and 180k+ context
* Cost-per-prompt increase as context grows
* Compact recommendation
* Clear-session recommendation when topic drift is detected

---

### 4. Compact / Clear Recommendation Engine

Define deterministic rules that recommend one of:

```text
Continue
Compact now
Clear after saving handoff
Split this task
Stop and ask for human review
```

Example rules:

```text
Recommend compact if context exceeds 150k and the task is still active.
Recommend clear if the user switches repo, branch, or unrelated workstream.
Recommend split if one session touches implementation, docs, testing, release planning, and security review.
Recommend pause if the same error appears 3 times.
```

---

### 5. Subagent Fan-Out and Multiplier

Include:

* Sessions with subagents vs without subagents
* Subagent multiplier estimate
* Token/cost by subagent
* Agent call tree if data supports it
* Warning when too many agents are spawned
* Recommendation to disable unnecessary agents

Example:

```text
This prompt spawned 6 subagent chains and increased estimated usage by 3.8x.
Recommendation: disable general-purpose and tech-writer for this implementation-only task.
```

---

### 6. Agent ROI Ranking

Include per-agent metrics:

* Total cost
* Tokens used
* Sessions used in
* Artifact output, if detectable
* Error loops associated with agent
* Efficiency rating
* Recommended use cases
* Agents to disable for overnight runs

---

### 7. Cost by Repo / Branch / Task Type

Include:

* Cost by repo
* Cost by branch
* Cost by task type
* Cost trend over time
* Expensive branches
* Expensive automation jobs
* Repo-level and branch-level budgets

Task types:

```text
planning
implementation
code-review
security-review
test-fix
docs
release
automation
unknown
```

---

### 8. Runaway Session / Wasted Loop Detection

Detect:

* Same command repeated multiple times
* Same error repeated multiple times
* No file changes after many events
* High cost since last meaningful artifact
* Tool loop behavior
* Agent loop behavior
* Long session with no new outcome

The app should recommend pausing or switching strategy.

Example:

```text
Detected possible loop:
- Same test command attempted 5 times
- Same TypeScript error appeared 4 times
- No file changes in last 20 events
- Cost since last meaningful change: $3.84

Recommendation: pause and ask for human review.
```

---

### 9. Model Recommendation History

Include:

* Actual model used when available
* Recommended model by task type
* Overkill detection
* Underpowered detection
* Model switch recommendation

Example:

```text
Docs-only task used Opus. Sonnet would likely have been sufficient.
```

---

### 10. Cost per Outcome / Artifact

Include:

* Cost per PR
* Cost per release plan
* Cost per docs refresh
* Cost per bugfix
* Cost per failed loop
* Cost per useful file changed, if detectable

Start simple. Do not over-engineer MVP artifact detection.

---

### 11. Budget Guardrails

Include:

* Per-session soft cap
* Per-repo daily soft cap
* Per-repo weekly soft cap
* Per-automation run cap
* Stop conditions for overnight runs
* Low-weekly-budget mode
* Warning before expensive actions

Example guardrails:

```text
Stop if session exceeds $8 notional cost.
Stop if context exceeds 150k and no compact happened.
Stop if same error appears 3 times.
Stop if no file changes after $2 of usage.
Stop if weekly usage estimate exceeds 70%.
```

---

### 12. Advisor Recommendation Feed

Create a centralized recommendation system that outputs clear actions:

```text
Compact now
Clear after saving handoff
Split this task
Disable subagents
Switch to Sonnet
Pause overnight automation
Continue safely
Review repeated error manually
```

Each recommendation must include:

* Severity
* Reason
* Evidence
* Suggested action
* Estimated benefit, if possible

---

## Required Charts and Visualizations

For each chart, define:

* Purpose
* Data needed
* MVP version
* Future enhanced version

Charts to include:

```text
Tokens over time
Notional cost over time
Cost by repo
Cost by branch
Cost by task type
Tokens by agent
Subagent multiplier
Context size over time
Cache read/write over time
Cost per prompt over time
Failed-loop timeline
Model usage split
Artifact output per session
Weekly burn forecast
Session risk history
```

---

## Data Model Requirements

Create a practical local-first data model.

Include likely entities such as:

```text
Session
PromptEvent
TokenUsage
CacheUsage
RepoUsage
BranchUsage
AgentUsage
Recommendation
BudgetPolicy
ArtifactEvent
CommandEvent
ErrorSignature
ModelUsage
TaskClassification
```

For each entity, define:

* Purpose
* Important fields
* Relationships
* MVP or future status

Do not over-engineer the schema.

---

## Required Phased Roadmap

Create a roadmap using this structure:

```markdown
## Phase 0 — Baseline Audit
Goal:
Deliverables:
Files likely touched:
Agents:
Acceptance criteria:
Stop conditions:

## Phase 1 — Core Metrics Foundation
Goal:
Deliverables:
Files likely touched:
Agents:
Acceptance criteria:
Stop conditions:

## Phase 2 — Advisor Rules Engine
Goal:
Deliverables:
Files likely touched:
Agents:
Acceptance criteria:
Stop conditions:

## Phase 3 — Risk, Forecasting, and Budget Guardrails
Goal:
Deliverables:
Files likely touched:
Agents:
Acceptance criteria:
Stop conditions:

## Phase 4 — Agent/Subagent Analytics
Goal:
Deliverables:
Files likely touched:
Agents:
Acceptance criteria:
Stop conditions:

## Phase 5 — Outcome and ROI Analytics
Goal:
Deliverables:
Files likely touched:
Agents:
Acceptance criteria:
Stop conditions:

## Phase 6 — UI Polish and Exports
Goal:
Deliverables:
Files likely touched:
Agents:
Acceptance criteria:
Stop conditions:
```

Each phase must be small enough for a focused Claude Code session.

---

## Agent Prompt Templates

In this file:

```text
docs/plans/consolidated-advisor-agent-prompts.md
```

Create reusable prompts for:

* Planner
* Implementer
* Code reviewer
* Security reviewer
* Test engineer
* Tech writer
* Token-efficiency reviewer

Each prompt must:

* Reference the canonical consolidated plan file.
* Tell the agent to read only the relevant phase section.
* Define allowed scope.
* Define files likely touched.
* Define acceptance criteria.
* Define stop conditions.
* Tell the agent not to rewrite unrelated code.
* Tell the agent not to rescan the entire repo unless needed.
* Tell the agent to write a short handoff summary when done.

Use this pattern:

```markdown
## Implementer Prompt — Phase X

Read:
- docs/plans/consolidated-advisor-plan.md
- Only the Phase X section
- Relevant source files only

Task:
...

Allowed scope:
...

Do not:
- Rewrite unrelated UI
- Change database schema unless required by this phase
- Launch unrelated refactors
- Re-read the entire repo unnecessarily
- Repeat the full plan in your response

Acceptance criteria:
...

Stop conditions:
...

Handoff:
Write a short summary to:
docs/plans/handoffs/phase-x-implementer-handoff.md
```

---

## Token Guardrails Document

In this file:

```text
docs/plans/consolidated-advisor-token-guardrails.md
```

Define rules for future Claude Code sessions.

Include:

* When to use Opus
* When to use Sonnet
* When to use a cheaper/faster model if available
* When to use subagents
* When not to use subagents
* When to compact
* When to clear
* When to split a task
* When to stop automation
* How to write handoff files
* How to avoid repeating the full plan in every prompt
* How to run overnight automations safely

Tailor the examples to ClaudeTokenAdvisor.

---

## Backlog JSON

In this file:

```text
docs/plans/consolidated-advisor-backlog.json
```

Create a machine-readable backlog.

Use this structure:

```json
{
  "id": "CTA-001",
  "title": "Weekly burn-rate forecast",
  "phase": "Phase 3",
  "priority": "MVP",
  "category": "forecasting",
  "description": "Forecast weekly usage based on recent burn rate and reset timing.",
  "user_value": "Helps the user avoid unexpectedly hitting weekly limits.",
  "data_needed": [
    "session_usage",
    "weekly_usage",
    "reset_time",
    "recent_token_rate"
  ],
  "acceptance_criteria": [
    "Shows projected weekly usage at current pace",
    "Shows time to 50%, 80%, 90%, and 100%",
    "Displays a plain-English recommendation"
  ],
  "implementation_notes": [
    "Start with deterministic calculations",
    "Do not use LLM summarization for MVP"
  ],
  "dependencies": [],
  "risk": "medium"
}
```

Requirements:

* Use stable IDs.
* Do not create duplicate backlog items.
* Keep items implementation-sized.
* Include dependencies where useful.
* Keep JSON valid.

---

## De-Slop Pass

Before finalizing, perform a cleanup pass.

Remove:

* Duplicate ideas
* Repeated acceptance criteria
* Generic filler
* Vague "AI-powered" language
* Overlapping phases
* Unbounded features
* Giant tasks
* Repo-wide scans that are not needed
* Requirements that do not produce user-visible value
* Repetition that would waste tokens in future prompts

Replace vague wording with concrete requirements.

Bad:

```text
Add smart AI insights for better usage.
```

Good:

```text
Add deterministic advisor recommendations that flag when context exceeds 150k tokens, when subagent fan-out exceeds 3 agents, or when repeated errors occur more than 3 times.
```

---

## Token-Efficient Execution Requirements

The final plan must be designed for Claude Code implementation with low token waste.

Rules:

1. Plan first, code later.
2. Work in small PR-sized chunks.
3. Do not launch all agents at once.
4. Use only the minimum required agents per phase.
5. Prefer deterministic calculations over LLM interpretation.
6. Save handoff summaries after each phase.
7. Compact before context gets too large.
8. Clear between unrelated workstreams.
9. Avoid repo-wide scans unless necessary.
10. Do not repeat the full requirements in every future task.
11. Link future agents back to canonical plan sections.
12. Keep implementation prompts verbose enough to prevent mistakes, but not bloated.

---

## Final Response Format

When finished, respond in chat with only this summary:

```markdown
# Consolidated Plan Complete

Created/updated:
- docs/plans/consolidated-advisor-plan.md
- docs/plans/consolidated-advisor-backlog.json
- docs/plans/consolidated-advisor-agent-prompts.md
- docs/plans/consolidated-advisor-token-guardrails.md

Top 10 included capabilities:
1. ...
2. ...
3. ...
4. ...
5. ...
6. ...
7. ...
8. ...
9. ...
10. ...

Major duplicates removed:
- ...

Recommended MVP sequence:
1. ...
2. ...
3. ...

Risks / assumptions:
- ...

Next suggested implementation prompt:
...
```

Do not produce a massive chat response. Put the detailed work into files.

---

## Final Quality Bar

The consolidated plan should be good enough that a fresh Claude Code session can implement it in small phases without needing this conversation history.

It should be explicit enough to prevent agent mistakes, but compact enough to avoid token waste.

Think like a product architect, a technical lead, and a token-budget auditor at the same time.

> Final step: make a final copy of the merged plan into `plan.md` in the docs folder.
