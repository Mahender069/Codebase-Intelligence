# BlogApplication client E2E evidence

Run date: 2026-12-31

Repository ingested: https://github.com/Mahender069/emotion_detection

The client indexed 18 files into 11 chunks. The captured question was:

> How does this project detect emotions, and which model or pipeline does it use?

The answer reported three pipelines: DistilBERT text classification, MFCC plus bidirectional LSTM speech classification, and a speech/text fusion pipeline. The client displayed five line-level citations:

- `models/fusion_pipeline/train.py:1-119`
- `models/speech_pipeline/train.py:1-107`
- `models/speech_pipeline/test.py:1-98`
- `models/speech_pipeline/test.py:100-195`
- `models/text_pipeline/train.py:98-163`

## Evaluation metrics

These are the completed 40-question backend evaluation results from the Gemini + NVIDIA NIM run. “Mean accuracy” is represented by the evaluation's `answer_correctness` metric.

| Metric | Result |
|---|---:|
| Precision@5 | 0.2733 |
| Recall@10 | 1.0000 |
| MRR | 0.9444 |
| Faithfulness | 1.0000 |
| Answer relevancy | 1.0000 |
| Mean accuracy / answer correctness | 1.0000 |
| Refusal accuracy | 0.7250 |
| Mean latency | 2608.32 ms |
| Mean first-token latency | 1398.01 ms |
| Input tokens | 96,521 |
| Output tokens | 6,907 |
| Citation accuracy | 0.9048 |

## Evidence files

- `01-indexed-dashboard.png` — indexed repository and 11-chunk ready state.
- `02-answer-and-citations.png` — client answer with the five displayed citations.
- `backend-metrics.json` — machine-readable full evaluation output.
- `backend-metrics.md` — evaluation summary.

The screenshots were captured from the running local client. Docker services were left running as requested.
