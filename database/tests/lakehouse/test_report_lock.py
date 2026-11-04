"""Progress report replacement under transient and persistent file locks."""
import errno
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from lakehouse_poc.lakehouse import full_cohort as f


def test_atomic_report_replace(tmp_path):
    target=tmp_path/'report.json'
    target.write_text('{"processed":1}')
    f.atomic_json(target,{'processed':2})
    assert json.loads(target.read_text())=={'processed':2}
    assert not list(tmp_path.glob('*.tmp'))


@pytest.mark.parametrize('existing', [False,True])
def test_transient_lock_preserves_report_then_succeeds(tmp_path,monkeypatch,existing):
    target=tmp_path/'report.json'
    if existing: target.write_text('{"processed":1}')
    original=Path.replace
    attempts=[]
    sleep=Mock()
    def locked_replace(source,destination):
        attempts.append(source)
        if len(attempts)<3:
            if existing: assert json.loads(target.read_text())=={'processed':1}
            else: assert not target.exists()
            raise PermissionError(errno.EACCES,'simulated sharing violation')
        return original(source,destination)
    monkeypatch.setattr(Path,'replace',locked_replace)
    monkeypatch.setattr(f.time,'sleep',sleep)
    f.atomic_json(target,{'processed':2})
    assert len(attempts)==3
    assert sleep.call_count==2
    assert json.loads(target.read_text())=={'processed':2}
    assert not list(tmp_path.glob('*.tmp'))


def test_persistent_lock_is_bounded_and_retains_both_versions(tmp_path,monkeypatch):
    target=tmp_path/'report.json'; target.write_text('{"processed":1}')
    locked=Mock(side_effect=PermissionError(errno.EACCES,'simulated lock'))
    sleep=Mock()
    monkeypatch.setattr(Path,'replace',locked)
    monkeypatch.setattr(f.time,'sleep',sleep)
    with pytest.raises(PermissionError,match='after 8 attempts') as error:
        f.atomic_json(target,{'processed':2})
    assert locked.call_count==8 and sleep.call_count==7
    assert sum(call.args[0] for call in sleep.call_args_list)==pytest.approx(6.3)
    assert json.loads(target.read_text())=={'processed':1}
    pending=list(tmp_path.glob('report.json.*.tmp'))
    assert len(pending)==1
    assert json.loads(pending[0].read_text())=={'processed':2}
    assert str(pending[0]) in str(error.value)


def test_stale_old_temp_file_is_not_used(tmp_path):
    target=tmp_path/'report.json'
    stale=tmp_path/'report.json.tmp'; stale.write_text('old incomplete content')
    f.atomic_json(target,{'processed':2})
    assert json.loads(target.read_text())=={'processed':2}
    assert stale.read_text()=='old incomplete content'


def test_unexpected_io_error_is_not_hidden(tmp_path,monkeypatch):
    target=tmp_path/'report.json';target.write_text('{"processed":1}')
    monkeypatch.setattr(Path,'replace',Mock(side_effect=OSError(errno.ENOSPC,'disk full')))
    sleep=Mock();monkeypatch.setattr(f.time,'sleep',sleep)
    with pytest.raises(OSError) as error:f.atomic_json(target,{'processed':2})
    assert error.value.errno==errno.ENOSPC
    assert sleep.call_count==0
    assert json.loads(target.read_text())=={'processed':1}


def test_download_report_survives_brief_lock(tmp_path,monkeypatch):
    plan={'format':f.FORMAT,'projects':['TCGA-LUAD'],'files':[],
          'cases':[{'case_id':'00000000-0000-0000-0000-000000000001',
                    'submitter_id':'TCGA-AA-0001','project':{'project_id':'TCGA-LUAD'}}]}
    original=Path.replace; calls=[]
    def flaky(source,destination):
        calls.append(source)
        if len(calls)==1:raise PermissionError('simulated lock')
        return original(source,destination)
    monkeypatch.setattr(Path,'replace',flaky)
    monkeypatch.setattr(f.time,'sleep',Mock())
    rows=f.download_plan(plan,tmp_path/'raw',tmp_path/'report.json',client=Mock())
    assert rows[0]['status']=='no_clinical_xml'
    assert json.loads((tmp_path/'report.json').read_text())['processed']==1
