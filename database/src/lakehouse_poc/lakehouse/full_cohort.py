"""Full TCGA lung case discovery, resumable clinical downloads and patient publishing.

The original ten-person multimodal sample is left intact. This separate profile
includes every returned case, irrespective of CT, gene-expression or survival data.
"""
from __future__ import annotations
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import tempfile
import time
from uuid import UUID

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ..extractors.landing import target_path
from .pilot_inputs import canonical, digest, read_export, clinical_projection, require
from .prototype import publish_inputs

API = 'https://api.gdc.cancer.gov'
PROJECTS = ('TCGA-LUAD', 'TCGA-LUSC')
FORMAT = 'vht-full-clinical-1'


def session():
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=1, status_forcelist=[429,500,502,503,504],
                  allowed_methods=['GET'], respect_retry_after_header=False)
    s.mount('https://', HTTPAdapter(max_retries=retry))
    return s


def pages(s, endpoint, filters, fields, page_size=200):
    """Stable ordering; fail on incomplete, duplicate or changing pagination."""
    hits, seen, expected, offset = [], set(), None, 0
    key = 'case_id' if endpoint == 'cases' else 'file_id'
    while True:
        r = s.get(f'{API}/{endpoint}', params=dict(filters=canonical(filters),
            fields=fields, size=page_size, **{'from':offset, 'sort':f'{key}:asc'}), timeout=(15,90))
        r.raise_for_status()
        data = r.json()['data']
        total = int(data['pagination']['total'])
        require(expected is None or expected == total, 'GDC results changed during pagination. Retry discovery.')
        expected = total
        chunk = data['hits']
        require(bool(chunk) or offset == total, 'GDC returned an incomplete page.')
        for item in chunk:
            identity = item[key]
            require(identity not in seen, 'Duplicate GDC result across pages. Retry discovery.')
            seen.add(identity)
            hits.append(item)
        offset += len(chunk)
        require(offset <= total, 'GDC pagination count exceeded its declared total.')
        if offset == total:
            return hits


def in_filter(field, values):
    return {'op':'in', 'content':{'field':field, 'value':list(values)}}


def atomic_json(path, value):
    """Replace JSON atomically, allowing short-lived Windows file locks.

    A unique temporary file avoids collisions with stale .tmp files. It is
    closed before replacement. Never delete or truncate the existing report
    as a fallback: readers must see a complete old or new JSON document.
    """
    path = Path(path)
    payload = canonical(value) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
            dir=path.parent, prefix=path.name + '.', suffix='.tmp',
            delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(payload)
    for attempt in range(8):
        try:
            temporary.replace(path)
            return
        except PermissionError as exc:
            if attempt == 7:
                raise PermissionError(
                    f'Cannot replace {path} after 8 attempts. The file may be '
                    'locked or the folder may not be writable. Close programs '
                    'using this report; if this is a synced folder, pause sync '
                    'and rerun this step. Verified downloads can be reused. '
                    f'The pending JSON is retained at {temporary}.'
                ) from exc
            if attempt == 0:
                print(f'Temporary access denial writing {path.name}; retrying...', flush=True)
            time.sleep(min(0.1 * (2 ** attempt), 1.6))


def discover(plan_path, projects=PROJECTS, client=None):
    """Pin full cases and candidate XML metadata once; reruns reuse this plan."""
    plan_path = Path(plan_path)
    projects = sorted(set(projects))
    require(bool(projects) and set(projects) <= set(PROJECTS), 'Choose LUAD, LUSC or both.')
    if plan_path.exists():
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        validate_plan(plan)
        require(plan['projects'] == projects, 'Existing plan has different cohorts; use another plan path.')
        return plan
    owns = client is None
    s = client or session()
    try:
        cases = pages(s, 'cases', in_filter('project.project_id', projects),
                      'case_id,submitter_id,project.project_id')
        filters = {'op':'and','content':[
            in_filter('cases.project.project_id',projects), in_filter('access',['open']),
            in_filter('data_type',['Clinical Supplement']), in_filter('data_format',['BCR XML'])]}
        files = pages(s,'files',filters,
            'file_id,file_name,file_size,md5sum,data_format,data_type,access,updated_datetime,'
            'cases.case_id,cases.submitter_id,cases.project.project_id')
    finally:
        if owns: s.close()
    plan = dict(format=FORMAT, projects=projects, retrieved_at=datetime.now(timezone.utc).isoformat(),
                cases=cases, files=files,
                policy='All project cases; use one unambiguous open BCR XML. No imaging requirement.')
    validate_plan(plan)
    atomic_json(plan_path,plan)
    return plan


def validate_plan(plan):
    require(plan.get('format') == FORMAT, 'Unsupported full-cohort plan format.')
    require(bool(plan['projects']) and set(plan['projects']) <= set(PROJECTS), 'Invalid planned cohorts.')
    cases, patients = {}, set()
    for c in plan['cases']:
        cid, pid, project = c['case_id'],c['submitter_id'],c['project']['project_id']
        UUID(cid)
        require(re.fullmatch(r'TCGA-[A-Za-z0-9]{2}-[A-Za-z0-9]{4}',pid) is not None, 'Invalid patient barcode.')
        require(project in plan['projects'] and cid not in cases and pid not in patients,
                'Duplicate case/patient identity or wrong project in plan.')
        cases[cid] = c
        patients.add(pid)
    require(bool(cases),'GDC returned no cases for the selected projects.')
    ids = set()
    for f in plan['files']:
        UUID(f['file_id'])
        require(f['file_id'] not in ids,'Duplicate file UUID.')
        ids.add(f['file_id'])
        require(f['access']=='open' and f['data_type']=='Clinical Supplement'
                and f['data_format']=='BCR XML','Unexpected clinical file type/access.')
        name=f['file_name']
        require(isinstance(name,str) and bool(name) and name not in ('.','..')
                and not any(ch in name for ch in '/\\:'), 'Unsafe GDC filename.')
        require(re.fullmatch('[a-fA-F0-9]{32}',f['md5sum']) is not None
                and int(f['file_size'])>0,'Invalid clinical checksum or size.')
        require(len(f['cases'])==1,'Clinical XML must belong to exactly one case.')
        c=f['cases'][0]
        require(c['case_id'] in cases,'File references a case outside the discovered cohort.')
        expected=cases[c['case_id']]
        require(c['submitter_id']==expected['submitter_id']
                and c['project']['project_id']==expected['project']['project_id'],
                'File patient/project identity contradicts case listing.')


def candidates(plan):
    found={c['case_id']:[] for c in plan['cases']}
    for f in plan['files']:
        found[f['cases'][0]['case_id']].append(f)
    return found


def file_row(f):
    c=f['cases'][0]
    return dict(f,project_id=c['project']['project_id'],case_id=c['case_id'],
                case_submitter_id=c['submitter_id'])


def file_ok(path,f):
    if not path.is_file() or path.stat().st_size!=int(f['file_size']): return False
    return hashlib.md5(path.read_bytes()).hexdigest()==f['md5sum'].lower()


def download_one(s, f, raw_root):
    dest=target_path(Path(raw_root),file_row(f))
    if file_ok(dest,f): return 'already_verified'
    dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=dest.with_name(dest.name+'.part')
    try:
        with s.get(f"{API}/data/{f['file_id']}",stream=True,timeout=(15,90)) as r:
            r.raise_for_status()
            with tmp.open('wb') as out:
                count=0
                for chunk in r.iter_content(1<<20):
                    count+=len(chunk)
                    require(count<=int(f['file_size']),'Downloaded file exceeds declared size.')
                    out.write(chunk)
        require(file_ok(tmp,f),'Downloaded clinical file size/checksum mismatch.')
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return 'downloaded'


def download_plan(plan, raw_root, report_path, client=None):
    validate_plan(plan)
    by_case=candidates(plan)
    rows=[]

    def fetch_case(c):
        files=by_case[c['case_id']]
        row=dict(patient_id=c['submitter_id'],project_id=c['project']['project_id'],file_count=len(files))
        if len(files)!=1:
            row['status']='no_clinical_xml' if not files else 'ambiguous_clinical_xml'
        else:
            row['file_id']=files[0]['file_id']
            try:
                if client is not None:
                    row['status']=download_one(client,files[0],raw_root)
                else:
                    with session() as s:
                        row['status']=download_one(s,files[0],raw_root)
            except (requests.RequestException,OSError,ValueError) as exc:
                row.update(status='download_failed',error=str(exc))
        return row

    # Four independent sessions bound concurrency; publication stays single-writer.
    with ThreadPoolExecutor(max_workers=1 if client is not None else 4) as pool:
        pending=[pool.submit(fetch_case,c) for c in plan['cases']]
        for future in as_completed(pending):
            rows.append(future.result())
            rows.sort(key=lambda r:r['patient_id'])
            atomic_json(report_path,dict(total_cases=len(plan['cases']),processed=len(rows),patients=rows))
            if len(rows)%25==0 or len(rows)==len(plan['cases']):
                print(f'Clinical download: {len(rows)}/{len(plan["cases"])} cases checked.',flush=True)
    return rows


def patient_inputs(case, files, archive, export, raw_root):
    pid,project=case['submitter_id'],case['project']['project_id']
    sources={'metadata.zip':archive,'case.json':canonical(case).encode(),
             'clinical_candidates.json':canonical(files).encode(),
             'ct_references.tsv':b'project_id\tparticipant_id\tcollection\tstudy_instance_uid\tseries_instance_uid\tmodality\timage_count\n'}
    if len(files)==1:
        f=files[0]
        path=target_path(Path(raw_root),file_row(f))
        require(file_ok(path,f),f'Missing/corrupt clinical XML for {pid}; rerun the download cell.')
        xml=path.read_bytes()
        require(len(xml)==int(f['file_size']) and hashlib.md5(xml).hexdigest()==f['md5sum'].lower(),
                'Clinical file changed while reading.')
        participant,clinical=clinical_projection(xml,case['case_id'],pid,project)
        sources['clinical.xml']=xml
        clinical_source='clinical.xml'
        manifest=file_row(f)
        status='clinical_xml'
    else:
        status='no_clinical_xml' if not files else 'ambiguous_clinical_xml'
        participant=dict(project_id=project,case_id=case['case_id'],gender=None,
            age_at_initial_pathologic_diagnosis=None,
            source_values_json=canonical({'clinical_import_status':status,'gdc_case':case}))
        clinical=[]
        clinical_source='case.json'
        manifest={'clinical_import_status':status,'candidate_file_ids':[f['file_id'] for f in files]}
    inputs=dict(participant_id=pid,participant=participant,clinical=clinical,
        clinical_source=clinical_source,clinical_manifest=manifest,export=export,ct_references=[],
        annotations=[a for a in export['imaging_manifest.json']['studies']
                     if a['patient_id']==pid and a['cohort_id']==project],sources=sources)
    return inputs,status


def publish_plan(plan, metadata_zip, raw_root, output, report_path):
    validate_plan(plan)
    archive=Path(metadata_zip).read_bytes()
    require(len(archive)<=32_000_000,'Imaging metadata ZIP exceeds limit.')
    export=read_export(archive)
    by_case=candidates(plan)
    rows=[]
    code_hash=digest(Path(__file__).read_bytes())
    for i,c in enumerate(sorted(plan['cases'],key=lambda c:c['submitter_id']),1):
        row=dict(patient_id=c['submitter_id'],project_id=c['project']['project_id'])
        try:
            inputs,clinical_status=patient_inputs(c,by_case[c['case_id']],archive,export,raw_root)
            result=publish_inputs(inputs,Path(output),{'full_cohort_code_sha256':code_hash})
            row.update(status='published',clinical_status=clinical_status,bundle_id=result['bundle_id'],
                       clinical_records=result['counts']['clinical_facts'],
                       annotation_sets=result['counts']['annotations'],mesh_references=result['counts']['model_assets'])
        except (ValueError,OSError) as exc:
            row.update(status='failed',error=str(exc))
        rows.append(row)
        atomic_json(report_path,dict(total_cases=len(plan['cases']),processed=len(rows),patients=rows))
        if i%10==0 or i==len(plan['cases']):
            print(f'Publish: {i}/{len(plan["cases"])} processed; '
                  f'{sum(r["status"]=="failed" for r in rows)} failed.',flush=True)
    return rows


def summary(plan):
    by_case=candidates(plan)
    return dict(cases_by_cohort=dict(Counter(c['project']['project_id'] for c in plan['cases'])),
        cases_total=len(plan['cases']),clinical_files=len(plan['files']),
        cases_with_one_xml=sum(len(f)==1 for f in by_case.values()),
        cases_without_xml=sum(not f for f in by_case.values()),
        cases_with_multiple_xml=sum(len(f)>1 for f in by_case.values()),
        download_MB=round(sum(int(f[0]['file_size']) for f in by_case.values() if len(f)==1)/1e6,2))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['discover','download','publish'])
    parser.add_argument('--plan',type=Path,default=Path('data/full_cohort/plan.json'))
    parser.add_argument('--project',action='append',choices=PROJECTS)
    parser.add_argument('--raw-root',type=Path,default=Path('data/raw/gdc'))
    parser.add_argument('--output',type=Path,default=Path('data/lakehouse_pilot'))
    parser.add_argument('--metadata-zip',type=Path)
    args=parser.parse_args(argv)
    if args.action=='discover':
        plan=discover(args.plan,args.project or PROJECTS)
        print(json.dumps(summary(plan),indent=2));return
    plan=json.loads(args.plan.read_text(encoding='utf-8'))
    if args.action=='download':
        rows=download_plan(plan,args.raw_root,args.plan.parent/'download_report.json')
        failures=sum(r['status']=='download_failed' for r in rows)
    else:
        require(args.metadata_zip is not None,'--metadata-zip is required for publishing.')
        rows=publish_plan(plan,args.metadata_zip,args.raw_root,args.output,args.plan.parent/'publication_report.json')
        failures=sum(r['status']=='failed' for r in rows)
    print(json.dumps(dict(Counter(r['status'] for r in rows)),indent=2))
    if failures: raise SystemExit(f'{failures} cases failed. See the report, fix the cause, then rerun this step.')


if __name__=='__main__': main()
