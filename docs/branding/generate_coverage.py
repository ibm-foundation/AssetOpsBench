#!/usr/bin/env python3
"""Generate aggregate graphics from an allowlist of pinned public metadata; no dataset export."""
from pathlib import Path
import json,re,hashlib,collections,html
import argparse
parser=argparse.ArgumentParser(description="Regenerate aggregate README coverage from checksum-pinned public release files only.")
parser.add_argument("source_dir",type=Path,help="Directory containing the public files and revision text files listed in docs/public-coverage.md")
args=parser.parse_args()
cache=args.source_dir
repo=Path(__file__).resolve().parents[2]
# The reviewed provenance document is the single source of checksum and revision pins.
provenance=(repo/"docs/public-coverage.md").read_text()
EXPECTED_NAMES = ['AssetOpsBench-data_asset_compressor_utterance.jsonl', 'AssetOpsBench-data_asset_hydrolicpump_utterance.jsonl', 'AssetOpsBench-data_scenarios_all_utterance.jsonl', 'AssetOpsBench-data_task_failure_mapping_senarios.jsonl', 'AssetOpsBench-data_task_phm_utterance.jsonl', 'AssetOpsBench-data_task_rule_monitoring_scenarios.jsonl', 'DiagnosticIQ-data.jsonl', 'FailureSensorIQ-failuresensoriq_standard_all.jsonl', 'PHMForge-data_all.jsonl']
EXPECTED_FILES=dict(re.findall(r"\| `([^`]+\.jsonl)` \| [\d,]+ \| `([0-9a-f]{64})` \|",provenance))
if set(EXPECTED_FILES)!=set(EXPECTED_NAMES):
 raise SystemExit("Public checksum manifest does not match the allowed source filenames")
EXPECTED_REVISIONS=dict(re.findall(r"datasets/ibm-research/(AssetOpsBench|PHMForge|FailureSensorIQ)/tree/([0-9a-f]{40})",provenance))
if set(EXPECTED_REVISIONS)!={"AssetOpsBench","PHMForge","FailureSensorIQ"}:
 raise SystemExit("Public revision pins are missing")
for name,digest in EXPECTED_FILES.items():
 if hashlib.sha256((cache/name).read_bytes()).hexdigest()!=digest:
  raise SystemExit("Public input checksum mismatch: "+name)
for name,revision in EXPECTED_REVISIONS.items():
 if (cache/(name+"-revision.txt")).read_text().strip()!=revision:
  raise SystemExit("Public revision mismatch: "+name)

families=['Data access and integration','Work-order analytics','Failure knowledge and sensors','Condition monitoring and diagnosis','Prognostics and degradation','Maintenance decisions and actions','Cross-domain workflows']
assets=['HVAC / thermal','Pumps / hydraulics','Compressors / fans','Motors / generators','Engines / turbines','Bearings / gearboxes','Electrical / facilities','Battery cells']
F=dict(zip(['access','wo','failure','condition','rul','action','cross'],families))

def group_asset(value):
 v=str(value).strip().casefold();out=[]
 if any(t in v for t in ['chiller','ahu','air handling','air-handling','boiler','crac','cooling tower','hxu','heat exchang','plate & frame','vav','piu']):out.append(assets[0])
 if any(t in v for t in ['pump','hydraulic','hydrolic']):out.append(assets[1])
 if any(t in v for t in ['compressor','fan']) and 'turbofan' not in v:out.append(assets[2])
 if any(t in v for t in ['motor','generator']):out.append(assets[3])
 if any(t in v for t in ['engine','turbine','turbofan']):out.append(assets[4])
 if any(t in v for t in ['bearing','gearbox','rotor']):out.append(assets[5])
 if any(t in v for t in ['transformer','meter','lighting','pdu','ups']):out.append(assets[6])
 if any(t in v for t in ['battery','lithium']):out.append(assets[7])
 return out

def classify_aob(x,filename):
 if 'hydrolicpump' in filename:return F['condition']
 if 'compressor_utterance' in filename:return F['rul'] if 'Prediction' in x['category'] or 'Warning' in x['category'] else F['condition']
 t=x['type'].casefold()
 if t=='iot':return F['access']
 if t=='workorder':return F['wo']
 if t=='fmsr':return F['failure']
 if t=='multiagent':return F['cross']
 if t=='monitoring rule':return F['condition']
 if t=='phm':return {'RUL Prediction':F['rul'],'Fault Classification':F['condition'],'Engine Health Analysis':F['condition'],'Safety/Policy Evaluation':F['action'],'Cost-Benefit Analysis':F['action']}[x['category']]
 if t=='tsfm':return F['access'] if int(x['id'])<=215 else F['rul'] if int(x['id'])<=221 else F['condition']
 raise ValueError((filename,x['id'],t))
rows=[];sources=[]
for f in [cache/name for name in sorted(EXPECTED_FILES)]:
 if f.name.startswith('AssetOpsBench-'):bench='AssetOpsBench';unit='scenario records';source_field='entity'
 elif f.name.startswith('PHMForge-'):bench='PHMForge';unit='scenario records';source_field='asset_class'
 elif f.name.startswith('FailureSensorIQ-'):bench='FailureSensorIQ';unit='QA records';source_field='asset_name'
 elif f.name=='DiagnosticIQ-data.jsonl':bench='DiagnosticIQ';unit='QA records';source_field='asset_type'
 else:continue
 d=[json.loads(l) for l in f.read_text().splitlines() if l.strip()]
 sources.append((bench,f.name,len(d),hashlib.sha256(f.read_bytes()).hexdigest()))
 for n,x in enumerate(d):
  if bench=='AssetOpsBench':family=classify_aob(x,f.name)
  elif bench=='PHMForge':family={'Health Analysis':F['condition'],'Fault Classification':F['condition'],'RUL Prediction':F['rul'],'Safety/Policy Evaluation':F['action'],'Cost-Benefit Analysis':F['action']}[x['task_category']]
  elif bench=='FailureSensorIQ':family=F['failure']
  else:family=F['action']
  rows.append({'benchmark':bench,'family':family,'assets':group_asset(x.get(source_field,'')),'unit':unit,'prompt':x.get('text',x.get('question','')),'id':str(x.get('id',n)),'source':f.name})
counts={b:collections.Counter(r['family'] for r in rows if r['benchmark']==b) for b in ['AssetOpsBench','PHMForge','DiagnosticIQ','FailureSensorIQ']}
colors=['#4141F5','#087F8C','#A76812','#27823A'];y=66;parts=[]
for (bench,c),color in zip(counts.items(),colors):
 total=sum(c.values());unit='QA records' if bench in ['DiagnosticIQ','FailureSensorIQ'] else 'scenario records'
 parts.append(f'<rect x="20" y="{y}" width="960" height="36" fill="{color}" opacity="0.1"/><text x="32" y="{y+24}" fill="{color}" font-size="18" font-weight="700">{bench}</text><text x="965" y="{y+24}" text-anchor="end" fill="{color}" font-size="16" font-weight="700">{total:,} {unit}</text>');y+=62
 for family in families:
  n=c[family]
  if not n:continue
  width=430*n/max(c.values())
  parts.append(f'<text x="32" y="{y}" font-size="15">{html.escape(family)}</text><rect x="450" y="{y-14}" width="430" height="18" fill="#EFF1F5"/><rect x="450" y="{y-14}" width="{width:.2f}" height="18" fill="{color}"/><text x="965" y="{y}" text-anchor="end" font-size="16" font-weight="700">{n:,}</text>');y+=33
 y+=15
foot=['Pinned public release records; one primary family per record. Bars scale within each benchmark.','Scenario records and QA records are different units. Releases overlap; no combined total is reported.','Counts describe source records, not validated Harbor packages or measured agent capabilities.']
for line in foot:parts.append(f'<text x="28" y="{y}" font-size="13">{line}</text>');y+=22
svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="{y+12}" viewBox="0 0 1000 {y+12}" role="img" aria-labelledby="title desc"><title id="title">Public task-family coverage</title><desc id="desc">Benchmark-specific family counts from pinned public release files; scenario and question units are separate, and releases overlap.</desc><rect width="1000" height="{y+12}" fill="#FFFFFF"/><g font-family="Arial,Helvetica,sans-serif" fill="#182338"><text x="28" y="36" font-size="21" font-weight="700">PUBLIC TASK-FAMILY COVERAGE</text>'+''.join(parts)+'</g></svg>\n'
(repo/'docs/branding/task-coverage.svg').write_text(svg)
# Matrix records observed public source asset labels only.
observed={(r['family'],a) for r in rows for a in r['assets']}
y=89;parts=[]
for j,a in enumerate(assets):
 # Split column labels at slash into compact two-line headings.
 names=a.split(' / ')
 for k,t in enumerate(names):parts.append(f'<text x="{385+j*73}" y="{38+k*16}" text-anchor="middle" font-size="11">{html.escape(t)}</text>')
for i,family in enumerate(families):
 yy=y+i*39;parts.append(f'<rect x="20" y="{yy-20}" width="960" height="36" fill="{"#F4F6FA" if i%2==0 else "#FFFFFF"}"/><text x="28" y="{yy+3}" font-size="14">{html.escape(family)}</text>')
 for j,a in enumerate(assets):parts.append(f'<circle cx="{385+j*73}" cy="{yy-2}" r="7" fill="{"#4141F5" if (family,a) in observed else "#DFE3EB"}"/>')
y+=len(families)*39
parts.append(f'<text x="28" y="{y+15}" font-size="13">Purple: observed in public source asset labels. Gray: not established in those labels.</text>');parts.append(f'<text x="28" y="{y+36}" font-size="13">Broad asset groups; a record can support multiple groups. Coverage is not performance.</text>')
(repo/'docs/branding/asset-coverage.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="{y+55}" viewBox="0 0 1000 {y+55}" role="img" aria-labelledby="title desc"><title id="title">Public task-family by asset-group coverage</title><desc id="desc">Presence-only matrix derived from explicit public entity, asset_class, asset_type and asset_name fields. Gray cells mean not established, not absence.</desc><rect width="1000" height="{y+55}" fill="white"/><g font-family="Arial,Helvetica,sans-serif" fill="#182338">'+''.join(parts)+'</g></svg>\n')
# Provenance is public-only. No task text, reference answer, or task-level mapping exported.
revs={b:(cache/(b+'-revision.txt')).read_text().strip() for b in ['AssetOpsBench','PHMForge','FailureSensorIQ']}
text='''# Public coverage and taxonomy

The README graphic and matrix describe pinned public source records. Source-record counts are separate from Harbor package availability and agent performance.

## What is counted

| Benchmark | Selected scope | Unit | Records |
| --- | --- | --- | ---: |
'''
for b,c in counts.items():text+=f'| {b} | '+{'AssetOpsBench':'Six scenario configurations; samples and mirrored FailureSensorIQ files excluded','PHMForge':'`all` configuration; alternate operator phrasing not counted twice','DiagnosticIQ':'Kaggle version 4, base `DiagnosticIQ/data.jsonl` only','FailureSensorIQ':'`failuresensoriq_standard/all.jsonl` only; other variants excluded'}[b]+f' | {"QA records" if b in ["DiagnosticIQ","FailureSensorIQ"] else "scenario records"} | {sum(c.values()):,} |\n'
text+='''
The historical AssetOpsBench paper reports 141 curated scenarios (99 single-agent, 42 multi-agent); that paper cohort is different from the current multi-configuration source inventory. The PHMForge source inventory has 99 scenarios, whereas its public Harbor adaptation contains 123 packages because some scenarios have two phrasings. DiagnosticIQ’s paper and dataset revisions also use different source-rule counts; this page counts released question records, not rules.

Each row is scoped independently. QA questions and agent scenarios are different units. There is no summed ecosystem total and no pooled proportional scale.

## Primary task-family crosswalk

| Public source label | Primary task family |
| --- | --- |
| AssetOpsBench IoT; TSFM model-catalog queries 201–215 | Data access and integration |
| AssetOpsBench Workorder | Work-order analytics |
| AssetOpsBench FMSR; FailureSensorIQ base QA | Failure knowledge and sensors |
| Monitoring rules; hydraulic-pump condition scenarios; compressor health assessment/monitoring; PHM Health/Fault Classification; TSFM 222–223 | Condition monitoring and diagnosis |
| PHM RUL; compressor prediction/warning; TSFM forecasting/fine-tuning 216–221 | Prognostics and degradation |
| PHM Safety/Policy and Cost-Benefit; DiagnosticIQ base QA | Maintenance decisions and actions |
| AssetOpsBench base multiagent records | Cross-domain workflows |

One primary family is assigned per source record for this coverage view. This is an organizing crosswalk, not a validated latent capability taxonomy. Coding, file transfer, writes, clarification and verification are separate execution/capability demands; they are not inferred merely from family membership. Safety/policy records are grouped with decisions, without claiming they involve state-changing writes. Cross-domain records retain their own primary family instead of being counted repeatedly in component families.

## Asset matrix

The matrix uses explicit `entity`, `asset_class`, `asset_name` and `asset_type` fields, normalized to broad equipment groups. HVAC/thermal includes AHUs, chillers, boilers, CRACs, cooling towers, heat exchangers, VAVs and PIUs. Other columns distinguish pumps/hydraulics, compressors/fans, motors/generators, engines/turbines, bearings/gearboxes, electrical/facility equipment and battery cells. Records can support more than one group. Generic or missing labels remain unassigned. Matrix cells indicate observed source-label coverage, not counts, task completeness or successful execution. Gray means not established in these fields, not that the benchmark cannot cover it.

## Duplication and lineage

'''
norm=lambda t:re.sub(r'\s+',' ',t.strip()).casefold()
aob=[r for r in rows if r['benchmark']=='AssetOpsBench'];phm=[r for r in rows if r['benchmark']=='PHMForge'];ac=collections.Counter(norm(r['prompt']) for r in aob)
text+=f'The selected AssetOpsBench files contain {len(aob)} records and {len(ac)} distinct whitespace/case-normalized question texts. Repeated wording is retained as separate source records because text equality does not establish identical environments, references or task identity. {sum(norm(r["prompt"]) in ac for r in phm)} PHMForge question texts match selected AssetOpsBench question texts. These overlapping releases must not be added as independent tasks. IDs are scoped by source file/configuration; a repeated numeric ID in another configuration is not a unique global task ID. No semantic deduplication or cross-benchmark score comparability is claimed.\n\n'
text+='## Pinned sources\n\n'
for b,rev in revs.items():text+=f'- [{b} dataset revision](https://huggingface.co/datasets/ibm-research/{b}/tree/{rev}) — `{rev}`.\n'
text+='- [DiagnosticIQ public version 4](https://www.kaggle.com/datasets/devindesilva1710/diagnosticiq-paper-rules/versions/4).\n- [AssetOpsBench paper cohort](https://arxiv.org/html/2506.03828v4#S4.SS2).\n- [PHMForge release and packaging scope](https://huggingface.co/datasets/ibm-research/PHMForge).\n\n## File checksums\n\nThese checksums identify only public source files. No source data or task-level mappings are included in this PR.\n\n| Source cache filename | Records | SHA-256 |\n| --- | ---: | --- |\n'
for b,name,n,sha in sources:text+=f'| `{name}` | {n:,} | `{sha}` |\n'
(repo/'docs/public-coverage.md').write_text(text)

print('Public-only graphics and provenance generated; source totals:',{b:sum(c.values()) for b,c in counts.items()})
