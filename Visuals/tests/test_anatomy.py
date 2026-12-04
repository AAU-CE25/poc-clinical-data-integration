import contextlib
import io
from pathlib import Path
import unittest
import pandas as pd
import matplotlib.pyplot as plt
from legacy.prepare_anatomy import build_locations, classify_location
from legacy.vht_replay import load_cohorts, patient_snapshot
from legacy.vht_anatomy import load_anatomy, anatomy_figure
from legacy.vht_dashboard import PatientDashboard, disease_status_html

ROOT = Path(__file__).resolve().parent.parent

class AnatomyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohorts = load_cohorts(ROOT/'cohorts.json')
        cls.anatomy = load_anatomy(ROOT/'cohorts.json', cls.cohorts)

    def test_all_five_lobes_and_unresolved_inputs(self):
        expected = [('Right','Upper','right_upper'),('Right','Middle','right_middle'),
                    ('Right','Lower','right_lower'),('Left','Upper','left_upper'),
                    ('Left','Lower','left_lower')]
        for side,lobe,key in expected:
            self.assertEqual(classify_location(side, lobe+' lobe, lung'), ('mapped_lobe',key))
        self.assertEqual(classify_location('Left','Middle lobe, lung'),('inconsistent_location',''))
        for side,site in [('', 'Lower lobe, lung'),('Left','Lung, NOS'),
                          ('Right','Overlapping lesion of lung'),('Right','Main bronchus')]:
            self.assertEqual(classify_location(side,site)[1],'')

    def test_diagnosis_join_repeated_rows_and_conflicting_sources(self):
        b=pd.DataFrame([{'patient_id':'p','diagnosis_id':'chosen'}])
        columns=['project.project_id','cases.submitter_id','diagnoses.diagnosis_id',
                 'diagnoses.laterality','diagnoses.tissue_or_organ_of_origin']
        rows=[['TCGA-LUAD','p','chosen','Right','Upper lobe, lung'],
              ['TCGA-LUAD','p','chosen','Right','Upper lobe, lung'],
              ['TCGA-LUAD','p','other','Left','Lower lobe, lung'],
              ['TCGA-LUSC','p','chosen','Left','Lower lobe, lung']]
        source=pd.DataFrame(rows,columns=columns)
        r=build_locations(b,source,'TCGA-LUAD').iloc[0]
        self.assertEqual(r.lobe_key,'right_upper')
        self.assertEqual(r.source_row_count,2)
        rows.append(['TCGA-LUAD','p','chosen','Left','Lower lobe, lung'])
        r=build_locations(b,pd.DataFrame(rows,columns=columns),'TCGA-LUAD').iloc[0]
        self.assertEqual(r.location_status,'conflicting_source_values')
        self.assertEqual(r.lobe_key,'')
        b.loc[0,'diagnosis_id']='absent'
        self.assertEqual(build_locations(b,source,'TCGA-LUAD').iloc[0].location_status,'no_matching_diagnosis')

    def test_real_coverage_and_known_regions(self):
        records=list(self.anatomy.values())
        self.assertEqual(sum(r['location_status']=='mapped_lobe' for r in records),498)
        selected=self.cohorts['TCGA-LUAD'].selectable_patients
        self.assertEqual(sum(self.anatomy['TCGA-LUAD',p]['location_status']=='mapped_lobe' for p in selected),98)
        for pid,key in [('TCGA-44-7671','right_middle'),('TCGA-44-5645','left_upper'),
                        ('TCGA-05-5420',''),('TCGA-50-5930','')]:
            self.assertEqual(self.anatomy['TCGA-LUAD',pid]['lobe_key'],key)

    def test_diagram_highlight_orientation_and_unknown(self):
        for key in ['right_middle','left_upper','']:
            r=next(r for r in self.anatomy.values() if r['lobe_key']==key)
            fig=anatomy_figure(r)
            try:
                highlighted=[x for x in fig.axes[0].patches if x.get_linestyle() == '--']
                self.assertEqual(len({x.get_facecolor() for x in fig.axes[0].patches}),1)
                self.assertEqual(len(highlighted),int(bool(key)))
                if key:
                    self.assertEqual(highlighted[0].get_gid(),key)
                    centre=highlighted[0].get_xy()[:,0].mean()
                    self.assertTrue(centre<5.05 if key.startswith('right') else centre>5.05)
            finally: plt.close(fig)

    def test_patient_changes_update_location_but_day_changes_do_not(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ui=PatientDashboard(self.cohorts,self.anatomy)
            try:
                ui.patient_select.value='TCGA-05-4396'
                self.assertEqual(ui.last_anatomy_key,'right_lower')
                ui.day.value=303
                self.assertEqual(ui.last_anatomy_key,'right_lower')
                self.assertEqual(ui.last_snapshot['last_recorded_state'],'Unknown')
                ui.patient_select.value='TCGA-44-5645'
                self.assertEqual(ui.day.value,0)
                self.assertEqual(ui.last_anatomy_key,'left_upper')
                ui.patient_select.value='TCGA-05-5420'
                self.assertEqual(ui.last_anatomy_key,'')
                self.assertIn('cannot be assigned',ui.anatomy_note.value)
            finally: ui.close()

    def test_tumour_free_followups_are_not_shown_as_active_anatomy(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ui=PatientDashboard(self.cohorts,self.anatomy)
            try:
                ui.patient_select.value='TCGA-44-2655'
                self.assertIsNone(ui.anatomy_context.selected_index)
                self.assertIn('Latest recorded state: Unknown',ui.anatomy_state.value)
                self.assertNotIn('1324',ui.anatomy_state.value)
                for day in [575,667,1324]:
                    ui.day.value=day
                    self.assertIn('Latest recorded state: Tumour-free',ui.anatomy_state.value)
                    self.assertIn(f'Observation day {day}',ui.anatomy_state.value)
                    self.assertEqual(ui.last_anatomy_key,'right_upper')
                ui.day.value=600
                self.assertIn('25 days before',ui.anatomy_state.value)
                self.assertIn('actual disease state on the selected day is unknown',ui.anatomy_state.value)
                ui.anatomy_context.selected_index=0
                ui.patient_select.value='TCGA-05-5420'
                self.assertIsNone(ui.anatomy_context.selected_index)
                ui.day.value=457
                self.assertIn('Latest recorded state: With tumour',ui.anatomy_state.value)
                self.assertEqual(ui.last_anatomy_key,'')
            finally: ui.close()

    def test_dynamic_status_presence_unknown_conflict_and_observation_age(self):
        cohort=self.cohorts['TCGA-LUAD']
        def status(pid,day):
            return disease_status_html(patient_snapshot(cohort,pid,day),'')
        self.assertIn('No recorded disease state available',status('TCGA-86-8278',0))
        self.assertIn('Tumour-free at this observation',status('TCGA-86-8278',23))
        old=status('TCGA-86-8278',475)
        self.assertIn('Last recorded: tumour-free',old)
        self.assertIn('452 days before',old)
        self.assertIn('No observation confirms',old)
        self.assertNotIn('Tumour-free at this observation',old)
        present=status('TCGA-86-8278',476)
        self.assertIn('Tumour present at this observation',present)
        self.assertIn('Location not specified in this follow-up',present)
        conflicting=status('TCGA-50-5931',434)
        self.assertIn('Conflicting recorded states',conflicting)
        self.assertNotIn('Tumour present at this observation',conflicting)
        self.assertIn('No recorded disease state available',status('TCGA-05-4396',303))

if __name__=='__main__': unittest.main()
