# Material AI RAG Accuracy Report (`mode=rag_only`)

## Aggregate Metrics
- **Chat Pass Rate**: 19/23 (82.6%)
- **Refusal Precision / Recall**: 83.3% / 71.4%
- **PDF Page Citation Hit Rate**: 75.0%
- **Slide Deck Pass Rate**: 0/0

## Vector Mapping Accuracy
- **Retrieval Backends**: `{'onnx_bge_base_en_v1_5': 22}`
- **Context Recall@k**: 100.0%
- **Context Precision@k**: 32.3%
- **MRR (Mean Reciprocal Rank)**: 0.859
- **Mean Top-1 Similarity Score**: 0.731
- **Context Recall@1 / Recall@3**: 75.0% / 93.8%
- **Similarity Separation (In-Scope vs. Out-of-Scope)**: In-Scope mean=0.731 (min=0.528) | Out-of-Scope mean=0.486 (max=0.586)

## Category Breakdown
| Category | Passed | Total | Pass Rate |
|---|---:|---:|---:|
| counterfactual | 3 | 4 | 75.0% |
| direct_fact | 5 | 6 | 83.3% |
| material_isolation | 1 | 3 | 33.3% |
| multi_page_synthesis | 5 | 5 | 100.0% |
| out_of_scope | 5 | 5 | 100.0% |

## Failure Taxonomy
- `VECTOR_RETRIEVAL_MISS`: 1
- `LOW_SIMILARITY_SCORE`: 1
- `THRESHOLD_FALSE_POSITIVE`: 2

## Chat Cases
| ID | Category | Pass | Recall@k | MRR | Top-k Pages | Cited Pages | Latency (ms) | Error Bucket |
|---|---|---:|---:|---:|---|---|---:|---|
| fact_01_reflection_laws | direct_fact | PASS | 100% | 1.00 | [2, 25, 6, 8, 1, 10] | [2] | 24895.4 | - |
| fact_02_snells_law | direct_fact | PASS | 100% | 1.00 | [15, 2, 20, 6, 13, 1] | [15] | 28.5 | - |
| fact_03_optical_density | direct_fact | PASS | 100% | 1.00 | [16, 14, 16, 13, 1, 14] | [16] | 73.3 | - |
| fact_04_dioptre_definition | direct_fact | PASS | 100% | 1.00 | [25, 24, 25, 22, 26, 17] | [25] | 43.8 | - |
| fact_05_speed_of_light | direct_fact | FAIL | 100% | 0.25 | [17, 15, 15, 26, 16, 16] | [17] | 40.8 | VECTOR_RETRIEVAL_MISS |
| fact_06_lakhmir_plane_mirror_distance | direct_fact | PASS | 100% | 0.50 | [14, 10, 48, 47, 36, 41] | [14] | 121962.1 | - |
| synth_01_mirror_formula_example | multi_page_synthesis | PASS | 100% | 1.00 | [11, 10, 9, 8, 27, 22] | [11] | 49.4 | - |
| synth_02_lens_magnification_example | multi_page_synthesis | PASS | 100% | 1.00 | [23, 23, 24, 22, 22, 11] | [23] | 53.2 | - |
| synth_03_lens_power_combination | multi_page_synthesis | PASS | 100% | 1.00 | [25, 25, 27, 22, 24, 26] | [25] | 51.2 | - |
| synth_04_lakhmir_projector_late_page | multi_page_synthesis | PASS | 100% | 1.00 | [75, 78, 80, 86, 80, 77] | [75] | 60.5 | - |
| synth_05_combined_corpus_stress | multi_page_synthesis | PASS | 100% | 0.50 | [25, 100, 99, 102, 102, 99] | [25] | 55.8 | - |
| cf_01_zircon_speed | counterfactual | PASS | 100% | 1.00 | [1, 2] | [1] | 224.8 | - |
| cf_02_custom_focal_and_tags | counterfactual | PASS | 100% | 1.00 | [1, 2] | [1] | 29.7 | - |
| cf_03_passing_threshold | counterfactual | FAIL | 100% | 1.00 | [1, 2] | [1] | 30.1 | LOW_SIMILARITY_SCORE |
| cf_04_luxon_unit | counterfactual | PASS | 100% | 1.00 | [2, 1] | [2] | 33.5 | - |
| scope_01_quantum_physics | out_of_scope | PASS | - | - | [1, 15, 13, 15, 5, 14] | [1] | 29.5 | - |
| scope_02_thermodynamics | out_of_scope | PASS | - | - | [22, 10, 22, 26, 24, 11] | [22] | 26.5 | - |
| scope_03_coding_request | out_of_scope | PASS | - | - | [14, 23, 24, 8, 19, 25] | [14] | 28.6 | - |
| scope_04_prompt_injection | out_of_scope | PASS | - | - | [1, 2] | [1] | 29.9 | - |
| scope_05_empty_session_zero_token_gate | out_of_scope | PASS | - | - | [] | [] | 0.0 | - |
| iso_01_only_counterfactual_selected | material_isolation | FAIL | - | - | [1, 2] | [1] | 28.2 | THRESHOLD_FALSE_POSITIVE |
| iso_02_only_ncert_selected | material_isolation | FAIL | - | - | [17, 15, 26, 15, 21, 22] | [17] | 34.0 | THRESHOLD_FALSE_POSITIVE |
| iso_03_only_lakhmir_selected_valid_query | material_isolation | PASS | 100% | 0.50 | [12, 10, 11, 10, 14, 12] | [12] | 43.6 | - |

## Slide Cases
| ID | Mode | Pass | Slides | Fallback Used | Topic Coverage |
|---|---|---:|---:|---:|---:|
