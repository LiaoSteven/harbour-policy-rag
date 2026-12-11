# Scope and acceptance

A bilingual, local-first policy search workbench for a fictional Hong Kong operations team.

| Slice | Acceptance from the public interface |
| --- | --- |
| Ask | A staff user asks about an expense rule and sees the answer, source location, excerpt and candidate ranking. |
| Isolate | Staff cannot list, search, or reopen a restricted chunk, even when given its exact ID. An analyst can inspect it. |
| Ingest | An analyst uploads a PDF, DOCX, Markdown or TXT file, then can retrieve its passage. A repeated upload returns the existing document. |
| Abstain | A question with no matching evidence returns an abstention. Unreadable and image-only PDFs surface an actionable failure when OCR is off. |
| Evaluate | A fixed labelled set compares keyword, vector, hybrid and reranked search at the same cutoff, with authorization checks shown separately. |

A desktop reviewer starts in the two-pane answer and evidence workspace. Asking is the primary action. Analyst-only ingest is a secondary section. Evidence stays adjacent so the reviewer can verify a claim without navigating away. The palette uses warm paper and dark teal, with system sans and monospace identifiers. Pending, empty, refused, successful and failed responses each occupy the answer area.
