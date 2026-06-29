STATUS: GREEN
Branch: advisor-v2 @ 6c8aca980ec8001c52121729f7e4a3ba467dbc3d
PR3 complete: flag-file parser reads first line as authoritative; pr_runs.status in {success,redflag,blocked,unknown}; GET /runs/{run_id} returns outcomes block with cost-per-outcome; 19 new tests pass; 721 total pass; issue #10 closed.
PR4 note: pr_runs.status is now semantic (success/redflag/blocked/unknown); inferred-path runs still produce status='done'; _parse_flag_file replaces _read_flag_status.
