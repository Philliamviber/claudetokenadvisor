STATUS: GREEN
Branch: advisor-v2
SHA: 475f42e
Tests: 43 new tests pass; 595 pass in full suite (0 regressions vs prior 541+)
New modules: backend/agents.py (C6 cost ranking), backend/model_rec.py (C9 model rec)
New routes: GET /agents/ranking, GET /model-recommendations/by-task
Handoff for PR16: agent ranking roi=null deferred to PR17; model_rec exports TASK_MODEL_RECOMMENDATIONS + check_model_mismatch for any PR16 advisor rules that need model-fitness signals.
