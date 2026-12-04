from unittest import TestCase
from unittest.mock import patch
import pandas as pd
import ipywidgets as widgets
from tests.test_lakehouse_browser import snapshot
from legacy.vht_lakehouse_browser import LakehouseBrowser


class FakeDashboard:
    def __init__(self,snap): self.snapshot=snap;self.widget=widgets.HTML('patient')
    def close(self):self.widget.close()


class FullFilterTests(TestCase):
    def setUp(self):
        self.rows=pd.DataFrame([
            dict(participant_id='A',bundle_id='a',published_at='1',project_id='TCGA-LUAD',has_declared_model=True),
            dict(participant_id='B',bundle_id='b',published_at='1',project_id='TCGA-LUSC',has_declared_model=False),
            dict(participant_id='C',bundle_id='c',published_at='1',project_id='TCGA-LUAD',has_declared_model=True)])
        self.snaps={bid:snapshot(pid,bid) for pid,bid in [('A','a'),('B','b'),('C','c')]}
        self.snaps['b'].participant['project_id']='TCGA-LUSC'
        self.snaps['a'].imaging={('TCGA-LUAD','A'):[{'synthetic':True}]}
        # C declares assets, but none are verified locally.
        for target,kw in [
            ('list_publications',dict(side_effect=lambda root:self.rows.copy())),
            ('load_lakehouse_snapshot',dict(side_effect=lambda root,bid,assets:self.snaps[bid])),
            ('LakehouseDashboard',dict(side_effect=FakeDashboard))]:
            p=patch('legacy.vht_lakehouse_browser.'+target,**kw);p.start();self.addCleanup(p.stop)
        self.ui=LakehouseBrowser('.','.')
        self.addCleanup(self.ui.close)

    def patients(self):return {value for label,value in self.ui.patient.options if value}

    def test_all_patients_include_no_model_and_missing_files(self):
        self.assertEqual(self.patients(),{'A','B','C'})

    def test_cohort_filters(self):
        self.ui.cohort.value='TCGA-LUSC';self.assertEqual(self.patients(),{'B'})
        self.ui.cohort.value='TCGA-LUAD';self.assertEqual(self.patients(),{'A','C'})

    def test_only_verified_models_and_empty_combined_filter(self):
        self.ui.only_models.value=True;self.assertEqual(self.patients(),{'A'})
        self.assertEqual(self.ui.dashboard.snapshot.bundle_id,'a')
        self.ui.cohort.value='TCGA-LUSC'
        self.assertFalse(self.patients());self.assertIsNone(self.ui.dashboard)
        self.assertIn('No patients match',self.ui.status.value)

    def test_filter_off_restores_clinical_only_patients_and_clears_view(self):
        self.ui.only_models.value=True
        old=self.ui.dashboard.widget
        self.ui.only_models.value=False;self.ui.patient.value='B'
        self.assertEqual(self.ui.dashboard.snapshot.bundle_id,'b')
        self.assertNotIn(old,self.ui.body.children)

    def test_refresh_rechecks_removed_files(self):
        self.ui.only_models.value=True
        self.snaps['a'].imaging={};self.ui.refresh()
        self.assertFalse(self.patients());self.assertIsNone(self.ui.dashboard)

    def test_filter_selects_only_matching_snapshot(self):
        self.rows.loc[len(self.rows)]={'participant_id':'A','bundle_id':'a2','published_at':'2',
                                      'project_id':'TCGA-LUAD','has_declared_model':False}
        self.snaps['a2']=snapshot('A','a2')
        self.ui.only_models.value=True
        self.assertEqual(self.ui.publication.value,'a')
