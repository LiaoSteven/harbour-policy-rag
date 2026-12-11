# Harbour Policy RAG

A policy search workbench for a fictional Hong Kong operations team. Upload a policy, ask a question in English or Traditional Chinese, and inspect the answer, the cited passage and the retrieval scores.

- **Ingestion** supports PDF, DOCX, Markdown and UTF‑8 text. Native PDF extraction keeps page references and table rows. Tesseract OCR handles readable scanned pages when enabled.
- **Retrieval** combines BM25 and synonym-expanded sparse vectors using reciprocal rank fusion. A lightweight reranker scores the fused candidates. The workbench lets you compare all four modes.
- **Grounding and access** apply document permissions before ranking. Answers show the exact sources. Queries with weak evidence can abstain.
- **Evaluation** compares the same labelled cases across retrieval modes and includes an optional no-key Ragas check. See the [measured report](docs/evaluation.json).

On the included 11 answerable questions, BM25 retrieved the correct evidence in the top three for 9. Vector, hybrid and hybrid with reranking each retrieved it for all 11. All four modes abstained on the four labelled unanswerable cases. The cases are small and synthetic.

![Policy workbench showing a cited answer and retrieval evidence](docs/images/workbench.png)

## Run locally

With Docker Desktop or Docker Engine and Compose:

```sh
docker compose up --build
```

Open [localhost:8071](http://localhost:8071). The Compose build includes English and Traditional Chinese OCR. It stores the index in a named Docker volume.

With Python 3.12 on Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn policy_rag.api:create_app --factory --host 127.0.0.1 --port 8071
```

On macOS or Linux use `.venv/bin/python`. OCR in the native setup requires Tesseract and `POLICY_OCR=1`. The local API browser is at [localhost:8071/docs](http://localhost:8071/docs).

## Try a five-minute demo

1. As **Staff**, select **Taxi expenses**, then **Find answer**. The answer cites the HK$250 limit. Open the candidate ranking to inspect BM25, cosine and RRF.
2. Select **Restricted policy** as Staff, then run the same question as **Analyst**. The analyst can retrieve the internal treasury threshold.
3. As Analyst, open **Ingest a document** and upload a small policy. Ask about a distinct fact in the file, then upload the same file to see deduplication.

Demo accounts are `staff / staff-demo` and `analyst / analyst-demo`. The page switches accounts for you in demo mode.

## Verify and learn

```sh
python -m unittest discover -s tests -v
python -m policy_rag.evaluate
python -m pip install -r requirements-eval.txt
python -m policy_rag.evaluate --ragas --output docs/evaluation.json
```

[Step-by-step learning guide in Chinese](docs/LEARN.zh-CN.md) · [Acceptance criteria](SPEC.md)

Optional model synthesis uses `POLICY_LLM_MODEL`, `POLICY_LLM_API_KEY` and `POLICY_LLM_BASE_URL` with a compatible Chat Completions endpoint. The default uses local extractive answers. [Configuration and data boundaries](docs/LEARN.zh-CN.md#6-配置边界与面试解释)

This is a local portfolio deployment with synthetic policies and fixed demo identities. The included metrics describe the demo corpus. The embedding representation and reranker are transparent local baselines.
