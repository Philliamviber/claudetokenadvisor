```yaml
feature_request_pack:
  title: "ClaudeTokenAdvisor PR Orchestration Analytics Improvements"
  context:
    app: "ClaudeTokenAdvisor"
    observed_workflow:
      - "Scheduled job runs approximately 20 PR prompts."
      - "Each PR starts with /clear and a fresh Claude prompt."
      - "Most work is done by claude-sonnet-4-6."
      - "Each PR may spawn additional tool calls, review loops, and subagent work."
    observed_patterns:
      - "Initial orchestrator prompt is relatively cheap compared to total session cost."
      - "Full PR sessions are much more expensive than the initial prompt."
      - "Cache reads are high, suggesting useful context reuse."
      - "Fresh sessions create repeated cache-write costs."
      - "Some sessions have zero tokens and appear to be lifecycle or instrumentation noise."
      - "Prompt text contains mojibake/encoding artifacts such as ???."
      - "At least one PR prompt appears truncated mid-sentence."
      - "Prompt reviews score well overall, but identify repeatable prompt-quality risks."

  agent_instructions:
    role: "Feature request reviewer and product-minded engineering planner"
    task: "Review these ideas and convert them into GitHub issues, implementation tasks, or a prioritized product plan."
    constraints:
      - "Do not implement code unless explicitly asked."
      - "Preserve machine-readable structure."
      - "Prefer small, independently shippable PRs."
      - "Call out telemetry/schema changes before UI changes."
      - "Avoid bloated dashboards. Focus on actionable advisor insights."
      - "Use ASCII-safe markdown and avoid special unicode punctuation."

  feature_requests:
    - id: "FR-001"
      title: "Filter zero-token lifecycle sessions from default analytics"
      priority: "P0"
      type: "analytics_quality"
      problem: "The sessions table includes short records with 0 tokens and no cost. These likely represent /clear, startup, wrapper, or parser lifecycle events rather than real model usage."
      user_value: "Keeps cost, token, and session averages accurate."
      suggested_behavior:
        - "Default analytics should exclude sessions where tokens == 0 and cost is null or zero."
        - "Keep a separate debug metric for zero-token sessions."
        - "Expose a toggle: include lifecycle sessions."
      acceptance_criteria:
        - "Dashboard totals exclude zero-token sessions by default."
        - "A separate count shows lifecycle/empty sessions."
        - "User can include them manually if needed."
      data_fields_needed:
        - "tokens_total"
        - "notional_cost"
        - "event_count"
        - "session_type or inferred_session_type"

    - id: "FR-002"
      title: "Add PR run grouping across spawned sessions"
      priority: "P0"
      type: "orchestration_visibility"
      problem: "Each PR starts a fresh session, making it hard to understand the total cost and outcome of a 20-PR scheduled job."
      user_value: "Lets the user see total cost, runtime, success/failure, and efficiency for the full scheduled run."
      suggested_behavior:
        - "Group sessions by scheduled job id, run id, repo, branch, and PR number."
        - "Show rollup metrics for the entire orchestration run."
        - "Allow drilldown from run -> PR -> session -> prompt."
      acceptance_criteria:
        - "A 20-PR run appears as one parent run."
        - "Each PR has a child row with cost, tokens, runtime, events, review score, and status."
        - "The UI distinguishes initial prompt cost from total PR session cost."
      data_fields_needed:
        - "run_id"
        - "parent_job_id"
        - "pr_number"
        - "repo"
        - "branch"
        - "session_id"
        - "prompt_id"

    - id: "FR-003"
      title: "Show initial prompt cost versus full session cost"
      priority: "P0"
      type: "cost_explainability"
      problem: "The initial prompt may cost around $0.22, but the full PR session can cost several dollars. Users need to know where spend actually occurs."
      user_value: "Prevents users from over-optimizing prompt length when the real cost is downstream implementation loops."
      suggested_behavior:
        - "For each PR, split cost into initial prompt, tool loop, subagent review, cache read, cache write, and output."
        - "Show percentage share of total cost."
        - "Flag when initial prompt is less than 10% of full session cost."
      acceptance_criteria:
        - "Prompt detail page shows initial prompt share of total PR cost."
        - "PR rollup page shows downstream work share."
        - "Advisor can say whether to optimize prompt text or implementation loop behavior."
      data_fields_needed:
        - "initial_prompt_cost"
        - "total_session_cost"
        - "cache_read_cost"
        - "cache_write_cost"
        - "output_cost"
        - "subagent_cost"
        - "tool_loop_cost"

    - id: "FR-004"
      title: "Detect prompt encoding corruption"
      priority: "P0"
      type: "prompt_quality_gate"
      problem: "Prompt text contains ??? characters, likely from encoding or markdown templating problems. This can confuse the model and reduce task accuracy."
      user_value: "Prevents corrupted prompts from reaching Claude."
      suggested_behavior:
        - "Scan prompt text for mojibake and replacement artifacts."
        - "Detect strings such as ???, �, â, weird bullets, broken arrows, and malformed markdown."
        - "Block or warn before sending the prompt."
      acceptance_criteria:
        - "Prompt detail page highlights corrupted characters."
        - "Scheduled run can fail closed when corruption is above threshold."
        - "Advisor suggests ASCII-safe replacements."
      data_fields_needed:
        - "prompt_text"
        - "encoding_warning_count"
        - "encoding_warning_locations"
        - "safe_prompt_preview"

    - id: "FR-005"
      title: "Detect truncated PR scopes before execution"
      priority: "P0"
      type: "prompt_quality_gate"
      problem: "At least one prompt scope appears truncated mid-sentence, which can cause Claude to guess missing requirements."
      user_value: "Avoids bad PR implementations caused by incomplete task definitions."
      suggested_behavior:
        - "Detect scope bullets ending with dangling conjunctions, commas, open parentheses, or incomplete markdown."
        - "Require explicit scope completeness checks before execution."
        - "Fail closed when scope is likely truncated."
      acceptance_criteria:
        - "Prompt with incomplete scope is blocked before model call."
        - "UI shows exact suspicious line."
        - "Advisor recommends regenerating the prompt."
      data_fields_needed:
        - "prompt_text"
        - "scope_section"
        - "truncation_score"
        - "blocking_reason"

    - id: "FR-006"
      title: "Add loop budget and runaway prevention metrics"
      priority: "P0"
      type: "cost_control"
      problem: "Subagent review loops and repeated fix attempts can expand cost unpredictably."
      user_value: "Keeps scheduled runs bounded and prevents one PR from consuming too much budget."
      suggested_behavior:
        - "Track implementation-review-fix cycles per PR."
        - "Track subagent calls per PR."
        - "Warn when a PR exceeds configured loop budget."
        - "Recommend hard stops such as max 2 review-fix cycles."
      acceptance_criteria:
        - "Each PR row shows loop count."
        - "Advisor flags runaway sessions."
        - "User can configure max loops per PR run."
      recommended_defaults:
        max_fix_cycles: 2
        max_code_reviewer_calls: 1
        max_runtime_minutes_per_pr: 15
        max_notional_cost_per_pr: 6.00
      data_fields_needed:
        - "tool_call_count"
        - "subagent_call_count"
        - "fix_cycle_count"
        - "test_failure_count"
        - "runtime_minutes"
        - "notional_cost"

    - id: "FR-007"
      title: "Add cache economics panel"
      priority: "P1"
      type: "cost_explainability"
      problem: "Cache read and cache write behavior strongly affect cost, especially when every PR starts a fresh session."
      user_value: "Helps users decide whether /clear isolation is worth the repeated cache-write tax."
      suggested_behavior:
        - "Show cache hit ratio per session and per run."
        - "Show repeated cache-write cost across a scheduled job."
        - "Estimate savings from shared stable context, CLAUDE.md, or shorter per-PR prompts."
      acceptance_criteria:
        - "Dashboard shows cache read tokens, cache write tokens, and cache hit ratio."
        - "Advisor explains whether cache behavior is healthy."
        - "Advisor estimates repeated fresh-session overhead."
      data_fields_needed:
        - "cache_read_tokens"
        - "cache_write_5m_tokens"
        - "cache_write_1h_tokens"
        - "cache_read_cost"
        - "cache_write_cost"
        - "session_start_reason"

    - id: "FR-008"
      title: "Add per-PR efficiency scoring"
      priority: "P1"
      type: "advisor_scoring"
      problem: "Raw tokens and events do not clearly show whether a PR was efficient or wasteful."
      user_value: "Helps compare PRs and find expensive outliers."
      suggested_behavior:
        - "Compute an efficiency score per PR."
        - "Normalize by runtime, tokens, events, cache ratio, review score, and outcome."
        - "Identify outlier PRs that cost much more than similar PRs."
      acceptance_criteria:
        - "Each PR has an efficiency score from 1 to 10."
        - "Dashboard highlights top 3 most expensive and least efficient PRs."
        - "Advisor explains why a PR scored poorly."
      example_formula_inputs:
        - "cost_per_pr"
        - "tokens_per_pr"
        - "runtime_minutes"
        - "cache_hit_ratio"
        - "review_score"
        - "success_status"
        - "redflag_status"
        - "loop_count"

    - id: "FR-009"
      title: "Add outcome tracking for PR sessions"
      priority: "P1"
      type: "delivery_quality"
      problem: "The dashboard shows cost and tokens but does not clearly show whether the PR succeeded, failed, redflagged, or required human review."
      user_value: "Turns token analytics into delivery analytics."
      suggested_behavior:
        - "Parse machine-readable flag files such as greenflagprXX.md and redflagprXX.md."
        - "Show status per PR."
        - "Calculate cost per successful PR and cost per failed PR."
      acceptance_criteria:
        - "PR rollup shows success, redflag, blocked, or unknown."
        - "Cost per accepted PR is visible."
        - "Failed PRs are easy to inspect."
      data_fields_needed:
        - "flag_file_path"
        - "flag_status"
        - "acceptance_criteria_met"
        - "test_status"
        - "build_status"
        - "human_review_required"

    - id: "FR-010"
      title: "Add prompt quality regression checks"
      priority: "P1"
      type: "prompt_quality"
      problem: "Prompt quality issues repeat across PRs, including verbosity, repeated boilerplate, mixed acceptance criteria, and unclear gates."
      user_value: "Improves future prompt generation and reduces avoidable token waste."
      suggested_behavior:
        - "Score prompt quality using deterministic checks before optional AI review."
        - "Check for repeated boilerplate, missing scope, missing acceptance criteria, missing stop condition, encoding artifacts, and missing precondition verification."
        - "Provide rewrite suggestions."
      acceptance_criteria:
        - "Prompt page shows deterministic quality checks."
        - "AI review is optional and not required for basic warnings."
        - "Prompt quality trends are shown over time."
      checks:
        - "has_single_pr_scope"
        - "has_acceptance_criteria"
        - "has_gate_or_precondition"
        - "has_stop_condition"
        - "has_loop_budget"
        - "has_encoding_artifacts"
        - "has_truncation_risk"
        - "has_repeated_boilerplate"

    - id: "FR-011"
      title: "Add run-level budget guardrails"
      priority: "P1"
      type: "cost_control"
      problem: "A scheduled 20-PR run can consume significant notional cost before the user notices."
      user_value: "Lets users safely run overnight automation without surprise usage."
      suggested_behavior:
        - "Allow user to set max notional cost per run."
        - "Allow user to set max notional cost per PR."
        - "Stop or pause run when budget threshold is hit."
        - "Write a machine-readable stop report."
      acceptance_criteria:
        - "Run stops when configured threshold is exceeded."
        - "Stopped run clearly shows which PR caused the threshold crossing."
        - "Advisor suggests resume strategy."
      recommended_defaults:
        max_cost_per_pr: 6.00
        max_cost_per_20_pr_run: 85.00
        warn_at_percent: 75
        stop_at_percent: 100

    - id: "FR-012"
      title: "Add scheduler/run timeline visualization"
      priority: "P2"
      type: "ux"
      problem: "The session list shows individual sessions but not the overall orchestration timeline."
      user_value: "Makes it easy to see which PRs ran, how long they took, and where time was spent."
      suggested_behavior:
        - "Create a timeline view grouped by scheduled run."
        - "Show PR start/end, runtime, status, and cost."
        - "Show gaps, retries, empty sessions, and failed attempts."
      acceptance_criteria:
        - "Timeline displays all PRs in order."
        - "Empty lifecycle sessions are visually distinct."
        - "Long-running or high-cost PRs are highlighted."

    - id: "FR-013"
      title: "Add model recommendation per PR task type"
      priority: "P2"
      type: "advisor_intelligence"
      problem: "Some PRs may not need Sonnet, while some planning or deep review tasks may deserve Opus."
      user_value: "Helps users choose the right model for cost and quality."
      suggested_behavior:
        - "Classify PR type: docs, parser, UI, test, refactor, security, architecture, release."
        - "Recommend model tier by task type."
        - "Compare actual model used to recommended model."
      acceptance_criteria:
        - "Each PR has a task classification."
        - "Advisor recommends model choice."
        - "Dashboard shows potential cost savings from using cheaper models where safe."
      example_policy:
        docs_only: "haiku_or_sonnet"
        small_ui: "sonnet"
        parser_logic: "sonnet"
        security_architecture_review: "opus"
        deep_plan_review: "opus"
        simple_formatting: "haiku"

    - id: "FR-014"
      title: "Add prompt boilerplate deduplication advisor"
      priority: "P2"
      type: "token_optimization"
      problem: "Repeated process instructions appear in every PR prompt, increasing cache and prompt overhead."
      user_value: "Helps reduce token usage without weakening task quality."
      suggested_behavior:
        - "Detect repeated sections across prompts."
        - "Suggest moving stable instructions to CLAUDE.md, plan.md, or a shared prompt prefix."
        - "Estimate token savings."
      acceptance_criteria:
        - "Advisor identifies repeated prompt sections."
        - "Advisor estimates repeated token cost."
        - "Advisor suggests exact content to move into shared context."
      data_fields_needed:
        - "prompt_text"
        - "prompt_hash"
        - "repeated_section_hash"
        - "repeated_token_count"

    - id: "FR-015"
      title: "Add redflag-first failure reporting"
      priority: "P2"
      type: "operational_reliability"
      problem: "When a PR fails, the user needs a compact reason and next action, not just a long transcript."
      user_value: "Makes overnight automation review faster."
      suggested_behavior:
        - "Parse redflag files and failed acceptance criteria."
        - "Generate a short failure summary per PR."
        - "Include recommended human action."
      acceptance_criteria:
        - "Failed PRs show a one-line reason."
        - "Failed PRs link to detailed prompt/session."
        - "Run summary includes all redflags."

  recommended_next_pr_breakdown:
    - pr: 1
      title: "Normalize sessions and filter zero-token lifecycle rows"
      includes:
        - "FR-001"
      reason: "Improves accuracy of every downstream metric."

    - pr: 2
      title: "Add run_id and PR grouping model"
      includes:
        - "FR-002"
        - "FR-009"
      reason: "Creates parent-child structure needed for orchestration analytics."

    - pr: 3
      title: "Add prompt safety checks for encoding and truncation"
      includes:
        - "FR-004"
        - "FR-005"
      reason: "Prevents bad prompts from reaching Claude."

    - pr: 4
      title: "Add cost breakdown and cache economics"
      includes:
        - "FR-003"
        - "FR-007"
      reason: "Explains where cost comes from."

    - pr: 5
      title: "Add loop budget metrics and runaway warnings"
      includes:
        - "FR-006"
        - "FR-011"
      reason: "Adds cost guardrails for scheduled jobs."

    - pr: 6
      title: "Add advisor scoring and model recommendations"
      includes:
        - "FR-008"
        - "FR-010"
        - "FR-013"
        - "FR-014"
      reason: "Turns raw stats into useful guidance."

  suggested_claude_review_prompt: |
    You are reviewing a feature request pack for ClaudeTokenAdvisor.
    Convert the YAML feature_request_pack into a prioritized implementation plan.

    Requirements:
    - Preserve every feature request ID.
    - Identify dependencies between feature requests.
    - Split into small PRs.
    - Start with data/schema/instrumentation before UI.
    - Do not implement code yet.
    - Call out any missing telemetry needed.
    - Remove duplicate or low-value features.
    - Keep the final plan concise, machine-readable, and suitable for a GitHub issue.
    - Use ASCII-safe markdown only.
```
