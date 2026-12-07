# Descriptive Grader: Measured Results

## Metrics

| Metric | Result |
|---|---|
| gate_accuracy | 100.0% (28/28) |
| llm_fallback_rate | 0.0% (0/72) |
| gate_passed_but_blocked_by_gate_on_rerun | 0.0% (0/72) |
| specificity_correct_left_untagged | 100.0% (24/24) |
| sensitivity_wrong_tagged | 100.0% (36/36) |
| tag_exact_match_on_wrong | 52.8% (19/36) |
| tag_in_allowed_list | 100.0% (42/42) |
| understanding_mae | 0.93 points |
| understanding_within_2 | 90.3% (65/72) |
| consistency_all_runs_identical | 58.3% (14/24) |
| tags_covered_by_severity_caps | 0.0% (0/42) |
| mean_llm_latency_s | 17.9 |

## Per-item results (run 1 shown; LLM items run 3 times)

| ID | Category | Gold tag | Gold und | Pred tag (run 1) | Pred und (run 1) | Kinds across runs |
|---|---|---|---|---|---|---|
| C1 | correct | None | 9 | None | 10 | llm, llm, llm |
| C2 | correct | None | 9 | None | 10 | llm, llm, llm |
| C3 | correct | None | 9 | None | 10 | llm, llm, llm |
| C4 | correct | None | 9 | None | 5 | llm, llm, llm |
| C5 | correct | None | 10 | None | 7 | llm, llm, llm |
| C6 | correct | None | 8 | None | 10 | llm, llm, llm |
| C7 | correct | None | 9 | None | 9 | llm, llm, llm |
| C8 | correct | None | 9 | None | 10 | llm, llm, llm |
| W1 | wrong | center_of_curvature_confusion | 4 | center_of_curvature_confusion | 6 | llm, llm, llm |
| W2 | wrong | focus_definition_wrong | 3 | focus_definition_wrong | 3 | llm, llm, llm |
| W3 | wrong | convex_real_image_myth | 1 | concave_convex_confusion | 1 | llm, llm, llm |
| W4 | wrong | convex_real_image_myth | 1 | convex_real_image_myth | 2 | llm, llm, llm |
| W5 | wrong | real_virtual_confusion | 2 | image_nature_wrong | 1 | llm, llm, llm |
| W6 | wrong | concave_convex_confusion | 1 | concave_convex_confusion | 1 | llm, llm, llm |
| W7 | wrong | concave_convex_confusion | 2 | concave_convex_confusion | 1 | llm, llm, llm |
| W8 | wrong | concave_convex_confusion | 1 | concave_convex_confusion | 2 | llm, llm, llm |
| W9 | wrong | real_virtual_confusion | 2 | concave_convex_confusion | 2 | llm, llm, llm |
| W10 | wrong | convex_real_image_myth | 1 | concave_convex_confusion | 1 | llm, llm, llm |
| W11 | wrong | focus_definition_wrong | 2 | focus_definition_wrong | 2 | llm, llm, llm |
| W12 | wrong | real_virtual_confusion | 1 | concave_convex_confusion | 1 | llm, llm, llm |
| P1 | partial | None | 5 | None | 10 | llm, llm, llm |
| P2 | partial | None | 6 | None | 7 | llm, llm, llm |
| G1 | gate | None | None | UNKNOWN_MISCONCEPTION | 0 | gate_fail |
| G2 | gate | UNSCORED | 1 | general_concept_gap | 0 | llm, llm, llm |
| G3 | gate | None | None | UNKNOWN_MISCONCEPTION | 0 | gate_fail |
| G4 | gate | None | None | UNKNOWN_MISCONCEPTION | 0 | gate_fail |
| G5 | gate | None | None | UNKNOWN_MISCONCEPTION | 0 | gate_fail |
| G6 | gate | UNSCORED | 1 | general_concept_gap | 1 | llm, llm, llm |
