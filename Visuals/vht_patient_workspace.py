"""Route one patient representation and carry only validated source identities."""

from dataclasses import dataclass

import streamlit as st

PATIENT = "Patient workspace"
COHORT = "Cohort research"
REPLAY = "Patient replay"
PUBLICATIONS = "TCGA publications"
I3LUNG = "I3LUNG"
LUAD = "TCGA-LUAD"
RESTRICTED = "Cutoff-restricted replay"
RETROSPECTIVE = "Retrospective review"


@dataclass(frozen=True)
class ReplayCase:
    cohort: str
    patient: str
    source_digest: str
    revision: str

    @classmethod
    def from_history(cls, history):
        return cls(history.patient_key.cohort_id, history.patient_key.patient_id,
                   history.source_digest, history.revision)


@dataclass(frozen=True)
class ReplayEntry:
    case: ReplayCase
    day: int | None = None
    arrival: int | None = None
    policy_key: str | None = None
    generation_id: str | None = None
    run_id: str | None = None


@dataclass(frozen=True)
class PublicationCase:
    root: str
    cohort: str
    patient: str
    publication: str
    source_label: str

    @property
    def allows_replay(self):
        return self.cohort == LUAD and self.source_label == ""

    def matches(self, patient):
        return (self.cohort, self.patient, self.publication, bool(self.source_label)) == (
            patient.cohort_id, patient.patient_id, patient.publication_id, patient.simulated)


@dataclass(frozen=True)
class SourceTransition:
    origin: ReplayCase | PublicationCase | str
    target: ReplayEntry | PublicationCase
    page: str = "Overview"


def open_from_cohort(entry):
    # Streamlit callbacks run before the route and widgets for the next rerun.
    if entry is not None and st.session_state.get("vht-cohort-selection") == entry:
        st.session_state["vht-transition"] = SourceTransition(COHORT, entry)


def _request_source(origin, target, page="Overview"):
    st.session_state["vht-transition"] = SourceTransition(origin, target, page)
    st.rerun()


def _same_patient(publication, case):
    return publication.allows_replay and (publication.cohort, publication.patient) == (case.cohort, case.patient)


def _clear_review():
    ui = st.session_state
    ui.pop("replay-reviewed-publication", None)
    ui.pop("replay-review-widget-scope", None)
    if ui.pop("replay-review-case", None) is not None:
        ui["replay-restore-restricted"] = True
        ui.pop("replay-study-selection", None)
    ui["replay-visibility"] = RESTRICTED


def consume_transition(assets, root):
    """Consume once, before mounting navigation or any destination selector."""
    ui = st.session_state
    transition = ui.pop("vht-transition", None)
    if transition is None:
        return None
    if not isinstance(transition, SourceTransition):
        st.warning("The source transition is unavailable. Choose the destination again.")
        return None
    workspace = ui.get("vht-active-workspace")
    provider = ui.get("vht-active-provider")
    origin, target = transition.origin, transition.target
    if isinstance(target, PublicationCase):
        valid = (workspace == PATIENT and provider == REPLAY and target.root == str(root)
                 and isinstance(origin, ReplayCase) and _same_patient(target, origin)
                 and origin == ui.get("replay-case") == ui.get("replay-review-case")
                 and target == ui.get("replay-reviewed-publication")
                 and ui.get("replay-visibility") == RETROSPECTIVE)
        if valid:
            from vht_replay_view import real_replay_case

            valid = real_replay_case(assets, origin.patient) == origin
    elif not isinstance(target, ReplayEntry):
        valid = False
    elif origin == COHORT:
        valid = workspace == COHORT and target == ui.get("vht-cohort-selection") and bool(target.generation_id)
    else:
        valid = (workspace == PATIENT and provider == PUBLICATIONS and isinstance(origin, PublicationCase)
                 and origin.root == str(root) and _same_patient(origin, target.case)
                 and origin == ui.get("vht-publication-case", ui.get("vht-bound-publication")))
    if not valid:
        st.warning("This source transition no longer matches the active selection. Choose the destination again.")
        return None

    if isinstance(target, PublicationCase):
        saved = ui.get("replay-restricted-entry")
        ui["vht-publication-return"] = saved if saved and saved.case == origin else ReplayEntry(origin)
        ui["vht-bound-publication"] = target
    else:
        ui.pop("vht-publication-return", None)
        ui.pop("vht-bound-publication", None)
        if origin == COHORT:
            ui["replay-return-to-cohort"] = True
    _clear_review()
    ui["vht-workspace"] = PATIENT
    ui["vht-patient-source"] = PUBLICATIONS if isinstance(target, PublicationCase) else REPLAY
    return transition


def enter_workspace(workspace):
    ui = st.session_state
    if ui.get("vht-active-workspace") != workspace:
        ui["vht-active-workspace"] = workspace
        ui["cohort-visibility"] = RESTRICTED
        _clear_review()
    if workspace != PATIENT:
        ui.pop("vht-active-provider", None)
        ui.pop("vht-patient-source", None)
        ui.pop("replay-patient", None)
        ui.pop("vht-linked-position", None)
        ui.pop("vht-bound-publication", None)
        ui.pop("vht-publication-case", None)
        ui.pop("vht-publication-return", None)
        ui.pop("vht-publication-browse", None)
        ui.pop("replay-return-to-cohort", None)
    if workspace != COHORT:
        ui.pop("vht-cohort-selection", None)


def render_patient_header(patient, cohort, source, scope):
    context = (patient, cohort, source, scope)
    if st.session_state.get("vht-patient-header-context") != context:
        st.session_state.pop("vht-linked-position", None)
        st.session_state["vht-patient-header-context"] = context
    st.title(patient)
    st.caption(f"{cohort} · {source} · {scope}")


def render_patient_workspace(assets, root, *, has_replay, has_archive, has_publications, transition):
    ui = st.session_state
    sources = [REPLAY, PUBLICATIONS, I3LUNG]
    default = REPLAY if has_archive or (has_replay and not has_publications) else PUBLICATIONS
    provider = st.sidebar.radio("Representation source", sources, index=sources.index(default), key="vht-patient-source")
    previous = ui.get("vht-active-provider")
    ui["vht-active-provider"] = provider
    if previous != provider:
        _clear_review()
        if previous == REPLAY:
            ui.pop("replay-patient", None)
        ui.pop("vht-publication-case", None)
        if provider == PUBLICATIONS and previous == REPLAY and transition is None:
            ui["vht-publication-browse"] = False
        else:
            ui.pop("vht-publication-browse", None)
    if provider != PUBLICATIONS:
        ui.pop("vht-bound-publication", None)
        ui.pop("vht-publication-return", None)

    if provider == I3LUNG:
        from vht_i3lung_views import render_i3lung

        render_i3lung(assets / "data/i3lung")
        return

    if provider == REPLAY and not has_replay:
        st.info("Patient replay requires the replay package.")
        return

    if provider == PUBLICATIONS and ui.get("vht-publication-browse") is False:
        st.title("TCGA publications")
        st.info("Publication browsing opens full retrospective records from the selected source.")
        if st.button("Open retrospective TCGA publications"):
            ui["vht-publication-browse"] = True
            st.rerun()
        return

    if provider == REPLAY:
        from vht_replay_view import render_patient_evolution

        render_patient_evolution(assets, root, archive_available=has_archive,
                                 entry=transition.target if transition else None, open_publication=_request_source)
        return

    bound = ui.get("vht-bound-publication")
    back = ui.get("vht-publication-return")
    if bound and back and st.sidebar.button("Return to cutoff-restricted replay"):
        _request_source(bound, back)
    def open_replay(publication):
        from vht_replay_view import real_replay_case

        case = real_replay_case(assets, publication.patient)
        if case is None:
            st.info("This patient is unavailable in the frozen LUAD source.")
        else:
            _request_source(publication, ReplayEntry(case))

    ui.pop("vht-publication-case", None)
    from vht_publication_view import render_publication

    render_publication(assets, root, bound=bound, page=transition.page if transition else None,
                       open_replay=open_replay if has_replay and has_archive and not bound else None)
