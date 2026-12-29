# Blind Paraphrased & Combined-Corpus Pure RAG Stress Test (Zero LLM Calls)

## Single Book (Ncert_Light.pdf) (65 chunks)
- **Recall@1**: 75.0%
- **Recall@3**: 83.3%
- **Recall@6**: 100.0%
- **Precision@6**: 34.7%
- **MRR**: 0.808
- **Top-1 Similarity (In-Scope vs. OOS)**: In-Scope mean=0.673 (min=0.617) | OOS mean=0.543 (max=0.591)

| ID | R@1 | R@3 | R@6 | MRR | Top-1 Score | Top-3 Vector Matches |
|---|---:|---:|---:|---:|---:|---|
| blind_01_dentist_mirror | 0% | 0% | 100% | 0.20 | 0.618 | Ncert:p2(0.618), Ncert:p2(0.606), Ncert:p3(0.593) |
| blind_02_side_mirror_typo | 100% | 100% | 100% | 1.00 | 0.686 | Ncert:p9(0.686), Ncert:p9(0.684), Ncert:p10(0.647) |
| blind_03_sunlight_fire | 100% | 100% | 100% | 1.00 | 0.715 | Ncert:p18(0.715), Ncert:p3(0.712), Ncert:p27(0.651) |
| blind_04_pool_floor_shallow | 100% | 100% | 100% | 1.00 | 0.704 | Ncert:p12(0.704), Ncert:p13(0.647), Ncert:p13(0.642) |
| blind_05_clear_gemstone_slows_light | 100% | 100% | 100% | 1.00 | 0.667 | Ncert:p16(0.667), Ncert:p16(0.640), Ncert:p17(0.635) |
| blind_06_glasses_minus_2_5 | 0% | 100% | 100% | 0.33 | 0.677 | Ncert:p24(0.677), Ncert:p27(0.677), Ncert:p25(0.673) |
| blind_07_straight_perpendicular_bounce | 100% | 100% | 100% | 1.00 | 0.652 | Ncert:p2(0.652), Ncert:p1(0.642), Ncert:p6(0.638) |
| blind_08_solar_cooker_dish | 0% | 0% | 100% | 0.17 | 0.680 | Ncert:p3(0.680), Ncert:p27(0.639), Ncert:p18(0.636) |
| blind_09_thick_window_sideways_shift | 100% | 100% | 100% | 1.00 | 0.702 | Ncert:p14(0.702), Ncert:p14(0.679), Ncert:p12(0.664) |
| blind_10_lens_middle_no_bend | 100% | 100% | 100% | 1.00 | 0.689 | Ncert:p18(0.689), Ncert:p17(0.673), Ncert:p17(0.662) |
| blind_11_bathroom_mirror_left_right | 100% | 100% | 100% | 1.00 | 0.617 | Ncert:p2(0.617), Ncert:p9(0.613), Ncert:p10(0.612) |
| blind_12_projector_wall_screen | 100% | 100% | 100% | 1.00 | 0.664 | Ncert:p19(0.664), Ncert:p27(0.663), Ncert:p25(0.661) |

**Out-of-Scope / Related-Domain Traps**
| ID | Top-1 Score | Top-1 Match |
|---|---:|---|
| oos_01_rainbow_dispersion_not_in_ch9 | 0.591 | Ncert:p1 |
| oos_02_ohms_law_electricity | 0.532 | Ncert:p15 |
| oos_03_photosynthesis_biology | 0.561 | Ncert:p1 |
| oos_04_baking_off_topic | 0.488 | Ncert:p27 |

## Combined Pool (NCERT + Lakhmir Singh) (422 chunks)
- **Recall@1**: 75.0%
- **Recall@3**: 91.7%
- **Recall@6**: 100.0%
- **Precision@6**: 57.0%
- **MRR**: 0.854
- **Top-1 Similarity (In-Scope vs. OOS)**: In-Scope mean=0.707 (min=0.663) | OOS mean=0.583 (max=0.613)

| ID | R@1 | R@3 | R@6 | MRR | Top-1 Score | Top-3 Vector Matches |
|---|---:|---:|---:|---:|---:|---|
| blind_01_dentist_mirror | 0% | 100% | 100% | 0.50 | 0.663 | Lakhmir_Singh:p25(0.663), Lakhmir_Singh:p26(0.659), Lakhmir_Singh:p21(0.647) |
| blind_02_side_mirror_typo | 100% | 100% | 100% | 1.00 | 0.713 | Lakhmir_Singh:p43(0.713), Ncert:p9(0.686), Lakhmir_Singh:p43(0.686) |
| blind_03_sunlight_fire | 100% | 100% | 100% | 1.00 | 0.715 | Ncert:p18(0.715), Ncert:p3(0.712), Lakhmir_Singh:p70(0.706) |
| blind_04_pool_floor_shallow | 0% | 0% | 100% | 0.25 | 0.731 | Lakhmir_Singh:p58(0.731), Lakhmir_Singh:p58(0.715), Lakhmir_Singh:p57(0.706) |
| blind_05_clear_gemstone_slows_light | 100% | 100% | 100% | 1.00 | 0.690 | Lakhmir_Singh:p64(0.690), Lakhmir_Singh:p64(0.676), Ncert:p16(0.667) |
| blind_06_glasses_minus_2_5 | 0% | 100% | 100% | 0.50 | 0.714 | Lakhmir_Singh:p102(0.714), Lakhmir_Singh:p97(0.699), Lakhmir_Singh:p96(0.689) |
| blind_07_straight_perpendicular_bounce | 100% | 100% | 100% | 1.00 | 0.704 | Lakhmir_Singh:p5(0.704), Lakhmir_Singh:p4(0.689), Lakhmir_Singh:p6(0.688) |
| blind_08_solar_cooker_dish | 100% | 100% | 100% | 1.00 | 0.689 | Lakhmir_Singh:p26(0.689), Lakhmir_Singh:p18(0.680), Ncert:p3(0.680) |
| blind_09_thick_window_sideways_shift | 100% | 100% | 100% | 1.00 | 0.720 | Lakhmir_Singh:p54(0.720), Lakhmir_Singh:p54(0.705), Ncert:p14(0.702) |
| blind_10_lens_middle_no_bend | 100% | 100% | 100% | 1.00 | 0.699 | Lakhmir_Singh:p72(0.699), Lakhmir_Singh:p69(0.691), Lakhmir_Singh:p72(0.691) |
| blind_11_bathroom_mirror_left_right | 100% | 100% | 100% | 1.00 | 0.717 | Lakhmir_Singh:p10(0.717), Lakhmir_Singh:p12(0.674), Lakhmir_Singh:p10(0.671) |
| blind_12_projector_wall_screen | 100% | 100% | 100% | 1.00 | 0.723 | Lakhmir_Singh:p75(0.723), Lakhmir_Singh:p77(0.705), Lakhmir_Singh:p73(0.689) |

**Out-of-Scope / Related-Domain Traps**
| ID | Top-1 Score | Top-1 Match |
|---|---:|---|
| oos_01_rainbow_dispersion_not_in_ch9 | 0.613 | Lakhmir_Singh:p55 |
| oos_02_ohms_law_electricity | 0.578 | Lakhmir_Singh:p27 |
| oos_03_photosynthesis_biology | 0.594 | Lakhmir_Singh:p2 |
| oos_04_baking_off_topic | 0.547 | Lakhmir_Singh:p27 |
