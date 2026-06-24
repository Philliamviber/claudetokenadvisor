# ClaudeTokenAdvisor — Machine-Readable Feature Export

> Purpose: Give this file to Claude or another coding agent as a structured implementation brief for expanding ClaudeTokenAdvisor from a usage dashboard into an advisor/recommendation engine.

---

## Agent Instruction

```yaml
agent_instruction:
  role: "Senior product engineer + data analyst"
  objective: "Implement advisor-grade usage analytics for ClaudeTokenAdvisor."
  desired_behavior:
    - "Prefer actionable recommendations over passive charts."
    - "Every metric should answer: keep going, compact, clear, split, switch model, reduce agents, or stop automation."
    - "All notional cost fields are estimates unless reconciled to official provider billing."
    - "Never treat local telemetry as authoritative for account limits."
    - "Use official Claude/Anthropic usage panels as source of truth for actual limits when available."
  implementation_priority:
    - "Weekly burn forecast"
    - "Session risk score"
    - "Subagent multiplier chart"
    - "Context bloat warnings"
    - "Compact/clear recommendation engine"
    - "Cost by repo/branch"
    - "Agent ROI ranking"
    - "Runaway loop detector"
    - "Cost per artifact/output"
    - "Per-repo and per-automation budget caps"
```

---

## Canonical Feature Specification

```yaml
features:
  - id: weekly_burn_forecast
    title: "Weekly Usage Prediction"
    category: "forecasting"
    priority: "P0"
    user_value: "Predict whether the user is likely to run into weekly limits before reset."
    inputs:
      - current_weekly_usage_percent
      - current_session_usage_percent
      - session_reset_eta
      - weekly_reset_eta
      - last_1h_usage_percent_delta
      - last_6h_usage_percent_delta
      - last_24h_usage_percent_delta
      - active_session_count
      - notional_cost_last_24h
    outputs:
      - projected_weekly_usage_percent
      - time_to_80_percent
      - time_to_100_percent
      - safe_remaining_budget_label
      - recommendation
    example_output:
      current_weekly_usage: "22%"
      current_24h_burn_rate: "high"
      projected_weekly_usage_if_pace_continues: "71%"
      safe_remaining_budget: "moderate"
      recommendation: "Avoid overnight subagent-heavy jobs until reset unless capped."
    decision_rules:
      - condition: "projected_weekly_usage_percent >= 80"
        severity: "warning"
        recommendation: "Reduce subagents, compact active sessions, and avoid long-context automation."
      - condition: "projected_weekly_usage_percent >= 95"
        severity: "critical"
        recommendation: "Stop non-essential automation until reset."

  - id: cost_by_repo
    title: "Cost per Repo"
    category: "attribution"
    priority: "P0"
    user_value: "Identify which local repos consume the most usage."
    inputs:
      - cwd
      - repo_name
      - branch
      - session_id
      - tokens_total
      - notional_cost
    outputs:
      - repo_cost_ranking
      - repo_token_ranking
      - repo_cost_trend
      - repo_budget_status
    example_output:
      rows:
        - repo: "aijobparser"
          notional_cost_7d: 22.80
          budget_7d: 35.00
          status: "safe"
          note: "Focused bugfix sessions are currently sustainable."
        - repo: "claudeovernight"
          notional_cost_7d: 41.25
          budget_7d: 25.00
          status: "over_budget"
          note: "Overnight orchestration is the main weekly-limit risk."

  - id: cost_by_branch
    title: "Cost per Branch"
    category: "attribution"
    priority: "P0"
    user_value: "Identify runaway feature branches or expensive repair loops."
    inputs:
      - branch
      - repo_name
      - session_id
      - tokens_total
      - notional_cost
      - event_count
    outputs:
      - branch_cost_ranking
      - branch_event_count
      - avg_cost_per_event
      - runaway_branch_flag
    example_output:
      rows:
        - repo: "aijobparser"
          branch: "fix/resume-ingestor-parse-byok"
          sessions: 5
          notional_cost: 4.82
          avg_cost_per_session: 0.96
          status: "healthy"
        - repo: "pstitb"
          branch: "HEAD"
          sessions: 8
          notional_cost: 52.80
          avg_cost_per_session: 6.60
          status: "watch"

  - id: cost_by_task_type
    title: "Cost per Task Type"
    category: "attribution"
    priority: "P1"
    user_value: "Compare planning, implementation, review, testing, docs, and release work."
    inputs:
      - prompt_text
      - session_label
      - agent_name
      - file_changes
      - command_history
      - notional_cost
    classification_strategy:
      - "Classify task type from prompt keywords, agent role, branch name, and artifacts created."
      - "Allow user override when classification is wrong."
    task_types:
      - planning
      - implementation
      - code_review
      - security_review
      - testing
      - documentation
      - release_packaging
      - debugging
      - orchestration
    example_output:
      rows:
        - task_type: "implementation"
          notional_cost_7d: 31.40
          useful_outputs: 12
          efficiency_label: "good"
        - task_type: "orchestration"
          notional_cost_7d: 48.90
          useful_outputs: 5
          efficiency_label: "needs_tighter_caps"

  - id: subagent_multiplier
    title: "Subagent Multiplier"
    category: "agent_analytics"
    priority: "P0"
    user_value: "Show how much usage increases when subagents fan out."
    inputs:
      - parent_session_id
      - subagent_session_ids
      - agent_name
      - tokens_total
      - notional_cost
    outputs:
      - total_parent_cost
      - total_subagent_cost
      - multiplier
      - fanout_count
      - top_agent_costs
    example_output:
      prompt: "This one prompt created 5 subagent chains and multiplied total usage by 3.8x."
      fanout_tree:
        root: "Main Claude session"
        children:
          - agent: "implementation-lead"
            tokens: 14200
          - agent: "implementer"
            tokens: 88700
          - agent: "code-reviewer"
            tokens: 42100
          - agent: "test-engineer"
            tokens: 25500
          - agent: "tech-writer"
            tokens: 17800
    decision_rules:
      - condition: "multiplier >= 3"
        severity: "warning"
        recommendation: "Use fewer subagents or require explicit subagent budget caps."
      - condition: "fanout_count >= 6"
        severity: "warning"
        recommendation: "Split the prompt into staged tasks rather than one broad multi-agent run."

  - id: context_bloat_tracker
    title: "Context Bloat Tracker"
    category: "context_management"
    priority: "P0"
    user_value: "Warn when long context is making every follow-up expensive."
    inputs:
      - timestamp
      - session_id
      - context_tokens_estimate
      - input_tokens
      - output_tokens
      - cache_read_tokens
      - cache_write_tokens
    thresholds:
      healthy_under_tokens: 50000
      caution_tokens: 100000
      compact_recommended_tokens: 150000
      critical_tokens: 180000
    example_output:
      rows:
        - time: "9:00 PM"
          context_size: 22000
          advisor_note: "Healthy"
        - time: "9:30 PM"
          context_size: 79000
          advisor_note: "Fine"
        - time: "10:15 PM"
          context_size: 136000
          advisor_note: "Consider compact soon"
        - time: "10:45 PM"
          context_size: 171000
          advisor_note: "Compact strongly recommended"
        - time: "11:05 PM"
          context_size: 190000
          advisor_note: "Clear or split task"
      summary: "Cost per prompt increased 4.2x as context grew."
    decision_rules:
      - condition: "context_tokens_estimate >= 150000"
        severity: "warning"
        recommendation: "Run /compact before continuing."
      - condition: "context_tokens_estimate >= 180000"
        severity: "critical"
        recommendation: "Clear the session or split the task into a new focused session."

  - id: compact_recommendation_score
    title: "Compact Recommendation Score"
    category: "context_management"
    priority: "P0"
    user_value: "Give a direct recommendation when compacting would save usage."
    inputs:
      - context_tokens_estimate
      - recent_prompt_costs
      - repeated_context_ratio
      - active_task_continuity_score
      - unsaved_work_detected
    outputs:
      - compact_score_0_to_100
      - estimated_savings_percent
      - compact_now_boolean
      - user_message
    example_output:
      compact_score: 86
      estimated_savings_if_continued: "35-55%"
      compact_now: true
      user_message: "Compact now: session is above 150k context and still active."

  - id: clear_session_recommendation
    title: "Clear Session Recommendation"
    category: "context_management"
    priority: "P0"
    user_value: "Tell the user when a clean session is safer than continuing."
    inputs:
      - topic_shift_score
      - repo_changed_boolean
      - branch_changed_boolean
      - task_type_changed_boolean
      - context_tokens_estimate
      - prior_errors_still_relevant_boolean
    outputs:
      - clear_recommended_boolean
      - reason
      - suggested_handoff_file
    example_output:
      clear_recommended: true
      reason: "Topic changed from release planning to bugfixing while context is above 150k."
      suggested_handoff_file: "docs/session-handoff.md"

  - id: output_efficiency
    title: "Output Efficiency"
    category: "productivity"
    priority: "P1"
    user_value: "Measure tokens spent per useful artifact."
    inputs:
      - session_id
      - files_created
      - files_modified
      - tests_added
      - tests_passed
      - docs_pages_created
      - issues_created
      - prs_created
      - prs_merged
      - notional_cost
      - tokens_total
    outputs:
      - tokens_per_file_change
      - cost_per_file_change
      - cost_per_pr
      - cost_per_doc
      - productivity_label
    example_output:
      outcomes:
        - outcome: "One merged PR"
          notional_cost: 18.42
        - outcome: "One full release plan"
          notional_cost: 7.88
        - outcome: "One docs refresh"
          notional_cost: 3.21
        - outcome: "One failed local build loop"
          notional_cost: 12.77
        - outcome: "One bugfix branch"
          notional_cost: 4.92

  - id: runaway_session_detector
    title: "Runaway Session Detection"
    category: "safety"
    priority: "P0"
    user_value: "Stop high-cost loops before they burn weekly usage."
    inputs:
      - repeated_command_count
      - repeated_error_count
      - file_changes_since_last_checkpoint
      - events_since_last_file_change
      - cost_since_last_meaningful_change
      - elapsed_minutes
      - test_result_history
    outputs:
      - runaway_detected_boolean
      - loop_type
      - evidence
      - stop_recommendation
    example_output:
      detected_possible_loop:
        repeated_test_command_attempts: 5
        same_typescript_error_seen: 4
        no_file_changes_in_last_events: 20
        cost_since_last_meaningful_change: 3.84
      recommendation: "Pause. Ask for human review before continuing."
    decision_rules:
      - condition: "repeated_error_count >= 3 and file_changes_since_last_checkpoint == 0"
        severity: "critical"
        recommendation: "Stop and ask for human review."
      - condition: "cost_since_last_meaningful_change >= 2.00 and events_since_last_file_change >= 20"
        severity: "warning"
        recommendation: "Summarize the blocker and pause automation."

  - id: agent_roi_ranking
    title: "Agent ROI Ranking"
    category: "agent_analytics"
    priority: "P1"
    user_value: "Identify which agents produce useful output relative to their cost."
    inputs:
      - agent_name
      - tokens_total
      - notional_cost
      - artifacts_created
      - defects_found
      - tests_added
      - docs_created
      - human_acceptance_signal
    outputs:
      - agent_efficiency_score
      - useful_outputs_count
      - cost_per_useful_output
      - keep_reduce_disable_recommendation
    example_output:
      rows:
        - agent: "tech-writer"
          cost: "low"
          useful_outputs: "high_docs_output"
          efficiency: "great"
        - agent: "code-reviewer"
          cost: "medium"
          useful_outputs: "high_bug_finding_value"
          efficiency: "good"
        - agent: "general-purpose"
          cost: "medium"
          useful_outputs: "unclear_output"
          efficiency: "watch"
        - agent: "implementation-lead"
          cost: "high"
          useful_outputs: "mixed"
          efficiency: "needs_tighter_prompt"
        - agent: "implementer"
          cost: "high"
          useful_outputs: "high_file_changes"
          efficiency: "worth_it_when_scoped"
      recommendation: "The code-reviewer agent is efficient. The general-purpose agent is being invoked often but producing unclear value; consider disabling it in overnight runs."

  - id: cache_efficiency_score
    title: "Cache Efficiency Score"
    category: "cache_analytics"
    priority: "P1"
    user_value: "Explain whether prompt caching is helping or dragging huge stale state."
    inputs:
      - input_tokens
      - output_tokens
      - cache_read_tokens
      - cache_write_tokens
      - cache_hit_ratio
      - cache_write_spikes
      - repeated_context_ratio
    outputs:
      - cache_read_ratio
      - cache_write_spike_count
      - cache_reuse_value_label
      - cache_churn_label
      - recommendation
    example_output:
      metrics:
        cache_read_ratio: "93%"
        cache_write_ratio: "5%"
        cache_reuse_value: "good_but_heavy"
        cache_churn: "moderate"
      recommendation: "Cache read is high, which is good, but cache write also spiked during repo scans. Freeze context files and use smaller handoff summaries."

  - id: model_recommendation_history
    title: "Model Recommendation History"
    category: "model_selection"
    priority: "P1"
    user_value: "Find tasks where Opus/Sonnet/Haiku usage was mismatched to the work."
    inputs:
      - task_type
      - model_used
      - agent_name
      - prompt_complexity_score
      - code_change_complexity_score
      - architecture_decision_detected
      - notional_cost
    outputs:
      - recommended_model
      - actual_model
      - mismatch_boolean
      - potential_savings_estimate
      - recommendation
    example_output:
      rows:
        - task: "Planning"
          recommended_model: "Opus"
          actual_model: "Opus"
          advisor_note: "Good"
        - task: "Docs update"
          recommended_model: "Sonnet"
          actual_model: "Opus"
          advisor_note: "Overkill"
        - task: "Code review"
          recommended_model: "Sonnet or Opus"
          actual_model: "Sonnet"
          advisor_note: "Good"
        - task: "Simple README edit"
          recommended_model: "Haiku or Sonnet"
          actual_model: "Sonnet"
          advisor_note: "Fine"
        - task: "Repo-wide architecture review"
          recommended_model: "Opus"
          actual_model: "Sonnet"
          advisor_note: "Maybe underpowered"
      summary_examples:
        - "31% of recent Opus usage was on tasks that probably could have used Sonnet."
        - "This task is implementation-heavy. Use Sonnet unless architecture decisions are needed."

  - id: per_repo_budget_guardrails
    title: "Per-Repo Budget Guardrails"
    category: "budgeting"
    priority: "P0"
    user_value: "Prevent one repo or automation from consuming the whole weekly limit."
    inputs:
      - repo_name
      - daily_soft_cap_notional_cost
      - weekly_soft_cap_notional_cost
      - current_daily_notional_cost
      - current_weekly_notional_cost
      - automation_name
      - max_cost_per_automation_run
    outputs:
      - budget_status
      - remaining_budget
      - stop_conditions
      - recommendation
    example_output:
      repos:
        - repo: "aijobparser"
          daily_soft_cap: 10.00
          weekly_soft_cap: 35.00
          current_week: 22.80
          status: "safe_but_watch_overnight_jobs"
        - repo: "claudeovernight"
          max_per_overnight_run: 8.00
          stop_if_no_file_changes_after_cost: 2.00
          stop_if_context_over_tokens: 150000
          stop_if_same_error_repeats: 3
          status: "strict_caps_recommended"
```

---

## Advisor Recommendation Templates

```yaml
recommendation_templates:
  - id: compact_now
    severity: "warning"
    message: "Compact now: session is above 150k context and still active."
    trigger:
      context_tokens_estimate_gte: 150000

  - id: split_task
    severity: "warning"
    message: "Split this task: current prompt touches docs, tests, implementation, and release planning."
    trigger:
      task_type_count_gte: 3

  - id: reduce_agents
    severity: "warning"
    message: "Use fewer agents: a large share of recent usage came from subagent-heavy sessions."
    trigger:
      subagent_usage_share_gte_percent: 40

  - id: switch_to_sonnet
    severity: "info"
    message: "Switch to Sonnet: current task is implementation-heavy, not architecture-heavy."
    trigger:
      actual_model: "Opus"
      task_type: "implementation"
      architecture_decision_detected: false

  - id: stop_overnight_automation
    severity: "critical"
    message: "Stop overnight automation: recent sessions had high cost and low artifact output."
    trigger:
      high_cost_low_output_sessions_gte: 3

  - id: use_handoff_file
    severity: "info"
    message: "Use a handoff file: this session is carrying old context that should be summarized to disk."
    trigger:
      context_tokens_estimate_gte: 100000
      task_continuity_score_lte: 0.5

  - id: focused_bugfix_safe
    severity: "info"
    message: "This session is safe to continue for focused bugfixing, but do not spawn subagents. Compact within the next 2 prompts. Estimated weekly impact if you continue at this rate: +6–9%."
    trigger:
      task_type: "debugging"
      weekly_usage_percent_lte: 40
      context_tokens_estimate_gte: 120000
      subagent_fanout_count: 0
```

---

## Chart Backlog

```yaml
charts:
  - id: usage_by_hour_of_day
    title: "Usage by Hour of Day"
    priority: "P1"
    x_axis: "hour_of_day"
    y_axis: "tokens_total_or_notional_cost"
    value: "Shows when expensive runs happen."

  - id: cost_by_repo_chart
    title: "Cost by Repo"
    priority: "P0"
    x_axis: "repo_name"
    y_axis: "notional_cost"
    value: "Identifies expensive projects."

  - id: cost_by_branch_chart
    title: "Cost by Branch"
    priority: "P0"
    x_axis: "branch"
    y_axis: "notional_cost"
    value: "Identifies runaway feature branches."

  - id: tokens_by_agent_chart
    title: "Tokens by Agent"
    priority: "P0"
    x_axis: "agent_name"
    y_axis: "tokens_total"
    value: "Shows agent burn."

  - id: context_size_over_time_chart
    title: "Context Size Over Time"
    priority: "P0"
    x_axis: "timestamp"
    y_axis: "context_tokens_estimate"
    value: "Shows context bloat."

  - id: cost_per_prompt_over_time_chart
    title: "Cost per Prompt Over Time"
    priority: "P1"
    x_axis: "timestamp"
    y_axis: "notional_cost_per_prompt"
    value: "Shows when prompts get expensive."

  - id: cache_read_write_over_time_chart
    title: "Cache Read/Write Over Time"
    priority: "P1"
    x_axis: "timestamp"
    y_axis: "cache_tokens"
    series:
      - cache_read_tokens
      - cache_write_tokens
    value: "Shows caching behavior."

  - id: failed_loop_timeline_chart
    title: "Failed Loop Timeline"
    priority: "P0"
    x_axis: "timestamp"
    y_axis: "repeat_error_or_command_count"
    value: "Shows repeated errors and wasted loops."

  - id: model_usage_split_chart
    title: "Model Usage Split"
    priority: "P1"
    dimension: "model"
    metric: "tokens_total_or_notional_cost"
    value: "Shows Opus/Sonnet/Haiku mix."

  - id: artifact_output_per_session_chart
    title: "Artifact Output per Session"
    priority: "P1"
    x_axis: "session_id"
    y_axis: "artifact_count"
    value: "Shows productivity, not just cost."
```

---

## Suggested Data Model

```yaml
data_model:
  entities:
    Session:
      fields:
        - id: string
        - start_time: datetime
        - end_time: datetime
        - cwd: string
        - repo_name: string
        - branch: string
        - model: string
        - parent_session_id: string|null
        - agent_name: string|null
        - event_count: integer
        - input_tokens: integer
        - output_tokens: integer
        - cache_read_tokens: integer
        - cache_write_tokens: integer
        - total_tokens: integer
        - context_tokens_estimate: integer|null
        - notional_cost: number
        - task_type: string|null
        - risk_score: integer|null
        - productivity_score: integer|null

    Event:
      fields:
        - id: string
        - session_id: string
        - timestamp: datetime
        - event_type: string
        - command: string|null
        - error_signature: string|null
        - files_changed_count: integer
        - tokens_delta: integer
        - notional_cost_delta: number

    Artifact:
      fields:
        - id: string
        - session_id: string
        - repo_name: string
        - artifact_type: string
        - path: string
        - created_or_modified: string
        - human_value_score: integer|null

    BudgetRule:
      fields:
        - id: string
        - scope_type: repo|branch|agent|automation|global
        - scope_value: string
        - daily_soft_cap_notional_cost: number|null
        - weekly_soft_cap_notional_cost: number|null
        - max_cost_per_run: number|null
        - max_context_tokens: integer|null
        - max_repeated_errors: integer|null
        - max_no_change_cost: number|null
        - enabled: boolean

    Recommendation:
      fields:
        - id: string
        - session_id: string|null
        - created_at: datetime
        - severity: info|warning|critical
        - recommendation_type: string
        - message: string
        - evidence: object
        - acknowledged: boolean
```

---

## Scoring Models

```yaml
scoring_models:
  session_risk_score:
    output_range: "0-100"
    factors:
      - name: context_tokens_estimate
        weight: 30
        thresholds:
          - under: 50000
            points: 0
          - under: 100000
            points: 10
          - under: 150000
            points: 20
          - gte: 150000
            points: 30
      - name: subagent_fanout_count
        weight: 25
        thresholds:
          - equals: 0
            points: 0
          - lte: 2
            points: 8
          - lte: 5
            points: 18
          - gte: 6
            points: 25
      - name: repeated_error_count
        weight: 20
        thresholds:
          - equals: 0
            points: 0
          - lte: 2
            points: 8
          - gte: 3
            points: 20
      - name: cost_since_last_file_change
        weight: 15
        thresholds:
          - under: 1.00
            points: 0
          - under: 3.00
            points: 8
          - gte: 3.00
            points: 15
      - name: weekly_usage_percent
        weight: 10
        thresholds:
          - under: 50
            points: 0
          - under: 80
            points: 5
          - gte: 80
            points: 10
    labels:
      - range: "0-24"
        label: "low"
      - range: "25-49"
        label: "medium"
      - range: "50-74"
        label: "high"
      - range: "75-100"
        label: "critical"

  agent_efficiency_score:
    output_range: "0-100"
    formula_description: "Reward useful outputs and accepted changes; penalize high cost, repeated loops, and vague outputs."
    useful_output_weights:
      merged_pr: 30
      test_added: 8
      defect_found: 10
      doc_page_created: 6
      issue_created: 4
      human_accepted_output: 15
    penalties:
      high_cost_without_artifacts: -20
      repeated_error_loop: -25
      general_purpose_unclear_output: -10
```

---

## Implementation Phases

```yaml
implementation_phases:
  - phase: 1
    name: "Attribution and Forecasting"
    goals:
      - "Add cost by repo."
      - "Add cost by branch."
      - "Add weekly burn forecast."
      - "Add per-repo budget objects."
    acceptance_criteria:
      - "Dashboard shows top repos by notional cost."
      - "Dashboard shows top branches by notional cost."
      - "Dashboard displays projected weekly usage based on recent burn rate."
      - "Advisor emits at least one budget recommendation when thresholds are crossed."

  - phase: 2
    name: "Context and Cache Advice"
    goals:
      - "Add context bloat tracker."
      - "Add compact recommendation score."
      - "Add clear-session recommendation."
      - "Add cache efficiency score."
    acceptance_criteria:
      - "Advisor recommends compact above 150k context."
      - "Advisor recommends clear when topic/repo changes under high context."
      - "Cache read/write chart clearly separates read and write behavior."

  - phase: 3
    name: "Subagent and Model Optimization"
    goals:
      - "Add subagent multiplier."
      - "Add agent ROI ranking."
      - "Add model recommendation history."
    acceptance_criteria:
      - "Dashboard shows subagent fan-out tree per session."
      - "Dashboard ranks agents by estimated ROI."
      - "Advisor flags probable Opus overuse on simple tasks."

  - phase: 4
    name: "Runaway Protection and Productivity"
    goals:
      - "Add runaway session detector."
      - "Add output efficiency metrics."
      - "Add cost per successful outcome."
    acceptance_criteria:
      - "Advisor flags repeated error loops."
      - "Advisor flags high-cost sessions with no file changes."
      - "Dashboard shows cost per artifact and cost per merged PR where data is available."
```

---

## Claude Implementation Prompt

```text
You are working on ClaudeTokenAdvisor. Implement the feature specification in this markdown file.

Primary objective:
Turn the app from a passive statistics dashboard into an advisor that gives actionable recommendations: continue, compact, clear, split task, switch model, reduce subagents, or stop automation.

Constraints:
- Treat local cost and local token metrics as estimates.
- Do not claim official billing accuracy.
- Preserve existing dashboard behavior unless there is a clear reason to refactor.
- Add the smallest safe data model changes first.
- Prefer deterministic rules before ML-style inference.
- Add comments so a human can review the logic.
- Add tests for scoring thresholds and recommendation triggers.

Implementation order:
1. Add data structures/types for Session, Event, Artifact, BudgetRule, and Recommendation if missing.
2. Implement cost by repo and cost by branch aggregation.
3. Implement weekly burn forecast using recent usage windows.
4. Implement session risk score.
5. Implement context bloat thresholds and compact/clear recommendations.
6. Implement subagent multiplier and fan-out view.
7. Implement runaway loop detection.
8. Implement agent ROI ranking.
9. Implement model recommendation history.
10. Add charts and UI cards after calculations are tested.

Stop conditions:
- Stop if the same build/test/type error repeats 3 times without progress.
- Stop if a migration or schema change is needed but the current schema is unclear.
- Stop before rewriting unrelated UI.
- Stop before deleting existing telemetry fields.

Expected output:
- A short implementation plan.
- Code changes.
- Tests for scoring/recommendation logic.
- A summary of which features were completed and which remain deferred.
```

---

## Minimal JSON Export

```json
{
  "project": "ClaudeTokenAdvisor",
  "objective": "Add advisor-grade usage analytics and recommendations.",
  "top_backlog_items": [
    "weekly_burn_forecast",
    "session_risk_score",
    "subagent_multiplier_chart",
    "context_bloat_warnings",
    "compact_clear_recommendation_engine",
    "cost_by_repo_branch",
    "agent_roi_ranking",
    "runaway_loop_detector",
    "cost_per_artifact_output",
    "per_repo_automation_budget_caps"
  ],
  "core_recommendations": [
    {
      "id": "compact_now",
      "trigger": "context_tokens_estimate >= 150000",
      "message": "Compact now: session is above 150k context and still active."
    },
    {
      "id": "clear_or_split",
      "trigger": "context_tokens_estimate >= 180000 OR topic_shift_score >= 0.7",
      "message": "Clear the session or split this task into a new focused session."
    },
    {
      "id": "reduce_subagents",
      "trigger": "subagent_usage_share_percent >= 40 OR subagent_multiplier >= 3",
      "message": "Use fewer agents or cap subagent fan-out."
    },
    {
      "id": "stop_runaway_loop",
      "trigger": "repeated_error_count >= 3 AND file_changes_since_last_checkpoint == 0",
      "message": "Stop and ask for human review."
    },
    {
      "id": "switch_to_sonnet",
      "trigger": "actual_model == 'Opus' AND task_type == 'implementation' AND architecture_decision_detected == false",
      "message": "Switch to Sonnet for implementation-heavy work."
    }
  ],
  "risk_thresholds": {
    "context_tokens": {
      "healthy_under": 50000,
      "caution": 100000,
      "compact_recommended": 150000,
      "critical": 180000
    },
    "subagent_multiplier_warning": 3,
    "fanout_count_warning": 6,
    "repeated_error_critical": 3,
    "cost_since_last_change_warning": 2.0
  }
}
```
