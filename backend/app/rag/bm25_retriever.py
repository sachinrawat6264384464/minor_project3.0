import math
from typing import List, Dict, Any

try:
    from rank_bm25 import BM25Okapi
except ImportError:
    class BM25Okapi:  # Pure-Python Okapi BM25 fallback when rank_bm25 is absent
        def __init__(self, corpus: List[List[str]], k1: float = 1.5, b: float = 0.75):
            self.k1 = k1
            self.b = b
            self.corpus_size = len(corpus)
            self.doc_freqs: List[Dict[str, int]] = []
            self.idf: Dict[str, float] = {}
            self.doc_len: List[int] = []
            nd: Dict[str, int] = {}
            total_len = 0

            for doc in corpus:
                self.doc_len.append(len(doc))
                total_len += len(doc)
                freqs: Dict[str, int] = {}
                for word in doc:
                    freqs[word] = freqs.get(word, 0) + 1
                self.doc_freqs.append(freqs)
                for word in freqs:
                    nd[word] = nd.get(word, 0) + 1

            self.avgdl = total_len / self.corpus_size if self.corpus_size else 0.0
            for word, doc_count in nd.items():
                self.idf[word] = math.log(
                    (self.corpus_size - doc_count + 0.5) / (doc_count + 0.5) + 1.0
                )

        def get_scores(self, query: List[str]) -> List[float]:
            scores = [0.0] * self.corpus_size
            if not self.avgdl:
                return scores
            for q in query:
                if q not in self.idf:
                    continue
                idf = self.idf[q]
                for i in range(self.corpus_size):
                    tf = self.doc_freqs[i].get(q, 0)
                    if tf == 0:
                        continue
                    denom = tf + self.k1 * (1.0 - self.b + self.b * (self.doc_len[i] / self.avgdl))
                    scores[i] += idf * ((tf * (self.k1 + 1.0)) / denom)
            return scores

class BM25Retriever:
    def rank_chunks(self, query: str, chunks: List[Dict[str, Any]], top_k: int = 10) -> List[Dict[str, Any]]:
        """
        Rank a list of chunk dicts using BM25Okapi lexical retrieval.
        """
        if not chunks:
            return []

        tokenized_corpus = [chunk["content"].lower().split() for chunk in chunks]
        tokenized_query = query.lower().split()

        bm25 = BM25Okapi(tokenized_corpus)
        doc_scores = bm25.get_scores(tokenized_query)

        scored_chunks = []
        for idx, score in enumerate(doc_scores):
            if score > 0.001:  # Filter zero scores
                c = chunks[idx].copy()
                c["bm25_score"] = float(score)
                scored_chunks.append(c)

        scored_chunks.sort(key=lambda x: x["bm25_score"], reverse=True)
        return scored_chunks[:top_k]

bm25_retriever = BM25Retriever()
