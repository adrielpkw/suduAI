"""Hybrid product search: keyword + semantic, merged into one ranking.

score = w_semantic * S + w_keyword * K
        + bonus_exact_code   (query == SKU, ignoring case/punctuation/spaces)
        + bonus_exact_name   (query == display name, same normalisation)
        + bonus_agree        (both strategies independently found it)
        - penalty_stub       (row says "No specification recorded")

S  semantic similarity in [0,1]: TF-IDF cosine over word uni+bigrams (60%)
   and character 3-5-grams (40%) of name/code/category/description, with the
   query optionally extended by thesaurus expansions (weight ``expansion_weight``).
K  keyword score in [0,1]: idf-weighted share of query tokens found in the
   NAME + CODE (exact token 1.0, prefix/substring 0.7), scaled by how much of
   the product name the query covers (so "hex bolt m12 50" prefers the plain
   bolt over the "...HD" one); whole-query substring of the compacted
   name/code floors K at 0.85 ("wd40" finds "WD-40/400ML").

Decision (``decide``):
  top.score >= auto_min_score  AND  top.score - runner_up >= auto_margin
      -> "selected"
  any hit >= min_score         -> "needs_clarification" (top_k)
  otherwise                    -> "no_results"

Everything is deterministic and computed over all ~60 rows; there is no
candidate-retrieval stage to get wrong at this size.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from . import thesaurus
from .catalog_gateway import CatalogGateway
from .text import compact, norm, tokens as _tokens

_STUB = re.compile(r"no specification recorded", re.I)


@dataclass(frozen=True)
class SearchConfig:
    # v2 weights (see eval/run_eval.py and WRITEUP.md Q1/Q3). v1 was 0.40/0.60.
    w_semantic: float = 0.55
    w_keyword: float = 0.45
    bonus_exact_code: float = 0.30
    bonus_exact_name: float = 0.20
    bonus_agree: float = 0.10
    agree_min_semantic: float = 0.25
    agree_min_keyword: float = 0.35
    penalty_stub: float = 0.15
    min_score: float = 0.20
    auto_min_score: float = 0.65
    auto_margin: float = 0.15
    top_k: int = 5
    expansion_weight: float = 0.8
    use_thesaurus: bool = True
    canon_numbers: bool = True  # '6mm' == '6.0mm' (bug fix, not a scoring change)


@dataclass
class Hit:
    id: str
    score: float
    semantic: float
    keyword: float
    exact_code: bool = False
    exact_name: bool = False
    agree: bool = False
    stub: bool = False

    def reasons(self) -> list[str]:
        r = []
        if self.exact_code:
            r.append("exact code")
        if self.exact_name:
            r.append("exact name")
        if self.agree:
            r.append("both strategies")
        if self.stub:
            r.append("stub row")
        return r


@dataclass
class Outcome:
    status: str  # selected | needs_clarification | no_results
    query: str
    hits: list[Hit] = field(default_factory=list)  # ranked, score >= min_score
    chosen: str | None = None
    confidence: float = 0.0


class HybridSearcher:
    def __init__(self, gateway: CatalogGateway, config: SearchConfig | None = None):
        self.gw = gateway
        self.cfg = config or SearchConfig()
        self._rows = gateway.products()
        self._index_ids = [r["id"] for r in self._rows]
        self._build()

    def _tok(self, text: str, **kw: Any) -> list[str]:
        return _tokens(text, canon_numbers=self.cfg.canon_numbers, **kw)

    # ------------------------------------------------------------- indexing
    def _build(self) -> None:
        rows = self._rows
        n = len(rows)
        self._name_tok = [set(self._tok(r["name"], drop_stopwords=True)) for r in rows]
        self._code_tok = [set(self._tok(r["code"])) for r in rows]
        self._all_tok = [a | b for a, b in zip(self._name_tok, self._code_tok)]
        self._cname = [compact(r["name"]) for r in rows]
        self._ccode = [compact(r["code"]) for r in rows]
        self._stub = [bool(_STUB.search(r["description"])) for r in rows]

        df: dict[str, int] = {}
        for toks in self._all_tok:
            for t in toks:
                df[t] = df.get(t, 0) + 1
        self._df = df
        self._n = n

        word_docs = []
        char_docs = []
        for r in rows:
            toks = (
                self._tok(r["name"]) * 3
                + self._tok(r["code"]) * 2
                + self._tok(r["category"])
                + self._tok(r["description"])
            )
            word_docs.append(toks)
            char_docs.append(norm(f'{r["name"]} {r["code"]} {r["description"]}'))

        def word_analyzer(toks: list[str]) -> list[str]:
            return toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]

        self._wv = TfidfVectorizer(analyzer=word_analyzer, sublinear_tf=True)
        self._wm = self._wv.fit_transform(word_docs)
        self._cv = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        self._cm = self._cv.fit_transform(char_docs)

    def _idf(self, tok: str) -> float:
        return math.log((self._n + 1) / (self._df.get(tok, 0) + 1)) + 1.0

    # ------------------------------------------------------------- semantic
    def _semantic(self, query: str) -> np.ndarray:
        q_toks = self._tok(query)
        exp = thesaurus.expand(query) if self.cfg.use_thesaurus else []
        qw = self._wv.transform([q_toks])
        if exp:
            qw = qw + self.cfg.expansion_weight * self._wv.transform([exp])
        qw = normalize(qw)
        qc_text = norm(query + (" " + " ".join(exp) if exp else ""))
        qc = normalize(self._cv.transform([qc_text]))
        cos_w = (self._wm @ qw.T).toarray().ravel()
        cos_c = (self._cm @ qc.T).toarray().ravel()
        return np.clip(0.6 * cos_w + 0.4 * cos_c, 0.0, 1.0)

    # -------------------------------------------------------------- keyword
    def _keyword(self, query: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        q_toks = list(dict.fromkeys(self._tok(query, drop_stopwords=True))) or self._tok(query)
        cq = compact(query)
        k = np.zeros(self._n)
        ex_code = np.zeros(self._n, dtype=bool)
        ex_name = np.zeros(self._n, dtype=bool)
        if not q_toks and not cq:
            return k, ex_code, ex_name
        q_idf = {t: self._idf(t) for t in q_toks}
        q_total = sum(q_idf.values()) or 1.0

        for i in range(self._n):
            T = self._all_tok[i]
            matched_q: set[str] = set()
            got = 0.0
            for t in q_toks:
                if t in T:
                    m = 1.0
                elif len(t) >= 4 and (
                    any(len(x) >= 4 and (x.startswith(t) or t.startswith(x)) for x in T)
                    or t in self._cname[i]
                    or t in self._ccode[i]
                ):
                    m = 0.7
                else:
                    m = 0.0
                if m:
                    matched_q.add(t)
                got += q_idf[t] * m
            recall = got / q_total

            name_t = self._name_tok[i]
            if name_t:
                den = sum(self._idf(t) for t in name_t)
                num = sum(
                    self._idf(t)
                    for t in name_t
                    if t in q_toks or any(len(t) >= 4 and (t.startswith(q) or q.startswith(t)) for q in q_toks if len(q) >= 4)
                )
                precision = num / den if den else 0.0
            else:
                precision = 0.0
            score = recall * (0.75 + 0.25 * precision)

            if cq:
                if cq == self._ccode[i]:
                    ex_code[i] = True
                    score = 1.0
                elif cq == self._cname[i]:
                    ex_name[i] = True
                    score = 1.0
                elif len(cq) >= 4 and (cq in self._cname[i] or cq in self._ccode[i]):
                    score = max(score, 0.85)
                elif len(self._ccode[i]) >= 5 and self._ccode[i] in cq:
                    score = max(score, 0.9)
            k[i] = min(1.0, score)
        return k, ex_code, ex_name

    # -------------------------------------------------------------- ranking
    def rank(self, query: str, category: str | None = None) -> list[Hit]:
        cfg = self.cfg
        if not norm(query):
            return []
        cat = self.gw.resolve_category(category) if category else None
        s = self._semantic(query)
        k, ex_code, ex_name = self._keyword(query)
        hits: list[Hit] = []
        for i, row in enumerate(self._rows):
            if cat and self.gw.canonical_category(row["category"]) != cat:
                continue
            agree = bool(s[i] >= cfg.agree_min_semantic and k[i] >= cfg.agree_min_keyword)
            score = cfg.w_semantic * s[i] + cfg.w_keyword * k[i]
            score += cfg.bonus_exact_code * ex_code[i]
            score += cfg.bonus_exact_name * ex_name[i]
            score += cfg.bonus_agree * agree
            if self._stub[i] and not ex_code[i]:
                score -= cfg.penalty_stub
            score = max(0.0, float(score))
            if score <= 0:
                continue
            hits.append(
                Hit(row["id"], round(score, 4), round(float(s[i]), 4), round(float(k[i]), 4),
                    bool(ex_code[i]), bool(ex_name[i]), agree, self._stub[i])
            )
        hits.sort(key=lambda h: (-h.score, h.id))
        return hits

    def decide(self, query: str, category: str | None = None) -> Outcome:
        cfg = self.cfg
        ranked = [h for h in self.rank(query, category) if h.score >= cfg.min_score]
        if not ranked:
            return Outcome("no_results", query)
        top = ranked[0]
        runner = ranked[1].score if len(ranked) > 1 else 0.0
        # confidence = strength of the top hit, discounted when the runner-up is close
        conf = min(1.0, top.score) * min(1.0, (top.score - runner) / cfg.auto_margin)
        if top.score >= cfg.auto_min_score and (top.score - runner) >= cfg.auto_margin:
            return Outcome("selected", query, ranked[: cfg.top_k], top.id, conf)
        return Outcome("needs_clarification", query, ranked[: cfg.top_k], None, conf)

    def with_config(self, **changes: Any) -> "HybridSearcher":
        return HybridSearcher(self.gw, replace(self.cfg, **changes))
