STATUS: GREEN
Branch: advisor-v2
SHA: 958d44c
PR2 complete — BUG-3/4/5 fixed: timestamps normalised to YYYY-MM-DDTHH:MM:SS.ffffff+00:00 at parse time; partial-line offset guard prevents event loss on append; upsert_event updates all columns; POST /ingest/force-reparse added.
PR3 (incremental rebuild + ingest lock) may proceed; see pr2-report.md §"What PR3 must know".
