# Repository traffic

GitHub keeps traffic data for 14 days only; `scripts/traffic_stats.py` archives it into the CSVs in this folder. Daily unique counts do not add up to unique people over a period, and CI or mirrors inflate raw clones.

<!-- traffic:start -->
_Updated 2026-12-15 for `ibm-opensource/AssetOpsBench`. Archive covers 2026-09-30 to 2026-12-13. Weeks start Monday; the latest week may be partial._

| Metric | Archived total | Latest available 14 days (2026-11-30 to 2026-12-13 UTC) |
|---|---:|---:|
| Views | 12,224 | 4,044 |
| Clones | 57,280 | 9,408 |
| Unique cloners (daily, summed) | 3,520 | 1,322 |

Missing archived dates: 2026-10-14, 2026-10-15, 2026-10-16, 2026-10-17, 2026-10-18, 2026-10-19, 2026-10-20, 2026-10-21, 2026-11-05, 2026-11-06, 2026-11-07, 2026-11-08, 2026-11-09, 2026-11-10, 2026-11-11, 2026-11-12, 2026-11-13, 2026-11-14, 2026-11-15, 2026-11-16, 2026-11-17, 2026-11-18, 2026-11-19, 2026-11-20, 2026-11-21, 2026-11-22, 2026-11-23, 2026-11-24, 2026-11-25, 2026-11-26, 2026-11-27, 2026-11-28, 2026-11-29. Archived totals and weekly charts include only recorded days; missing days are not zero traffic.

### Weekly views

```mermaid
xychart-beta
    title "Views per week"
    x-axis ["09-28", "10-05", "10-12", "10-19", "10-26", "11-02", "11-30", "12-07"]
    y-axis "Views"
    bar [1708, 2189, 638, 979, 1865, 801, 2840, 1204]
```

### Weekly unique cloners (daily, summed)

```mermaid
xychart-beta
    title "Unique cloners per week (daily, summed)"
    x-axis ["09-28", "10-05", "10-12", "10-19", "10-26", "11-02", "11-30", "12-07"]
    y-axis "Cloners"
    line [606, 470, 262, 256, 438, 166, 582, 740]
```

### Weekly clones

```mermaid
xychart-beta
    title "Clones per week"
    x-axis ["09-28", "10-05", "10-12", "10-19", "10-26", "11-02", "11-30", "12-07"]
    y-axis "Clones"
    bar [7384, 28172, 5866, 684, 4186, 1580, 2557, 6851]
```

### Clone spikes

Days above 5x the median clone count; usually CI or mirror pulls.

- 2026-10-01: 3,027 clones from 101 cloners
- 2026-10-03: 2,626 clones from 90 cloners
- 2026-10-10: 25,353 clones from 72 cloners
- 2026-10-13: 4,994 clones from 224 cloners
- 2026-12-08: 2,505 clones from 73 cloners

### Top referrers (last 14 days)

| Referrer | Views | Unique |
|---|---:|---:|
| github.com | 276 | 135 |
| Google | 261 | 171 |
| linkedin.com | 52 | 44 |
| chatgpt.com | 39 | 22 |
| neurips.cc | 23 | 19 |
| Bing | 15 | 11 |
| arxiv.org | 11 | 9 |
| bench-to-evidence.github.io | 10 | 9 |
| teams.public.onecdn.static.microsoft | 8 | 5 |
| machinelearningforkids.co.uk | 7 | 6 |

### Top pages (last 14 days)

| Path | Views | Unique |
|---|---:|---:|
| `/IBM/AssetOpsBench` | 1444 | 651 |
| `/IBM/AssetOpsBench/stargazers` | 268 | 1 |
| `/IBM/AssetOpsBench/issues` | 263 | 60 |
| `/ibm-opensource/AssetOpsBench` | 182 | 114 |
| `/IBM/AssetOpsBench/pulls` | 131 | 23 |
| `/IBM/AssetOpsBench/tree/main` | 41 | 27 |
| `/IBM/AssetOpsBench/tree/main/benchmarks` | 38 | 25 |
| `/IBM/AssetOpsBench/issues/745` | 38 | 3 |
| `/IBM/AssetOpsBench/tree/main/src` | 32 | 21 |
| `/IBM/AssetOpsBench/issues/704` | 31 | 9 |

<!-- traffic:end -->
