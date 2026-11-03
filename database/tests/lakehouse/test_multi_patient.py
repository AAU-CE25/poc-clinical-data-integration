"""Patient isolation, clinical-only publications and repeatable cohort publishing."""
import copy
import csv
import hashlib
import json

import pytest
from deltalake import DeltaTable
from lakehouse_poc.lakehouse import prototype as p
from lakehouse_poc.lakehouse import pilot_inputs as source
from lakehouse_poc.extractors.landing import target_path
from test_prototype import pilot, csv_text, XML, CASE, PID, delta_rows

OTHER = 'TCGA-34-5231'
OTHER_CASE = '00000000-0000-0000-0000-000000000002'


def add_patient(kwargs):
    def read(path):
        with path.open() as f:
            return list(csv.DictReader(f, delimiter='\t'))
    members = read(kwargs['cohort'])
    members.append(dict(project_id='TCGA-LUSC',participant_id=OTHER,case_id=OTHER_CASE))
    kwargs['cohort'].write_text(csv_text(members,'\t'))
    original = read(kwargs['manifest'])
    xml = XML.replace(PID.encode(),OTHER.encode()).replace(CASE.encode(),OTHER_CASE.encode())
    extra = [dict(r,project_id='TCGA-LUSC',case_submitter_id=OTHER,case_id=OTHER_CASE,
                  file_id=r['file_id']+'-other',md5sum=hashlib.md5(xml).hexdigest(),file_size=str(len(xml))) for r in original]
    kwargs['manifest'].write_text(csv_text(original+extra,'\t'))
    row = next(r for r in extra if r['data_type']=='Clinical Supplement')
    path = target_path(kwargs['raw_root'],row)
    path.parent.mkdir(parents=True)
    path.write_bytes(xml)
    refs = read(kwargs['imaging_manifest'])
    refs.append(dict(project_id='TCGA-LUSC',collection='TCGA-LUSC',participant_id=OTHER,
                     study_instance_uid='3.1',series_instance_uid='3.1.2',modality='CT',image_count='2'))
    kwargs['imaging_manifest'].write_text(csv_text(refs,'\t'))
    return path


def test_cohort_preserves_patient_identity_and_allows_no_annotations(pilot):
    archive,kwargs,_,_=pilot
    add_patient(kwargs)
    results=p.run_cohort(archive,**kwargs)
    assert results['patients']==2
    ids={r['participant_id']:r['bundle_id'] for r in results['publications']}
    for pid,bid in ids.items():
        b=p.read_bundle(kwargs['output'],bid)
        assert all(r['participant_id']==pid for rows in b['records'].values() for r in rows)
        assert b['records']['participants'][0]['project_id']==('TCGA-LUSC' if pid==OTHER else 'TCGA-LUAD')
    b=p.read_bundle(kwargs['output'],ids[OTHER])
    assert len(b['records']['clinical_facts'])==5
    assert b['records']['annotations']==[] and b['records']['model_assets']==[]
    # Repeat the entire batch after other patients changed shared Delta versions.
    versions={n:DeltaTable(str(kwargs['output']/'silver'/n)).version() for n in p.SILVER_TABLES}
    again=p.run_cohort(archive,**kwargs)
    assert results==again
    assert len(delta_rows(kwargs['output'],'patient_bundles','gold'))==2
    assert versions=={n:DeltaTable(str(kwargs['output']/'silver'/n)).version() for n in p.SILVER_TABLES}


def test_existing_snapshot_survives_another_patient(pilot):
    archive,kwargs,_,_=pilot
    add_patient(kwargs)
    first=p.run(archive,**kwargs)
    old=p.read_bundle(kwargs['output'],first['bundle_id'])
    p.run(archive,participant_id=OTHER,**kwargs)
    assert p.read_bundle(kwargs['output'],first['bundle_id'])==old
    assert p.run(archive,**kwargs)==first


def test_unknown_patient_rejected(pilot):
    archive,kwargs,_,_=pilot
    with pytest.raises(ValueError,match='exactly once'):
        p.run(archive,participant_id='TCGA-00-XXXX',**kwargs)
    assert not (kwargs['output']/'gold').exists()


def test_missing_patient_input_prevents_batch_writes(pilot):
    archive,kwargs,_,_=pilot
    add_patient(kwargs).unlink()
    with pytest.raises(ValueError,match='Missing:'):
        p.run_cohort(archive,**kwargs)
    assert not (kwargs['output']/'silver').exists()


def test_wrong_xml_identity_rejected_even_if_checksum_matches(pilot):
    archive,kwargs,_,_=pilot
    path=add_patient(kwargs)
    path.write_bytes(XML)
    with kwargs['manifest'].open() as f:
        rows=list(csv.DictReader(f,delimiter='\t'))
    for row in rows:
        if row['case_submitter_id']==OTHER:
            row.update(md5sum=hashlib.md5(XML).hexdigest(),file_size=str(len(XML)))
    kwargs['manifest'].write_text(csv_text(rows,'\t'))
    with pytest.raises(ValueError,match='identity contradicts'):
        p.run_cohort(archive,**kwargs)
    assert not (kwargs['output']/'silver').exists()


def test_mixed_patient_graph_rejected(pilot):
    archive,kwargs,_,_=pilot
    result=p.run(archive,**kwargs)
    tables=copy.deepcopy(p.read_bundle(kwargs['output'],result['bundle_id'])['records'])
    tables['clinical_facts'][0]['participant_id']=OTHER
    with pytest.raises(ValueError,match='Mixed participant'):
        p.validate_graph(tables)


def test_gold_patient_tampering_rejected(pilot):
    import pyarrow as pa
    from deltalake import write_deltalake
    archive,kwargs,_,_=pilot
    result=p.run(archive,**kwargs)
    path=kwargs['output']/'gold'/'patient_bundles'
    rows=DeltaTable(str(path)).to_pyarrow_table().to_pylist()
    rows[0]['participant_id']=OTHER
    write_deltalake(str(path),pa.Table.from_pylist(rows,schema=p.schemas()['bundles']),mode='overwrite')
    with pytest.raises(ValueError,match='Gold row/payload'):
        p.read_bundle(kwargs['output'],result['bundle_id'])


def test_all_patients_cli(pilot,capsys):
    archive,kwargs,_,_=pilot
    add_patient(kwargs)
    args=['--metadata-zip',str(archive),'--all-patients']
    for key,value in kwargs.items():
        args.extend(['--'+key.replace('_','-'),str(value)])
    p.main(args)
    text=capsys.readouterr().out
    assert '"patients":2' in text
