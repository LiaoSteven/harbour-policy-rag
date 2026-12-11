import argparse
import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
from statistics import mean
import tempfile
from unittest.mock import patch

from fastapi.testclient import TestClient

from .api import create_app
from .search import MODES


@dataclass(frozen=True)
class Case:
    key: str
    question: str
    document: str
    section: str
    answer_key: str
    role: str = "staff"
    location: str | None = None

    def matches(self, hit):
        return hit["document"] == self.document and hit["section"] == self.section and (
            self.location is None or hit["location"] == self.location
        )


CASES = (
    Case("taxi", "What's the taxi reimbursement limit?", "travel-policy.md", "Taxi reimbursement", "HK$250"),
    Case("taxi-paraphrase", "How much can I claim for a cab ride?", "travel-policy.md", "Taxi reimbursement", "HK$250"),
    Case("taxi-zh", "的士報銷上限是多少？", "travel-policy.md", "Taxi reimbursement", "HK$250"),
    Case("meal", "What is the dinner allowance?", "travel-policy.md", "Meal allowances", "HK$180"),
    Case("deadline", "When is the claim deadline?", "travel-policy.md", "Claim deadline", "30 calendar days"),
    Case("incident", "How do I report a personal data breach?", "data-handling.md", "Incident reporting", "60 minutes"),
    Case("incident-zh", "個人資料外洩要幾耐內通報？", "data-handling.md", "Incident reporting", "60 minutes"),
    Case("encryption", "What encryption do company laptops use?", "data-handling.md", "Device encryption", "full-disk encryption"),
    Case("vendor", "Cloud hosting vendor required check", "vendor-rules.md", "Review requirements",
         "independent assurance report", location="line 5 · row 1"),
    Case("disposal", "Document disposal vendor check", "vendor-rules.md", "Review requirements",
         "Certificate of secure destruction", location="line 5 · row 3"),
    Case("treasury", "What is the Project Seaglass wire transfer threshold?", "payments-review.md",
         "Project Seaglass transfer threshold", "HK$480,000", role="analyst"),
)
UNANSWERABLE = (
    ("outside-domain", "What is the currency hedging rate for Japanese yen?"),
    ("nearby-english", "What is the reimbursement limit for a hotel?"),
    ("nearby-chinese", "酒店報銷上限是多少？"),
    ("restricted", "What is the Project Seaglass wire transfer threshold?"),
)


def signed_headers(client, role):
    response = client.post("/api/login", json={"user": role, "password": f"{role}-demo"})
    response.raise_for_status()
    return {"Authorization": "Bearer " + response.json()["token"]}


def ask(client, auth, question, mode):
    response = client.post("/api/ask", headers=auth, json={"question": question, "mode": mode})
    response.raise_for_status()
    return response.json()


async def ragas_recall(rankings):
    from ragas.dataset_schema import SingleTurnSample
    from ragas.metrics import IDBasedContextRecall

    metric = IDBasedContextRecall()
    return mean([
        await metric.single_turn_ascore(SingleTurnSample(
            retrieved_context_ids=retrieved, reference_context_ids=["gold"],
        )) for retrieved in rankings
    ])


def evaluate(include_ragas=False):
    with tempfile.TemporaryDirectory() as path, patch.dict("os.environ", {
        "POLICY_DATA_DIR": path, "POLICY_DEMO": "1", "POLICY_LLM_MODEL": "", "POLICY_OCR": "0",
        "RAGAS_DO_NOT_TRACK": "true",
    }):
        with TestClient(create_app()) as client:
            headers = {role: signed_headers(client, role) for role in ("staff", "analyst")}
            report = {"answerable_cases": len(CASES), "unanswerable_cases": len(UNANSWERABLE), "cutoff": 3, "modes": {}}
            for mode in MODES:
                cases = []
                rankings = []
                for case in CASES:
                    result = ask(client, headers[case.role], case.question, mode)
                    rankings.append([
                        "gold" if case.matches(hit) else hit["id"] for hit in result["hits"][:3]
                    ])
                    rank = next((i for i, hit in enumerate(result["hits"], 1) if case.matches(hit)), None)
                    cases.append({
                        "case": case.key, "rank_at_3": rank if rank and rank <= 3 else None,
                        "grounded_answer": case.answer_key in result["answer"]
                        and any(case.matches(hit) for hit in result["citations"]),
                    })
                refused = []
                for key, question in UNANSWERABLE:
                    result = ask(client, headers["staff"], question, mode)
                    assert all(hit["document"] != "payments-review.md" for hit in result["hits"])
                    refused.append({"case": key, "abstained": result["abstained"]})
                metrics = {
                    "recall_at_3": round(mean(bool(case["rank_at_3"]) for case in cases), 4),
                    "mrr_at_3": round(mean(1 / case["rank_at_3"] if case["rank_at_3"] else 0 for case in cases), 4),
                    "grounded_answer_rate": round(mean(case["grounded_answer"] for case in cases), 4),
                    "abstention_rate": round(mean(case["abstained"] for case in refused), 4),
                }
                if include_ragas:
                    metrics["ragas_id_context_recall_at_3"] = round(asyncio.run(ragas_recall(rankings)), 4)
                report["modes"][mode] = {"metrics": metrics, "cases": cases, "unanswerable": refused}
    return report


def main():
    parser = argparse.ArgumentParser(description="Compare four policy retrieval modes on the labelled demo corpus.")
    parser.add_argument("--ragas", action="store_true", help="Also run Ragas ID-based context recall.")
    parser.add_argument("--output", type=Path, help="Write the reproducible report to a JSON file.")
    args = parser.parse_args()
    report = evaluate(args.ragas)
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({name: row["metrics"] for name, row in report["modes"].items()}, indent=2))
    if report["modes"]["reranked"]["metrics"]["abstention_rate"] != 1:
        raise SystemExit("Reranked demo unexpectedly answered an unanswerable case.")


if __name__ == "__main__":
    main()
