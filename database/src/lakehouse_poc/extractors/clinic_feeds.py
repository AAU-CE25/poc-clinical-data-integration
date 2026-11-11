"""Bounded custom clinic transports. No network, Delta or clinical inference."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import xml.etree.ElementTree as ET

MAX_BYTES = 1_000_000
XML_NAMESPACE = "urn:simulated-clinic:C:clinical-1"
HEADERS = ("record_type", "local_patient_id", "local_record_id", "field", "value", "missing_code")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read_bytes(path: Path) -> bytes:
    require(path.stat().st_size <= MAX_BYTES, f"Clinic input exceeds {MAX_BYTES} bytes: {path.name}")
    payload = path.read_bytes()
    require(len(payload) <= MAX_BYTES, f"Clinic input changed/exceeds limit: {path.name}")
    return payload


def loads(payload: bytes) -> dict | list:
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, f"Duplicate JSON property: {key}")
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError(f"Non-finite JSON value: {value}")

    return json.loads(payload.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid_constant)


def validate_records(records: list[dict]) -> list[dict]:
    require(isinstance(records, list) and len(records) == 2,
            "Exactly one demographics and one diagnosis record are required")
    require(all(isinstance(r, dict) and set(r) ==
                {"record_type", "local_patient_id", "local_record_id", "fields"} for r in records),
            "Malformed/unmapped clinic record")
    require({r["record_type"] for r in records} == {"participant", "diagnosis"},
            "Duplicate/unsupported clinical record types")
    require(len({r["local_patient_id"] for r in records}) == 1, "Mixed local patient identities")
    for record in records:
        require(set(record) == {"record_type", "local_patient_id", "local_record_id", "fields"},
                "Unmapped record properties")
        require(all(isinstance(record[key], str) and record[key] for key in
                    ("local_patient_id", "local_record_id")), "Missing local source identity")
        require(isinstance(record["fields"], dict) and bool(record["fields"]), "Missing clinical fields")
        for field, cell in record["fields"].items():
            require(isinstance(field, str) and bool(field) and isinstance(cell, dict)
                    and set(cell) == {"value", "missing_code"}, f"Malformed clinic cell: {field}")
            value, missing = cell["value"], cell["missing_code"]
            require(value is None or isinstance(value, str), f"Invalid raw value type: {field}")
            require(missing is None or isinstance(missing, str) and bool(missing),
                    f"Invalid missing code: {field}")
            require((value is None) == (missing is not None), f"Contradictory value/missing code: {field}")
    return sorted(records, key=lambda r: r["record_type"])


def encode(records: list[dict], encoding: str) -> bytes:
    records = validate_records(records)
    if encoding == "ndjson":
        payload = "".join(json.dumps(r, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
                          for r in records).encode("utf-8")
    elif encoding == "csv":
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=HEADERS, lineterminator="\n")
        writer.writeheader()
        for record in records:
            for field, cell in sorted(record["fields"].items()):
                writer.writerow({k: record[k] for k in HEADERS[:3]} | {"field": field, **cell})
        payload = stream.getvalue().encode("utf-8")
    elif encoding == "xml":
        root = ET.Element(f"{{{XML_NAMESPACE}}}clinical")
        for record in records:
            element = ET.SubElement(root, f"{{{XML_NAMESPACE}}}record",
                                    {k: record[k] for k in HEADERS[:3]})
            for field, cell in sorted(record["fields"].items()):
                attrs = {"name": field}
                if cell["value"] is None:
                    attrs.update(nil="true", missing_code=cell["missing_code"])
                element_cell = ET.SubElement(element, f"{{{XML_NAMESPACE}}}field", attrs)
                element_cell.text = cell["value"]
        payload = ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"
    else:
        raise ValueError(f"Unsupported clinic encoding: {encoding}")
    require(len(payload) <= MAX_BYTES, "Encoded clinic feed exceeds size limit")
    return payload


def decode(payload: bytes, encoding: str) -> list[dict]:
    require(len(payload) <= MAX_BYTES, "Clinic feed exceeds size limit")
    if encoding == "ndjson":
        records = [loads(line) for line in payload.splitlines() if line.strip()]
    elif encoding == "csv":
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8"), newline=""))
        require(reader.fieldnames == list(HEADERS), "Invalid/duplicate CSV headers")
        grouped = {}
        for row in reader:
            require(None not in row and None not in row.values(), "Malformed CSV row")
            key = tuple(row[k] for k in HEADERS[:3])
            record = grouped.setdefault(key, {k: row[k] for k in HEADERS[:3]} | {"fields": {}})
            require(row["field"] not in record["fields"], f"Duplicate CSV field: {row['field']}")
            require(not row["missing_code"] or not row["value"], "Contradictory CSV value/missing code")
            record["fields"][row["field"]] = {
                "value": None if row["missing_code"] else row["value"],
                "missing_code": row["missing_code"] or None,
            }
        records = list(grouped.values())
    elif encoding == "xml":
        require(b"<!DOCTYPE" not in payload.upper() and b"<!ENTITY" not in payload.upper(),
                "DTD/entity declarations are not supported in clinic XML")
        root = ET.fromstring(payload)
        require(root.tag == f"{{{XML_NAMESPACE}}}clinical" and not root.attrib, "Unsupported clinic XML root")
        require(not (root.text or "").strip(), "Unmapped clinic XML text")
        records = []
        for element in root:
            require(element.tag == f"{{{XML_NAMESPACE}}}record" and set(element.attrib) == set(HEADERS[:3]),
                    "Malformed clinic XML record")
            require(not (element.text or "").strip() and not (element.tail or "").strip(), "Unmapped XML record text")
            record = dict(element.attrib, fields={})
            for field in element:
                require(field.tag == f"{{{XML_NAMESPACE}}}field" and not len(field),
                        "Unmapped/nested clinic XML field")
                require(not (field.tail or "").strip(), "Unmapped XML field text")
                nil = field.attrib.get("nil")
                expected = {"name", "nil", "missing_code"} if nil is not None else {"name"}
                require(set(field.attrib) == expected and (nil is None or nil == "true"),
                        "Malformed clinic XML missingness")
                name = field.attrib["name"]
                require(name not in record["fields"], f"Duplicate XML field: {name}")
                require(nil is None or not (field.text or "").strip(), "Contradictory XML nil/value")
                record["fields"][name] = {"value": None if nil else field.text or "",
                                          "missing_code": field.attrib.get("missing_code")}
            records.append(record)
    else:
        raise ValueError(f"Unsupported clinic encoding: {encoding}")
    return validate_records(records)
