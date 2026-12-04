"""Selection regression checks, also providing the fixture used by filter tests."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ipywidgets as widgets
import pandas as pd

from legacy.vht_lakehouse_browser import LakehouseBrowser


def snapshot(patient, bundle):
    return SimpleNamespace(root=Path('.'), bundle_id=bundle,
        participant={'participant_id':patient,'project_id':'TCGA-LUAD'}, imaging={})


class FakeDashboard:
    def __init__(self, snap):
        self.snapshot=snap
        self.widget=widgets.HTML('patient '+snap.participant['participant_id'])
        self.closed=False

    def close(self):
        self.closed=True
        self.widget.close()


def test_selection_clears_previous_patient_and_keeps_exact_view_on_filter():
    rows=pd.DataFrame([dict(participant_id=p,bundle_id=b,published_at='1',
        project_id='TCGA-LUAD',has_declared_model=False) for p,b in [('A','a'),('B','b')]])
    with patch('legacy.vht_lakehouse_browser.list_publications',return_value=rows), \
         patch('legacy.vht_lakehouse_browser.load_lakehouse_snapshot',side_effect=lambda root,bid,assets:snapshot(bid.upper(),bid)), \
         patch('legacy.vht_lakehouse_browser.LakehouseDashboard',side_effect=FakeDashboard):
        ui=LakehouseBrowser('.','.')
        try:
            ui.patient.value='A'
            first=ui.dashboard
            ui.cohort.value='TCGA-LUAD'
            assert ui.dashboard is first and not first.closed
            ui.patient.value='B'
            assert first.closed and ui.dashboard.snapshot.participant['participant_id']=='B'
            ui.patient.value=None
            assert ui.dashboard is None and not ui.body.children
        finally:
            ui.close()


def test_multiple_publications_require_selection_and_wrong_patient_fails_closed():
    rows=pd.DataFrame([dict(participant_id='A',bundle_id=b,published_at='1',
        project_id='TCGA-LUAD',has_declared_model=False) for b in ['a','a2']])
    with patch('legacy.vht_lakehouse_browser.list_publications',return_value=rows), \
         patch('legacy.vht_lakehouse_browser.load_lakehouse_snapshot',return_value=snapshot('WRONG','a')), \
         patch('legacy.vht_lakehouse_browser.LakehouseDashboard',side_effect=FakeDashboard):
        ui=LakehouseBrowser('.','.')
        try:
            assert ui.patient.value=='A' and ui.publication.value is None
            assert ui.dashboard is None
            ui.publication.value='a'
            assert ui.dashboard is None and not ui.body.children
            assert 'does not match' in ui.last_error
        finally:
            ui.close()


def test_synthetic_source_and_revision_are_visible_in_explicit_snapshot_choices():
    rows=pd.DataFrame([dict(participant_id='A',bundle_id=b,published_at='1',project_id='TCGA-LUAD',
        has_declared_model=False,source_label=label) for b,label in [
            ('real',''),('synthetic','SIMULATED clinic B | B-001 | revision 1')]])
    with patch('legacy.vht_lakehouse_browser.list_publications',return_value=rows):
        ui=LakehouseBrowser('.','.')
        try:
            assert ui.publication.value is None
            labels=dict((value,label) for label,value in ui.publication.options)
            assert labels['real']=='1 | real'
            assert 'SIMULATED clinic B | B-001 | revision 1' in labels['synthetic']
        finally:ui.close()
