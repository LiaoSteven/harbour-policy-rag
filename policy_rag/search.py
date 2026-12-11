from collections import Counter
import math
import re

from dataclasses import dataclass


STOP = set(
    "a an and are about be can could do does for how i in is it me much my of on or per please "
    "ride the this to tell us what when where which who will with would you".split()
)
CONCEPTS = {
    "taxi": ("cab", "cabs", "taxis", "的士", "計程車", "出租車"),
    "reimbursement": ("reimburse", "reimbursed", "refund", "expense", "claim", "報銷", "报销"),
    "limit": ("cap", "capped", "maximum", "ceiling", "上限"),
    "receipt": ("receipts", "invoice", "證明", "收據"),
    "retention": ("retain", "delete", "erase", "purge", "保留", "刪除"),
    "incident": ("breach", "compromise", "事故", "外洩"),
    "escalation": ("notify", "report", "escalate", "通報"),
    "access": ("permission", "privilege", "權限"),
    "privacy": ("personal", "pii", "個人資料"),
    "vendor": ("supplier", "third party", "供應商"),
    "meal": ("dinner", "lunch", "餐飲"),
    "deadline": ("within", "timeframe", "時限"),
    "transfer": ("remittance", "remit", "匯款"),
    "threshold": ("triggers", "cutoff", "門檻"),
    "encryption": ("encrypt", "cipher", "加密"),
    "hotel": ("hotels", "accommodation", "酒店", "旅館"),
    "overseas": ("abroad", "oversea", "海外", "境外"),
    "parking": ("泊車", "停車"),
}
CHINESE = re.compile(r"[\u3400-\u9fff]+")
ALIASES = {
    spelling: concept for concept, words in CONCEPTS.items() for spelling in (concept, *words)
}
PHRASES = re.compile("|".join(
    re.escape(spelling) for spelling in sorted(ALIASES, key=len, reverse=True)
    if " " in spelling or CHINESE.search(spelling)
))


def tokens(text):
    normalized = re.sub(r"\b(what|where|when|who|how)['’]s\b", r"\1", text.casefold())
    words = re.findall(r"[a-z]+[0-9]*|[0-9]+|[\u3400-\u9fff]+", normalized)
    result = []
    for word in words:
        if CHINESE.fullmatch(word):
            result.extend(word[index:index + 2] for index in range(max(1, len(word) - 1)))
        elif word not in STOP:
            result.append(word)
    return result


def vector(text):
    normalized = PHRASES.sub(lambda match: f" {ALIASES[match[0]]} ", text.casefold())
    counts = Counter(ALIASES.get(word, word) for word in tokens(normalized))
    weights = {word: (1.0 + math.log(count)) * (1.7 if word in CONCEPTS else 1) for word, count in counts.items()}
    norm = math.sqrt(sum(weight * weight for weight in weights.values())) or 1.0
    return {word: weight / norm for word, weight in weights.items()}


@dataclass(frozen=True)
class Chunk:
    id: str
    document: str
    section: str
    location: str
    text: str
    terms: dict[str, int]
    embedding: dict[str, float]


def bm25(query_terms, chunks):
    average = sum(sum(chunk.terms.values()) for chunk in chunks) / len(chunks)
    df = Counter(term for chunk in chunks for term in query_terms if term in chunk.terms)
    scores = {}
    for chunk in chunks:
        score = 0.0
        normalization = 1.2 * (0.25 + 0.75 * sum(chunk.terms.values()) / max(average, 1))
        for term in query_terms:
            frequency = chunk.terms.get(term, 0)
            if frequency:
                idf = math.log1p((len(chunks) - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * frequency * 2.2 / (frequency + normalization)
        scores[chunk.id] = score
    return scores


MODES = ("keyword", "vector", "hybrid", "reranked")


def retrieve(question, chunks, mode="reranked", limit=5):
    if not chunks:
        return []
    terms = set(tokens(question))
    embedding = vector(question)
    keyword = bm25(terms, chunks)
    semantic = {
        chunk.id: sum(weight * chunk.embedding.get(term, 0) for term, weight in embedding.items())
        for chunk in chunks
    }
    # Fuse ranks, not raw scores, because BM25 and cosine use different scales.
    fused = Counter()
    for scores in (keyword, semantic):
        ranking = sorted((key for key in scores if scores[key] > 0), key=lambda key: (-scores[key], key))
        fused.update({key: 1 / (60 + rank) for rank, key in enumerate(ranking[:24], 1)})

    scored = []
    for chunk in chunks:
        key = chunk.id
        if mode == "reranked" and not fused[key]:
            continue
        coverage = len(embedding.keys() & chunk.embedding.keys()) / max(1, len(embedding))
        rerank = 0.45 * coverage + 0.45 * semantic[key] + 3 * fused[key]
        score = {"keyword": keyword[key], "vector": semantic[key], "hybrid": fused[key], "reranked": rerank}[mode]
        if score > 0:
            scored.append({
                "id": key, "document": chunk.document, "section": chunk.section,
                "location": chunk.location, "text": chunk.text, "bm25": round(keyword[key], 6),
                "cosine": round(semantic[key], 6), "rrf": round(fused[key], 6),
                "coverage": round(coverage, 6), "score": round(score, 6),
            })
    return sorted(scored, key=lambda hit: (-hit["score"], -hit["cosine"], hit["id"]))[:limit]


def supported_hits(question, hits):
    query_terms = set(vector(question))
    concepts = query_terms & CONCEPTS.keys()
    min_coverage = 0.28 if CHINESE.search(question) else 0.8
    return [
        hit for hit in hits
        if hit["cosine"] >= 0.16 and hit["coverage"] >= min_coverage
        and concepts <= vector(f'{hit["section"]} {hit["text"]}').keys()
    ]
