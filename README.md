<div align="center">

<h1 align="center">Evaluating AI agents on industrial operations and maintenance</h1>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/branding/assetopsbench-logo-dark.svg">
  <img src="docs/branding/assetopsbench-logo-light.svg" alt="AssetOpsBench" width="500">
</picture>

**Build. Evaluate. Advance industrial AI agents.**

<a href="https://neurips.cc/Downloads/2026"><img src="docs/branding/venue-neurips.svg" alt="NeurIPS: publication venue" height="28"></a>
<a href="https://aclanthology.org/2026.acl-industry.49/"><img src="docs/branding/venue-acl.svg" alt="ACL: publication venue" height="28"></a>
<a href="https://aclanthology.org/2025.emnlp-industry/"><img src="docs/branding/venue-emnlp.svg" alt="EMNLP: publication venue" height="28"></a>
<a href="https://proceedings.iclr.cc/paper_files/paper/2026"><img src="docs/branding/venue-iclr.svg" alt="ICLR: publication venue" height="28"></a>
<a href="https://kdd2026.kdd.org/papers/"><img src="docs/branding/venue-kdd.svg" alt="KDD: publication venue" height="28"></a>
<a href="https://aaai.org/conference/aaai/"><img src="docs/branding/venue-aaai.svg" alt="AAAI: publication venue" height="28"></a>
<a href="https://aaai.org/conference/iaai/"><img src="docs/branding/venue-iaai.svg" alt="IAAI: publication venue" height="28"></a>

<a href="#research-and-public-resources"><img src="docs/branding/papers-count.svg" alt="17 public papers and preprints" height="20"></a>
<a href="https://github.com/ibm-foundation/AssetOpsBench/stargazers"><img src="https://img.shields.io/github/stars/ibm-foundation/AssetOpsBench?style=flat-square&amp;label=GitHub%20Stars&amp;labelColor=182338&amp;color=4141F5" alt="GitHub Stars" height="20"></a>

[Paper](https://arxiv.org/abs/2506.03828) · [Data](https://huggingface.co/datasets/ibm-research/AssetOpsBench) · [Documentation](docs/README.md) · [Research and community](docs/research-and-community.md)

<a href="docs/research-and-community.md#leaderboards"><img src="docs/branding/button-leaderboards.svg" alt="Leaderboards" height="40"></a>
<a href="#contributing"><img src="docs/branding/button-contribute.svg" alt="Contribution call" height="40"></a>

</div>

Selected papers from the [team’s research portfolio](docs/research-and-community.md#publications).

## Overview

AssetOpsBench provides industrial tools and a Harbor-native runtime for evaluating AI agents on asset operations. It connects sensor data, failure knowledge, time-series analysis and maintenance workflows through the Model Context Protocol (MCP).

Run agents with MCP tools, collect their trajectories and evaluate outcomes with task-specific verifiers.

## Task Coverage

<p align="center">
  <img src="docs/branding/task-coverage.svg" width="900" alt="Public task-family coverage for AssetOpsBench, PHMForge, DiagnosticIQ and FailureSensorIQ. Each benchmark has its own source-record counts and bar scale.">
</p>

<p align="center">
  <img src="docs/branding/asset-coverage.svg" width="900" alt="Public task-family by asset-group coverage. Purple indicates coverage established from public source asset labels; gray means not established.">
</p>

*Public distribution verified as of 2026-12-21 against the [pinned release files](docs/public-coverage.md#pinned-sources). Counts use each release’s stated units; overlapping releases are reported separately.*

<a id="quick-start"></a>

## Running the Benchmark

Use Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker with Compose. Task packages, data and required images are supplied separately; follow the [Harbor setup guide](docs/harbor-runtime.md) for service configuration.

### Install

```sh
git clone https://github.com/ibm-foundation/AssetOpsBench.git
cd AssetOpsBench
uv sync --locked --python 3.12
uv venv .venv-harbor --python 3.12
uv pip install --python .venv-harbor/bin/python -r runtime/requirements-host.txt
```

### Check a reference solution

With a prepared task package and its resources, run its oracle solution to check the environment and verifier:

```sh
.venv-harbor/bin/harbor run \
  -p "/path/to/task" --agent oracle \
  --jobs-dir jobs/oracle
```

### Evaluate an agent and model

Configure the credentials required by your chosen agent and model provider. Replace the task path and model ID below:

```sh
.venv-harbor/bin/harbor run \
  -p "/path/to/task" \
  --agent claude-code \
  --model "anthropic/<model-id>" \
  --jobs-dir jobs/model-run
```

Use another Harbor agent or the [optional Stirrup adapter](agents/stirrup_agent/README.md) as needed. Inspect the job results and report scores with the task release and evaluation protocol. Oracle validation checks the package; separate agent runs measure performance.

For image builds, MCP configuration, file exchange and runtime checks, see the [runtime guide](docs/harbor-runtime.md).

## Contributing

> [!IMPORTANT]
> **Help shape industrial agent evaluation.** Propose industrial workflows, MCP integrations and independently verifiable tasks.
>
> **Propose → Build → Validate → Review** · [Read the contribution guide →](CONTRIBUTING.md)

> [!NOTE]
> **AAAI-27 Bridge: From Agent Benchmarks to Deployment Evidence** · February 16–17, 2027, Montréal.
>
> [Program and participation details →](https://bench-to-evidence.github.io/) · Paper submissions closed December 7, 2026; check the event page for current participation information.

We welcome industrial workflow proposals, reproducible integrations, documentation improvements and bug reports. Start with [the contributing guide](CONTRIBUTING.md) or [open an issue](https://github.com/ibm-foundation/AssetOpsBench/issues).

For scenario ideas, see the [contribution guidance and contacts](docs/research-and-community.md#call-for-scenario-contribution). Keep task packages and datasets separate from runtime pull requests.


## Documentation

| I want to… | Start here |
| --- | --- |
| Set up services and run tasks | [Harbor runtime guide](docs/harbor-runtime.md) |
| Find MCP tools and configuration | [MCP server reference](docs/mcp-servers.md) |
| Use Stirrup, code execution or large-result spill | [Stirrup adapter](agents/stirrup_agent/README.md) |
| Connect customer MCP services and exchange files | [Service configuration](docs/harbor-runtime.md#configure-services-and-couchdb) · [File sharing](docs/harbor-runtime.md#share-files) |
| Define task verification | [Task verification](docs/harbor-runtime.md#task-verification) |
| Follow a guided industrial-agent lab | [KDD hands-on tutorial](https://shuxinlin.github.io/assetopsbench-kdd-tutorial-2026/) |

<a id="leaderboards"></a>
<a id="competitions"></a>
<a id="ai-competitions"></a>
<a id="events-and-challenges"></a>
<a id="talks--events"></a>
<a id="learn-by-building"></a>
<a id="built-with-the-community"></a>
<a id="university-projects--extensions"></a>
<a id="around-the-community"></a>
<a id="evaluation-science-from-benchmarks-to-deployment-evidence"></a>
<a id="infrastructure-support"></a>
<a id="contributors"></a>
<a id="star-history"></a>

## Community

Explore [leaderboards](docs/research-and-community.md#leaderboards), [competitions](docs/research-and-community.md#competitions), [events](docs/research-and-community.md#events-and-challenges), [evaluation science](docs/research-and-community.md#evaluation-science-from-benchmarks-to-deployment-evidence) and [community projects](docs/university-projects.md).

Visit the [community directory](docs/research-and-community.md#around-the-community) for public coverage and the [contributors](docs/research-and-community.md#contributors) and [infrastructure support](docs/research-and-community.md#infrastructure-support) sections for acknowledgments.

<a id="bring-your-next-industrial-ai-idea"></a>
<a id="call-for-scenario-contribution"></a>


## Project Leadership

<table>
<tr><td align="center"><a href="https://github.com/DhavalRepo18"><img src="https://github.com/DhavalRepo18.png" width="80" height="80" alt="Dhaval Patel — public GitHub avatar"><br>Dhaval Patel</a></td><td align="center"><a href="https://github.com/ShuxinLin"><img src="https://github.com/ShuxinLin.png" width="80" height="80" alt="Shuxin Lin — public GitHub avatar"><br>Shuxin Lin</a></td></tr>
</table>

## Contributors

Thanks to everyone who contributes to AssetOpsBench.

<table>
<tr><td align="center"><a href="https://github.com/jtrayfield"><img src="https://github.com/jtrayfield.png" width="80" height="80" alt="James T. Rayfield — public GitHub avatar"><br>James T. Rayfield</a></td><td align="center"><a href="https://github.com/nianjunz"><img src="https://github.com/nianjunz.png" width="80" height="80" alt="Nianjun Zhou — public GitHub avatar"><br>Nianjun Zhou</a></td><td align="center"><a href="https://github.com/ChathurangiShyalika"><img src="https://github.com/ChathurangiShyalika.png" width="80" height="80" alt="Chathurangi Shyalika — public GitHub avatar"><br>Chathurangi Shyalika</a></td><td align="center"><a href="https://github.com/PUSHPAK-JAISWAL"><img src="https://github.com/PUSHPAK-JAISWAL.png" width="80" height="80" alt="PUSHPAK-JAISWAL — public GitHub avatar"><br>PUSHPAK-JAISWAL</a></td><td align="center"><a href="https://github.com/bradleyjeck"><img src="https://github.com/bradleyjeck.png" width="80" height="80" alt="bradleyjeck — public GitHub avatar"><br>bradleyjeck</a></td></tr>
<tr><td align="center"><a href="https://github.com/florenzi002"><img src="https://github.com/florenzi002.png" width="80" height="80" alt="florenzi002 — public GitHub avatar"><br>florenzi002</a></td><td align="center"><a href="https://github.com/kushwaha001"><img src="https://github.com/kushwaha001.png" width="80" height="80" alt="kushwaha001 — public GitHub avatar"><br>kushwaha001</a></td><td align="center"><a href="https://mohit-gupta.me/"><img src="https://avatars.githubusercontent.com/u/52665879?v=4" width="80" height="80" alt="Mohit Gupta — public GitHub avatar"><br>Mohit Gupta</a></td><td align="center"><a href="https://github.com/DeveloperMindset123"><img src="https://avatars.githubusercontent.com/u/109440738?v=4" width="80" height="80" alt="Ayan Das — public GitHub avatar"><br>Ayan Das</a></td></tr>
</table>

[All contributor credits and contributions →](docs/research-and-community.md#contributors)

<a id="publications"></a>
<a id="research-portfolio"></a>
<a id="a-family-of-industrial-ai-benchmarks"></a>
<a id="open-data-for-industrial-intelligence"></a>
<a id="research-impact-datasets-in-use"></a>
<a id="open-data-new-platforms-independent-reuse"></a>
<a id="one-ecosystem-many-ways-to-contribute"></a>
<a id="from-operational-evidence-to-evaluated-action"></a>

## Research and public resources

**17 public papers and preprints across the team’s research portfolio.** Venue badges link to conference or proceedings sites; each row identifies its year and track. Tutorials, labs, bridge and workshop contributions are [listed separately](docs/research-and-community.md#tutorials-bridge-and-workshop-contributions). *Verified as of 2026-12-21.*

| Venue / track | Paper | Public resources |
| --- | --- | --- |
| KDD 2026 · Datasets & Benchmarks | [AssetOpsBench](https://arxiv.org/abs/2506.03828) | [Data](https://huggingface.co/datasets/ibm-research/AssetOpsBench) |
| NeurIPS 2025 · Datasets & Benchmarks | [FailureSensorIQ](https://arxiv.org/abs/2506.03278) | [Data](https://huggingface.co/datasets/ibm-research/FailureSensorIQ) |
| NeurIPS 2026 | [DiagnosticIQ](https://arxiv.org/abs/2605.08614) | [Data](https://www.kaggle.com/datasets/devindesilva1710/diagnosticiq-paper-rules) |
| NeurIPS 2026 · Evaluations & Datasets | [PHMForge](https://arxiv.org/abs/2604.01532) | [Data](https://huggingface.co/datasets/ibm-research/PHMForge) · [Harbor adaptation](https://hub.harborframework.com/datasets/phmforge/phmforge) |
| ACL 2026 · Industry | [IndustryAssetEQA](https://aclanthology.org/2026.acl-industry.49/) | [Code and data](https://github.com/IBM/AssetOpsBench/tree/IndustryAssetEQA/IndustryAssetEQA) |
| EMNLP 2025 · Industry | [ReAct Meets Industrial IoT: Language Agents for Data Access (IoTBench / ReActXen)](https://aclanthology.org/2025.emnlp-industry.24/) | [Code](https://github.com/IBM/ReActXen) |
| EMNLP 2025 · Industry | [Generalized Embedding Models for Industry 4.0 Applications](https://aclanthology.org/2025.emnlp-industry.155/) | [Implementation](https://github.com/IBM-Labs/FailureSensorIQ/tree/main/LLM-Embeddings) |
| EMNLP 2025 · Findings | [Fine-Tuned Thoughts: Leveraging Chain-of-Thought Reasoning for Industrial Asset Health Monitoring](https://aclanthology.org/2025.findings-emnlp.1126/) | [Code](https://github.com/IBM-Labs/FailureSensorIQ) |
| EMNLP 2026 · Findings | [From Static Templates to Dynamic Runtime Graphs: A Survey of Workflow Optimization for LLM Agents](https://aclanthology.org/2026.findings-emnlp.1393/) | [Official accepted-paper list](https://2026.emnlp.org/program/find_papers/) |
| ICLR 2027 | [Multi-agent discussion gains less when dissent is withheld](https://openreview.net/forum?id=bAgpuKXLzk) | [Preprint](https://arxiv.org/abs/2609.38324) · [Code](https://github.com/skojaku/multi-agent-discussion-withholding) |
| ICLR 2026 | [Adaptive Conformal Anomaly Detection with Time Series Foundation Models for Signal Monitoring](https://proceedings.iclr.cc/paper_files/paper/2026/hash/f54c9fc57aa6e1c72400cc127917fcf8-Abstract-Conference.html) | — |
| AAAI 2026 · Demonstration | [AssetOpsBench-Live: Privacy-Aware Online Evaluation of Multi-Agent Performance in Industrial Operations](https://ojs.aaai.org/index.php/AAAI/article/view/42372) | [Publication record](https://research.ibm.com/publications/assetopsbench-live-privacy-aware-online-evaluation-of-multi-agent-performance-in-industrial-operations) |
| AAAI 2026 | [SPIRAL: Symbolic LLM Planning via Grounded and Reflective Search](https://ojs.aaai.org/index.php/AAAI/article/view/40975) | [Code](https://github.com/IBM/SPIRAL) |
| IAAI 2026 · Deployed Applications | [Deployed AI Agents for Industrial Asset Management: CodeReAct Framework for Event Analysis and Work Order Automation](https://ojs.aaai.org/index.php/AAAI/article/view/41453) | [Publication record](https://research.ibm.com/publications/deployed-ai-agents-for-industrial-asset-management-codereact-framework-for-event-analysis-and-work-order-automation) |
| IAAI 2026 | [Diversity Meets Relevancy: Multi-Agent Knowledge Probing for Industry 4.0 Applications](https://ojs.aaai.org/index.php/AAAI/article/view/41459) | [Publication record](https://research.ibm.com/publications/diversity-meets-relevancy-multi-agent-knowledge-probing-for-industry-40-applications) |
| 2026 · Preprint | [Beyond Static Leaderboards: Predictive Validity for the Evaluation of LLM Agents](https://arxiv.org/abs/2606.19704) | — |
| 2026 · Preprint | [Results and Retrospective Analysis of the CODS 2025 AssetOpsBench Challenge](https://arxiv.org/abs/2605.08518) | — |

Each release has its own task and evaluation protocol. PHMForge’s Harbor adaptation works from data and has a different setup from its MCP-paper evaluation; compare scores within their stated release and protocol.

The [research and community directory](docs/research-and-community.md) retains the full paper portfolio, public dataset links, tutorials, reuse records and dated project metrics.

<a id="citation-and-license"></a>

## Cite Us

Please cite the [AssetOpsBench paper](https://arxiv.org/abs/2506.03828) when using the published benchmark. Companion datasets and benchmarks have their own citation records, linked above. For published results, record the dataset revision, code version, model and evaluation protocol.

[Apache 2.0 license](LICENSE) · [Documentation index](docs/README.md)
