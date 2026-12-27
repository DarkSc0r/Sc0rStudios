# Local model trials

Same Studio baseline (0c781b6), 8,192-token context, controlled JSON replacement and sequential inference. No model downloads. Sizes below are local manifest sizes; elapsed seconds include model load and generation.

| Model | Task | Size | Seconds | Prompt / output tokens | Result |
| --- | --- | ---: | ---: | ---: | --- |
| qwen3.5:9b-q4_K_M | Import documentation | 6.55 GB | 13.52 | 2,121 / 166 | Passed on attempt 1 |
| qwen3:8b | Same documentation | 5.23 GB | 16.17 | 2,128 / 384 | Identical patch; rollback verified |
| qwen3.5:9b-q4_K_M | Reduced-motion CSS | 6.55 GB | 15.34 | 4,406 / 221 | Static checks passed; held for independent review |

All three trials passed 26 existing Studio tests on the baseline before model edits. Initial trials stopped before inference because the filtered Windows baseline lacked a home directory. Providing a synthetic home fixed that problem. VRAM counter read roughly 1 GB before the trials; these runs do not measure peak VRAM. The larger Qwen 27B and the vision/Eclipse models were discovered and were not benchmarked. These small trials do not establish general coding quality or a universal model ranking.
