# Gemini (`gemini-embedding-001`) vs. Local ONNX (`BAAI/bge-base-en-v1.5`) Comparison

## 1. Indexing & Query Speed
- **ONNX Model Cold Load**: `2.78s` (CPUExecutionProvider)
- **ONNX Uncached Indexing — `Ncert_Light.pdf` (65 chunks)**: `22.54s`
- **ONNX Uncached Indexing — `Lakhmir_Singh_Light.pdf` (357 chunks)**: `118.29s` (vs. ~150–180s on Gemini Free Tier with 429 retries)
- **Mean Query Latency (Combined 422 chunks)**: ONNX `48.1 ms` vs. Gemini `854.5 ms`

## 2. Retrieval Accuracy Side-by-Side (`top_k=6`)
| Suite | Metric | Gemini (`gemini-embedding-001`, 768d) | ONNX (`bge-base-en-v1.5`, 768d) |
|---|---|---:|---:|
| Standard Eval (16 cases) | Recall@1 | 93.8% | 75.0% |
| Standard Eval (16 cases) | Recall@3 | 100.0% | 93.8% |
| Standard Eval (16 cases) | Recall@6 | 100.0% | 100.0% |
| Standard Eval (16 cases) | MRR | 0.969 | 0.849 |
| Blind Stress — Single Book (65 chunks) | Recall@1 | 75.0% | 50.0% |
| Blind Stress — Single Book (65 chunks) | Recall@3 | 83.3% | 66.7% |
| Blind Stress — Single Book (65 chunks) | Recall@6 | 100.0% | 75.0% |
| Blind Stress — Single Book (65 chunks) | MRR | 0.808 | 0.597 |
| Blind Stress — Combined (422 chunks) | Recall@1 | 75.0% | 58.3% |
| Blind Stress — Combined (422 chunks) | Recall@3 | 91.7% | 75.0% |
| Blind Stress — Combined (422 chunks) | Recall@6 | 100.0% | 91.7% |
| Blind Stress — Combined (422 chunks) | MRR | 0.854 | 0.701 |

## 3. Cosine Separation (In-Scope min vs. Out-of-Scope max, Combined 422 Chunks)
- **Gemini**: In-Scope mean `0.707` (min `0.663`) | OOS mean `0.583` (max `0.613`)
- **ONNX**: In-Scope mean `0.670` (min `0.635`) | OOS mean `0.531` (max `0.577`)
