"""Isolated synthetic Delta publications; no network or real clinical data needed.

Run beside the handoff modules, with the coworker's package installed.
"""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from lakehouse_poc.lakehouse import prototype as producer
from lakehouse_poc.lakehouse.pilot_inputs import PARTICIPANT, PROJECT, identity

from prepare_imaging import run
from tests.test_prepare_imaging import dataset
from vht_lakehouse import (load_lakehouse_snapshot, list_publications,
                          clinical_facts_html, _safe_path)
from legacy.vht_lakehouse_dashboard import LakehouseDashboard


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.assets = self.root/'assets'; self.assets.mkdir()
        incoming = self.assets/'incoming'; incoming.mkdir()
        ds = dataset(patient=PARTICIPANT)
        ds.save_as(incoming/'fixture.dcm', enforce_file_format=True)
        (self.assets/'patients.csv').write_text('patient_id\n'+PARTICIPANT+'\n')
        (self.assets/'cohorts.json').write_text(json.dumps({'cohorts':[
            {'cohort_id':PROJECT,'patients':'patients.csv'}]}))
        run(incoming,self.assets/'cohorts.json',self.assets/'imaging_manifest.json')
        a = json.loads((self.assets/'imaging_manifest.json').read_text())['studies'][0]
        a['series_description'] = 'Synthetic fixture lung/tumour annotation'
        self.annotation = a
        self.inputs = {
            'sources':{'metadata.zip':b'synthetic metadata','clinical.xml':b'synthetic clinical',
                       'ct_references.tsv':b'synthetic references'},
            'clinical_manifest':{},
            'participant':{'project_id':PROJECT,'case_id':'synthetic-case','gender':'FEMALE',
                           'age_at_initial_pathologic_diagnosis':57,'source_values_json':'{}'},
            'clinical':[{'kind':'diagnosis','record_context':'patient','source_record_id':'synthetic-diagnosis',
                'source_values_json':json.dumps({'stage_event/pathologic_stage':{
                    'value':None,'missing_reason':'Discrepancy','attributes':{}}}),
                'pathologic_stage':None,'time_origin':'Synthetic source reference','adjudication_status':'unreconciled'},
                {'kind':'outcome','record_context':'follow_ups/follow_up','source_record_id':'synthetic-followup',
                 'source_values_json':json.dumps({'followup_treatment_success':{
                    'value':'Progressive Disease','missing_reason':None,'attributes':{}}}),
                 'followup_treatment_success':'Progressive Disease','vital_status':'Dead',
                 'days_to_death':2174,'time_origin':'Synthetic source reference','adjudication_status':'unreconciled'}],
            'ct_references':[], 'annotations':[a],
            'export':{'SOURCE_INVENTORY.json':[{'collection_id':'tcga_luad','sop_uid':a['seg_sop_uid']}],
                      'imaging_metadata.csv':[{'collection_id':'tcga_luad','cohort_id':PROJECT,'seg_sop_uid':a['seg_sop_uid']}]},
        }
        self.db = self.root/'delta'
        self.first = self.publish(self.inputs,1)

    def publish(self, inputs, revision):
        execution = {'mapping_version':'synthetic-test','revision':revision}
        tables = producer.project(inputs,execution,'synthetic-batch','2026-01-01T00:00:00Z')
        schemas = producer.schemas()
        tables = {name:pa.Table.from_pylist(rows,schema=schemas[name]).to_pylist()
                  for name,rows in tables.items()}
        return producer.publish(self.db,tables,schemas,{},execution,'2026-01-01T00:00:00Z',lambda *a,**k:None)

    def tearDown(self):
        self.temp.cleanup()

    def load(self, bundle=None, assets=None):
        return load_lakehouse_snapshot(self.db,bundle or self.first['bundle_id'],assets or self.assets)

    def test_published_records_and_verified_meshes_render(self):
        s = self.load()
        self.assertEqual(s.participant['age_at_initial_pathologic_diagnosis'],57)
        self.assertEqual(len(s.records['clinical_facts']),2)
        self.assertEqual(s.asset_checks.local_check.tolist(),['verified_local']*3)
        self.assertEqual(len(s.imaging[PROJECT,PARTICIPANT]),1)
        text = clinical_facts_html(s)
        self.assertIn('Discrepancy',text)
        self.assertIn('Progressive Disease',text)
        self.assertNotIn('WT-With Tumor',text)
        ui = LakehouseDashboard(s)
        try:
            self.assertEqual(ui.imaging_panel.active_study['patient_id'],PARTICIPANT)
            self.assertEqual(len(ui.imaging_panel.figure_widget.data),2)
        finally:ui.close()

    def test_missing_local_assets_keep_database_clinical_records(self):
        s = self.load(assets=self.root/'empty-assets')
        self.assertEqual(s.imaging,{})
        self.assertTrue(s.asset_checks.local_check.eq('missing_local_file').all())
        self.assertEqual(len(s.records['clinical_facts']),2)

    def test_corrupted_mesh_does_not_render_or_modify_database(self):
        (self.assets/self.annotation['lung_mesh']).write_bytes(b'corrupt')
        s = self.load()
        self.assertEqual(s.imaging,{})
        self.assertIn('checksum_mismatch',s.asset_checks.local_check.tolist())
        self.assertTrue(all(a['integrity_status']=='not_checked' for a in s.records['model_assets']))

    def test_explicit_old_publication_stays_pinned(self):
        updated = copy.deepcopy(self.inputs)
        updated['participant']['age_at_initial_pathologic_diagnosis'] = 58
        second = self.publish(updated,2)
        self.assertEqual(len(list_publications(self.db)),2)
        self.assertEqual(self.load().participant['age_at_initial_pathologic_diagnosis'],57)
        self.assertEqual(self.load(second['bundle_id']).participant['age_at_initial_pathologic_diagnosis'],58)

    def test_unknown_or_empty_publication_rejected(self):
        with self.assertRaises(ValueError):self.load('unknown-publication')
        with self.assertRaises(ValueError):load_lakehouse_snapshot(self.db,'',self.assets)

    def test_modified_gold_payload_fails_identity_check(self):
        path = self.db/'gold/patient_bundles'
        row = DeltaTable(str(path)).to_pyarrow_table().to_pylist()[0]
        bundle = json.loads(row['bundle_json']);bundle['participant_id']='WRONG-PATIENT'
        row['bundle_json']=json.dumps(bundle)
        write_deltalake(str(path),pa.Table.from_pylist([row],schema=producer.schemas()['bundles']),mode='overwrite')
        with self.assertRaisesRegex(ValueError,'checksum/identity'):self.load()

    def test_missing_pinned_revision_is_rejected(self):
        path = self.db/'gold/patient_bundles'
        row = DeltaTable(str(path)).to_pyarrow_table().to_pylist()[0]
        bundle=json.loads(row['bundle_json']);bundle['silver']['participants']['row_ids']=['absent-revision']
        row['bundle_id']=identity(bundle);row['bundle_json']=json.dumps(bundle)
        write_deltalake(str(path),pa.Table.from_pylist([row],schema=producer.schemas()['bundles']),mode='overwrite')
        with self.assertRaisesRegex(ValueError,'missing participants'):self.load(row['bundle_id'])

    def test_unsafe_asset_paths_rejected(self):
        for value in ['../outside.stl','/outside.stl','C:\\outside.stl']:
            with self.assertRaises(ValueError):_safe_path(self.assets,value)

    def test_synthetic_demographic_display_distinguishes_omission_and_upstream_value(self):
        s=self.load()
        s.bundle=copy.deepcopy(s.bundle)
        s.bundle['execution']['clinic_profile']={'format':'render-only fixture'}
        s.participant=dict(s.participant,age_at_initial_pathologic_diagnosis=None,
            source_values_json=json.dumps({'age_at_initial_pathologic_diagnosis':{
                'value':None,'missing_reason':'synthetic_export_omission','attributes':{},
                'clinic_raw':{'omitted':True},
                'upstream_gdc':{'value':'57','missing_reason':None,'attributes':{'precision':'year'}}}}))
        for fact in s.records['clinical_facts']:
            cells=json.loads(fact['source_values_json'])
            for cell in cells.values():
                cell['upstream_gdc']=copy.deepcopy(cell)
                cell['clinic_raw']={'value':cell['value']}
            fact['source_values_json']=json.dumps(cells)
        text=clinical_facts_html(s)
        self.assertIn('synthetic_export_omission',text)
        self.assertIn('Original GDC value',text)
        self.assertIn('57',text)
        self.assertIn('precision',text)


if __name__ == '__main__':
    unittest.main()
