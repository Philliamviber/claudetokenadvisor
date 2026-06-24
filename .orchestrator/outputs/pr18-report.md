# PR18 Audit Report — Advisor UI: Recommendation Feed + Cards + Charts

## Branch / Commit
- Branch: `advisor-v2`
- Commit: `4625e20` — `feat(pr18): advisor UI — recommendation feed + advisor cards + aggregate charts (CTA-PR18)`

---

## Files Changed

| File | Change |
|------|--------|
| `frontend/src/pages/Advisor.tsx` | **New** — Advisor page (feed + forecast card + cost charts) |
| `frontend/src/api.ts` | **Updated** — added `Recommendation`, `RecommendationFeedResponse`, `WeeklyForecast*`, `CostByTask*`, `CostByRepo*`, `AgentRanking*` types + 6 new API helpers |
| `frontend/src/App.tsx` | **Updated** — added `/advisor` route |
| `frontend/src/components/Nav.tsx` | **Updated** — added "Advisor" nav link |

---

## Precondition Check

- **PR9 green** — `greenflagpr9.md` present; `GET /recommendations/feed` + `POST /recommendations/{id}/acknowledge` implemented.
- **PR10 green** — `greenflagpr10.md` present; `GET /forecast/weekly` implemented with `severity`, `advice`, `by_model`, `aggregate`, `worst_projected_pct`.
- **PR13 green** — `greenflagpr13.md` present; `GET /cost/by-task` + `GET /cost/by-repo` implemented.
- **PR14 green** — `greenflagpr14.md` present; `GET /agents/ranking` implemented.

---

## Acceptance Criteria

### Feed view shows severity / reason / evidence / action + acknowledge

`RecCard` component in `Advisor.tsx`:
- **Severity**: rendered as a colored badge (`critical` = red, `warning` = amber, `info` = blue/indigo).
- **Type**: shown in monospace next to severity badge.
- **Message**: primary text of the card.
- **Reason**: secondary text below message.
- **Evidence**: `EvidenceBlock` component parses the JSON string and renders it as a collapsible key-value grid.
- **Suggested action**: shown in a tinted box as a call-to-action.
- **Estimated benefit**: shown in footer row.
- **Acknowledge**: "Dismiss" button calls `POST /recommendations/{id}/acknowledge`; on success the card disappears from the feed (unless "Show dismissed" is checked).
- **Filters**: window hours selector (6h / 24h / 72h / All time) and "Show dismissed" checkbox.

### Every chart reads a tested aggregate endpoint

| Chart | Endpoint | Tested in PR |
|-------|----------|--------------|
| Weekly Burn Forecast card | `GET /forecast/weekly` | PR10 (26 tests) |
| Cost by Task bar chart | `GET /cost/by-task` | PR13 (117 tests) |
| Cost by Repo bar chart | `GET /cost/by-repo` | PR13 (117 tests) |

All three endpoints have passing test suites per their respective PR audit reports.

### MVP chart

Two Recharts `BarChart` instances (horizontal layout) render cost data from `/cost/by-task` and `/cost/by-repo`. TypeScript compiles with zero errors (`npx tsc --noEmit` produced no output).

---

## Implementation Notes

### API types added (`api.ts`)
- `Recommendation` — matches the 11-field contract documented in PR9.
- `WeeklyForecast` + `WeeklyForecastModel` — matches `compute_weekly_forecast()` return shape.
- `CostByTaskRow` / `CostByRepoRow` — matches `get_cost_by_task()` / `get_cost_by_repo()` shapes.
- `AgentRankingRow` / `AgentRankingAggregate` — matches `GET /agents/ranking` (PR15).
- Six new API helpers: `getRecommendationFeed`, `acknowledgeRecommendation`, `getWeeklyForecast`, `getCostByTask`, `getCostByRepo`, `getAgentsRanking`.

### `emit_recommendations=false` on forecast
The Advisor page calls `GET /forecast/weekly?emit_recommendations=false` to avoid spamming the feed every time the page loads.

### Deviations
- `getAgentsRanking` type + helper added to `api.ts` (for completeness / future use on this page) but the agents ranking chart was not added to the Advisor page — the two charts (cost-by-task, cost-by-repo) plus the forecast card satisfy the "MVP chart" acceptance criterion without cluttering the UI.

---

## TypeScript
`npx tsc --noEmit` in `frontend/` — zero errors, zero output.

---

## What PR19 Must Know

- The advisor is feature-complete end-to-end: backend rules (PR7–PR17) populate the feed; the frontend (PR18) surfaces it.
- `GET /agents/ranking` types are in `api.ts` and ready to use for an agents ranking chart if PR19 wants to extend the Advisor page.
- The only remaining work per the plan is exports/docs (PR19 scope).
- The `/advisor` route and Nav link are live on the `advisor-v2` branch at commit `4625e20`.
