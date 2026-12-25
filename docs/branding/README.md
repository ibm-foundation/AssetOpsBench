# AssetOpsBench branding

An original connected-asset icon with a verification check, paired with the AssetOpsBench name. This is a visual identity proposal; it does not represent a benchmark score or certification.

## Logo

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assetopsbench-logo-dark.svg">
  <img src="assetopsbench-logo-light.svg" alt="AssetOpsBench" width="560">
</picture>

## Icon

<img src="assetopsbench-icon.svg" alt="Connected asset nodes with a verification check" width="96" height="96">

## Files

| Asset | Use |
| --- | --- |
| [Icon](assetopsbench-icon.svg) | Compact headers and square placements; readable on light and dark backgrounds |
| [Light logo](assetopsbench-logo-light.svg) | Wordmark on light backgrounds |
| [Dark logo](assetopsbench-logo-dark.svg) | Wordmark on dark backgrounds |

SVGs have transparent outer backgrounds and scale without rasterization. Wordmarks use system sans-serif fonts; the icon is entirely geometric. Each file includes an accessible title and description, with no scripts, external resources or embedded data. For compact placements, use the icon alone and retain the project name in adjacent text.

The navy and indigo colors follow the existing repository graphics; teal highlights the connected asset nodes. Preserve the aspect ratio and leave clear space around the mark. These assets use the [repository license](../../LICENSE).

[Project overview](../../README.md)

## README graphics and publication sources

The coverage graphic groups checksum-pinned public records by task family, and the asset matrix shows coverage from explicit public asset labels. The [coverage reference](../public-coverage.md) defines the release scope, units, crosswalk, duplicate handling and pinned sources. The original 141-scenario paper cohort is distinguished from the evolving dataset configurations.

Regenerate with `python3 docs/branding/generate_coverage.py /path/to/public-source-cache` from the repository root. The script accepts only its allowlisted public filenames, verifies their SHA-256 checksums and revision IDs, and produces aggregate SVGs and documentation. It does not export source questions or references.
Publication badges link to [KDD’s accepted paper list](https://kdd2026.kdd.org/papers/), [FailureSensorIQ’s publication record](https://arxiv.org/abs/2506.03278), [NeurIPS 2026’s paper index](https://neurips.cc/Downloads/2026) and the [ICLR proceedings](https://proceedings.iclr.cc/paper_files/paper/2026/hash/f54c9fc57aa6e1c72400cc127917fcf8-Abstract-Conference.html). The ICLR badge refers to the related anomaly-detection method, not the AssetOpsBench benchmark. Venue tags are text labels, not conference logos or endorsements.

Team images use the public avatar/profile URLs already recorded in `.all-contributorsrc`. They may be photographs or account avatars; no likenesses are generated. Complete generated contributor credits remain in the research and community directory.

The seven `venue-*.svg` badges link to conference/proceedings pages. They use original text labels rather than reproducing conference logos. `papers-count.svg` counts the 17 distinct papers/preprints in the [public portfolio](../research-and-community.md#benchmarks-operational-systems-and-reasoning): venue and status identified per row as of 2026-12-21, excluding separately listed tutorials, labs, bridge and workshop contributions.
