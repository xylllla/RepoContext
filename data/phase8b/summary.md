# Phase 8B Official Locked Test90 Evaluation

- Status: **official_test90_evaluation_complete**
- File denominator: 90
- Complete-symbol denominator: 66
- Reproducibility: PASS
- Test results used for tuning: false

## File Metrics

| Method | FileHit@1 | FileHit@3 | FileHit@5 | FileRecall@1 | FileRecall@3 | FileRecall@5 | FileMRR@5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| random | 0.011111 | 0.022222 | 0.033333 | 0.003704 | 0.004233 | 0.019048 | 0.019444 |
| path | 0.255556 | 0.377778 | 0.444444 | 0.218122 | 0.343122 | 0.404233 | 0.328519 |
| bm25 | 0.333333 | 0.466667 | 0.511111 | 0.296825 | 0.418122 | 0.463095 | 0.404444 |
| dense_coderank | 0.166667 | 0.322222 | 0.422222 | 0.148677 | 0.299206 | 0.391799 | 0.253704 |
| hybrid_rrf | 0.344444 | 0.488889 | 0.566667 | 0.307937 | 0.449206 | 0.518651 | 0.416481 |
| structure | 0.322222 | 0.455556 | 0.566667 | 0.295370 | 0.405159 | 0.515344 | 0.405185 |
| repocontext_v1 | 0.555556 | 0.688889 | 0.788889 | 0.506085 | 0.622354 | 0.720503 | 0.633519 |

## Complete-Symbol Metrics

| Method | SymbolHit@1 | SymbolHit@3 | SymbolHit@5 | SymbolRecall@1 | SymbolRecall@3 | SymbolRecall@5 | SymbolMRR@5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| random | 0.000000 | 0.000000 | 0.000000 | 0.000000 | 0.000000 | 0.000000 | 0.000000 |
| path | 0.106061 | 0.212121 | 0.272727 | 0.066874 | 0.172935 | 0.225965 | 0.173485 |
| bm25 | 0.166667 | 0.272727 | 0.318182 | 0.130005 | 0.227859 | 0.274260 | 0.223485 |
| dense_coderank | 0.121212 | 0.212121 | 0.242424 | 0.098755 | 0.173205 | 0.214827 | 0.165909 |
| hybrid_rrf | 0.181818 | 0.348485 | 0.409091 | 0.137581 | 0.295364 | 0.360390 | 0.261869 |
| structure | 0.166667 | 0.257576 | 0.333333 | 0.144886 | 0.227588 | 0.297664 | 0.220455 |
| repocontext_v1 | 0.227273 | 0.439394 | 0.484848 | 0.172935 | 0.384695 | 0.424468 | 0.330556 |

## RepoContext-v1 Deltas

- RepoContext-v1 - hybrid_rrf: `{"file": {"FileHit@1": 0.21111111111111114, "FileHit@3": 0.2, "FileHit@5": 0.2222222222222222, "FileMRR@5": 0.21703703703703697, "FileRecall@1": 0.19814814814814818, "FileRecall@3": 0.1731481481481481, "FileRecall@5": 0.20185185185185184}, "symbol_complete": {"SymbolHit@1": 0.04545454545454544, "SymbolHit@3": 0.09090909090909088, "SymbolHit@5": 0.07575757575757575, "SymbolMRR@5": 0.06868686868686869, "SymbolRecall@1": 0.03535353535353536, "SymbolRecall@3": 0.08933080808080807, "SymbolRecall@5": 0.06407828282828287}}`
- RepoContext-v1 - bm25: `{"file": {"FileHit@1": 0.22222222222222227, "FileHit@3": 0.2222222222222222, "FileHit@5": 0.2777777777777778, "FileMRR@5": 0.22907407407407404, "FileRecall@1": 0.2092592592592593, "FileRecall@3": 0.2042328042328042, "FileRecall@5": 0.2574074074074074}, "symbol_complete": {"SymbolHit@1": 0.06060606060606061, "SymbolHit@3": 0.16666666666666669, "SymbolHit@5": 0.16666666666666669, "SymbolMRR@5": 0.10707070707070707, "SymbolRecall@1": 0.042929292929292956, "SymbolRecall@3": 0.15683621933621933, "SymbolRecall@5": 0.15020743145743148}}`
- RepoContext-v1 - dense_coderank: `{"file": {"FileHit@1": 0.38888888888888895, "FileHit@3": 0.36666666666666664, "FileHit@5": 0.36666666666666664, "FileMRR@5": 0.37981481481481477, "FileRecall@1": 0.35740740740740745, "FileRecall@3": 0.32314814814814813, "FileRecall@5": 0.3287037037037038}, "symbol_complete": {"SymbolHit@1": 0.10606060606060605, "SymbolHit@3": 0.22727272727272727, "SymbolHit@5": 0.24242424242424243, "SymbolMRR@5": 0.16464646464646465, "SymbolRecall@1": 0.07417929292929293, "SymbolRecall@3": 0.211489898989899, "SymbolRecall@5": 0.2096410533910534}}`

## Hybrid to RepoContext-v1 Rank Changes

- Improved: 37
- Unchanged: 52
- Worsened: 1
