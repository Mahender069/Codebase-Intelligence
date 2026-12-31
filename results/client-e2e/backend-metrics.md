# Configuration A baseline

Dataset: `40` questions; distribution: `{"cross_file": 6, "direct_lookup": 10, "explanation": 8, "multi_hop": 6, "unanswerable": 10}`.

| Metric | Value | Numerator | Denominator / samples |
|---|---:|---:|---:|
| Recall@1 | 0.7306 | 21.9167 | 30 |
| Recall@5 | 1.0000 | 30.0000 | 30 |
| Recall@10 | 1.0000 | 30.0000 | 30 |
| MRR | 0.9444 | 28.3333 | 30 |
| Precision@5 | 0.2733 | 8.2000 | 30 |
| nDCG@10 | 0.8991 | 26.9744 | 30 |
| Faithfulness | 1.0000 | 81.0000 | 81 |
| Citation accuracy | 0.9048 | 38.0000 | 42 |
| Answer correctness (LLM judge) | 1.0000 | 40.0000 | 40 |
| Answer relevancy (LLM judge) | 1.0000 | 40.0000 | 40 |
| Refusal accuracy | 0.7250 | 29.0000 | 40 |

- Mean end-to-end latency: 2608.323685000505 ms (n=40).
- Mean first-token latency: 1398.0087795250483 ms (n=40).
- Token usage: input=96521, output=6907.
- Estimated model cost: None USD (n=0).
