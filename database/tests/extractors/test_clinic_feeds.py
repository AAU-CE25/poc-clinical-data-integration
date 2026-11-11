"""Hand-authored transport examples, independent of the clinic generator."""
import json

import pytest

from lakehouse_poc.extractors import clinic_feeds as c

JSON = b'{"record_type":"participant","local_patient_id":"A-001","local_record_id":"A-001","fields":{"gender":{"value":"FEMALE","missing_code":null}}}\n{"record_type":"diagnosis","local_patient_id":"A-001","local_record_id":"A-001-diagnosis","fields":{"clinical_stage":{"value":null,"missing_code":"Not Applicable"}}}\n'
CSV = b"record_type,local_patient_id,local_record_id,field,value,missing_code\nparticipant,B-001,B-001,sex,F,\ndiagnosis,B-001,B-001-diagnosis,c_stage,,NAPP\n"
XML = b'<c:clinical xmlns:c="urn:simulated-clinic:C:clinical-1"><c:record record_type="participant" local_patient_id="C-001" local_record_id="C-001"><c:field name="reported_gender">female</c:field></c:record><c:record record_type="diagnosis" local_patient_id="C-001" local_record_id="C-001-diagnosis"><c:field name="clinical" nil="true" missing_code="NOT_APPLICABLE"/></c:record></c:clinical>'


@pytest.mark.parametrize("payload,encoding,field,raw,missing", [
    (JSON, "ndjson", "gender", "FEMALE", "Not Applicable"),
    (CSV, "csv", "sex", "F", "NAPP"),
    (XML, "xml", "reported_gender", "female", "NOT_APPLICABLE"),
])
def test_independent_transport_examples_preserve_raw_values_and_missingness(payload, encoding, field, raw, missing):
    records = c.decode(payload, encoding)
    person = next(r for r in records if r["record_type"] == "participant")
    diagnosis = next(r for r in records if r["record_type"] == "diagnosis")
    assert person["fields"][field] == {"value": raw, "missing_code": None}
    assert list(diagnosis["fields"].values()) == [{"value": None, "missing_code": missing}]
    assert c.decode(c.encode(records, encoding), encoding) == records


@pytest.mark.parametrize("payload,encoding", [
    (JSON.replace(b'"gender":', b'"gender":{"value":"MALE","missing_code":null},"gender":'), "ndjson"),
    (CSV + b"participant,B-001,B-001,sex,M,\n", "csv"),
    (CSV.replace(b"field,value,missing_code", b"field,value,value"), "csv"),
    (XML.replace(b'NOT_APPLICABLE"/>', b'NOT_APPLICABLE">Stage IA</c:field>'), "xml"),
    (b"<!DOCTYPE clinical>" + XML, "xml"),
    (XML.replace(b"C-001-diagnosis", b"OTHER").replace(b'local_patient_id="C-001"', b'local_patient_id="OTHER"', 1), "xml"),
    (XML.replace(b"</c:clinical>", b"unexpected</c:clinical>"), "xml"),
])
def test_ambiguous_or_contradictory_transports_fail(payload, encoding):
    with pytest.raises(ValueError):
        c.decode(payload, encoding)


def test_encoding_plain_ndjson_does_not_invent_exchange_resources():
    records = [
        {"record_type": "participant", "local_patient_id": "A-001", "local_record_id": "A-001",
         "fields": {"gender": {"value": "FEMALE", "missing_code": None}}},
        {"record_type": "diagnosis", "local_patient_id": "A-001", "local_record_id": "A-001-diagnosis",
         "fields": {"stage": {"value": "Stage IB", "missing_code": None}}},
    ]
    rows = [json.loads(line) for line in c.encode(records, "ndjson").splitlines()]
    assert rows[0]["record_type"] == "diagnosis"
    assert rows[0]["fields"] == {"stage": {"value": "Stage IB", "missing_code": None}}
    assert all("resourceType" not in row for row in rows)
