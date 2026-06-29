STATUS: GREEN
Branch: advisor-v2, SHA: 5c00181
27 new tests pass; 932 total pass (0 regressions).
GET /runs/{run_id}/model-recommendations returns per_pr with task_type, recommended_model, actual_model, has_mismatch, potential_savings_usd.
Issue #14 CLOSED.
PR10: model_rec.get_run_model_recommendations(conn, run_id) importable; by-task route accepts run_id param.
