"""Stateless HTTP access to the shared replay batch kernel. Standard library only."""

import argparse
from dataclasses import asdict, fields
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import platform
import re
from time import perf_counter

from .cohort import ReplaySpec, _ordered_histories, _patient_revisions, generation_identity, implementation_versions, replay_batch
from .execution import EvidencePolicy
from .identity import SCHEMA_VERSION, canonical_json, digest
from .observations import DayStatus, Delivery, Label, Observation, PatientHistory, PatientKey, SourceRef, ValueStatus

WIRE_VERSION = 1
MAX_PATIENTS = 64
MAX_SCOPES = 64
MAX_REQUEST_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
PRIVATE_NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


class InvalidBatch(ValueError):
    status = 400


class IncompatibleBatch(InvalidBatch):
    status = 409


def is_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def private_address(value):
    address = IPv4Address(value)
    if not address.is_loopback and not any(address in network for network in PRIVATE_NETWORKS):
        raise ValueError("Use a loopback or RFC 1918 IPv4 address.")
    return address


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InvalidBatch("Duplicate JSON field.")
    return result


def _invalid_constant(_):
    raise InvalidBatch("Non-finite JSON value.")


def decode_json(body):
    return json.loads(body.decode("utf-8"), object_pairs_hook=_object, parse_constant=_invalid_constant)


def encode_json(value):
    return canonical_json(value).encode("utf-8")


def require_fields(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise InvalidBatch("Unexpected or missing record fields.")
    return value


def _decode_fields(value, cls):
    return require_fields(value, (field.name for field in fields(cls)))


def _string(value, *, optional=False):
    if optional and value is None:
        return value
    if not isinstance(value, str):
        raise InvalidBatch("Expected a text field.")
    return value


def patient_key_from_payload(value):
    return PatientKey(**{key: _string(item) for key, item in _decode_fields(value, PatientKey).items()})


def _observation(value):
    observation = dict(_decode_fields(value, Observation))
    source = _decode_fields(observation["source_ref"], SourceRef)
    if ((source["archive_sha256"] is not None and not is_digest(source["archive_sha256"]))
            or type(source["row"]) is not int or source["row"] < 1
            or not is_digest(observation["observation_id"])
            or (observation["day"] is not None and type(observation["day"]) is not int)):
        raise InvalidBatch("Invalid observation identity, source or day.")
    _string(source["member"])
    _string(source["follow_up_id"], optional=True)
    for key in ("field", "raw_value", "raw_day", "time_origin"):
        _string(observation[key])
    observation.update(patient_key=patient_key_from_payload(observation["patient_key"]), source_ref=SourceRef(**source),
                       day_status=DayStatus(observation["day_status"]), value_status=ValueStatus(observation["value_status"]))
    if observation["normalized_value"] is not None:
        observation["normalized_value"] = Label(observation["normalized_value"])
    return Observation(**observation)


def history_from_payload(value):
    value = _decode_fields(value, PatientHistory)
    if not is_digest(value["source_digest"]) or any(not isinstance(value[k], list) for k in ("observations", "deliveries")):
        raise InvalidBatch("Invalid patient history source or evidence lists.")
    deliveries = []
    for entry in value["deliveries"]:
        entry = _decode_fields(entry, Delivery)
        _string(entry["delivery_id"])
        _string(entry["action"])
        _string(entry["supersedes_id"], optional=True)
        deliveries.append(Delivery(**{**entry, "observation": _observation(entry["observation"])}))
    history = PatientHistory(patient_key_from_payload(value["patient_key"]), value["source_digest"],
                             tuple(map(_observation, value["observations"])), tuple(deliveries))
    if digest(asdict(history)) != digest(value):
        raise InvalidBatch("Patient history is not canonical.")
    return history


def specification_from_payload(value):
    require_fields(value, ("schema_version", "cohort_filter", "cutoffs", "policies", "operation",
                           "cutoff_rule", "arrival_cutoff", "versions"))
    if type(value["schema_version"]) is not int or value["schema_version"] != SCHEMA_VERSION:
        raise IncompatibleBatch("Unsupported replay specification schema.")
    if digest(value["versions"]) != digest(dict(implementation_versions())):
        raise IncompatibleBatch("Incompatible replay implementation versions.")
    cutoffs, policies = value["cutoffs"], value["policies"]
    if (not isinstance(cutoffs, list) or not isinstance(policies, list)
            or max(1, len(cutoffs)) * len(policies) > MAX_SCOPES):
        raise InvalidBatch("Invalid or oversized cutoff and policy scope.")
    decoded_policies = []
    for entry in policies:
        require_fields(entry, ("policy_id", "policy_version", "max_age_days", "policy_key"))
        decoded_policies.append(EvidencePolicy(_string(entry["policy_id"]), entry["policy_version"], entry["max_age_days"]))
    spec = ReplaySpec(value["cohort_filter"], tuple(cutoffs), tuple(decoded_policies),
                      value["operation"], value["cutoff_rule"], value["arrival_cutoff"])
    if digest(spec.payload()) != digest(value):
        raise InvalidBatch("Replay specification is not canonical.")
    return spec


@lru_cache(maxsize=1)
def build_digest():
    files = ("__init__.py", "identity.py", "observations.py", "state.py", "execution.py", "records.py", "cohort.py", "worker.py")
    root = Path(__file__).parent
    return digest({name: (root / name).read_text(encoding="utf-8") for name in files})


def compatibility():
    return {"schema_version": SCHEMA_VERSION, "wire_version": WIRE_VERSION, "build_digest": build_digest(),
            "versions": dict(implementation_versions())}


def job_identity(generation_id, batch_input_digest):
    return digest({"wire_version": WIRE_VERSION, "generation_id": generation_id, "batch_input_digest": batch_input_digest})


def job_scope(spec, histories, manifest_digest):
    specification = spec.payload()
    generation_id = generation_identity(manifest_digest, specification)
    batch_input_digest = digest(_patient_revisions(histories))
    return {**compatibility(), "manifest_digest": manifest_digest, "generation_id": generation_id,
            "job_key": job_identity(generation_id, batch_input_digest), "specification": specification,
            "batch_input_digest": batch_input_digest}


def batch_request(scope, histories):
    inputs = [asdict(history) for history in histories]
    return {**scope, "patient_inputs": inputs, "patient_inputs_digest": digest(inputs)}


def timed_batch(spec, histories):
    started = perf_counter()
    result = replay_batch(spec, histories)
    return {**result, "patient_count": len(histories), "worker_seconds": perf_counter() - started}


def parse_batch_request(request):
    compatible = compatibility()
    require_fields(request, (*compatible, "manifest_digest", "generation_id", "job_key", "specification",
                             "batch_input_digest", "patient_inputs", "patient_inputs_digest"))
    if digest({key: request[key] for key in compatible}) != digest(compatible):
        raise IncompatibleBatch("Incompatible worker schema, build or implementation versions.")
    spec = specification_from_payload(request["specification"])
    inputs = request["patient_inputs"]
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= MAX_PATIENTS:
        raise InvalidBatch("Invalid patient batch size.")
    if not is_digest(request["manifest_digest"]) or digest(inputs) != request["patient_inputs_digest"]:
        raise InvalidBatch("Manifest identity or patient input digest mismatch.")
    histories = tuple(map(history_from_payload, inputs))
    if histories != _ordered_histories(histories, spec.cohort_filter):
        raise InvalidBatch("Patient inputs are out of canonical order.")
    scope = job_scope(spec, histories, request["manifest_digest"])
    if any(request[key] != value for key, value in scope.items()):
        raise InvalidBatch("Batch input digest, generation or job identity mismatch.")
    return spec, histories


def batch_response(scope, result):
    return {**compatibility(), **result, "generation_id": scope["generation_id"], "job_key": scope["job_key"]}


class ReplayServer(HTTPServer):
    def __init__(self, address, host_alias, alias, allowed, timeout):
        self.host_alias, self.worker_alias = host_alias, alias
        self.allowed, self.socket_timeout = allowed, timeout
        super().__init__(address, ReplayHandler)

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(self.socket_timeout)
        return connection, address

    def verify_request(self, request, address):
        return address[0] in self.allowed


class ReplayHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _send_json(self, status, value):
        body = encode_json(value)
        if len(body) > MAX_RESPONSE_BYTES:
            return self._error(413, "Batch result exceeds response limit.")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            # A client can lose its response after the kernel has finished.
            pass

    def _error(self, status, message):
        self._send_json(status, {"schema_version": SCHEMA_VERSION, "error": message, "retryable": status >= 500})

    def do_GET(self):
        if self.path != "/health":
            return self._error(404, "Unknown worker endpoint.")
        self._send_json(200, {**compatibility(), "ready": True, "python_version": platform.python_version(),
                              "host_alias": self.server.host_alias, "worker_alias": self.server.worker_alias})

    def do_POST(self):
        if self.path != "/v1/replay-batch":
            return self._error(404, "Unknown worker endpoint.")
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0])
                or self.headers.get("Transfer-Encoding") is not None
                or self.headers.get_content_type() != "application/json"):
            return self._error(400, "A length-delimited JSON request is required.")
        length = int(lengths[0])
        if not 0 < length <= MAX_REQUEST_BYTES:
            return self._error(413, "Batch request exceeds the body limit.")
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                raise InvalidBatch("Truncated request body.")
            request = decode_json(body)
            spec, histories = parse_batch_request(request)
        except InvalidBatch as exc:
            return self._error(exc.status, str(exc))
        except (ValueError, KeyError, TypeError, RecursionError):
            return self._error(400, "Malformed replay request.")
        except OSError:
            return self._error(503, "Request read failed. Retry the same job.")
        try:
            response = batch_response(request, timed_batch(spec, histories))
            self._send_json(200, {**response, "host_alias": self.server.host_alias, "worker_alias": self.server.worker_alias})
        except Exception:
            self._error(503, "Worker computation failed. Retry the same job.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host-alias", default="host-a")
    parser.add_argument("--worker-alias", default="worker-1")
    parser.add_argument("--allow-coordinator", action="append", default=[])
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args()
    try:
        address = private_address(args.bind)
        allowed = {str(private_address(value)) for value in args.allow_coordinator}
        if address.is_loopback:
            allowed.add(str(address))
        if not allowed or not 0 < args.timeout <= 60 or not 0 < args.port <= 65535:
            raise ValueError("Specify a valid port, timeout and explicit coordinator address for a private-network bind.")
        for alias in (args.host_alias, args.worker_alias):
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", alias):
                raise ValueError("Use short alphanumeric host and worker aliases.")
    except ValueError as exc:
        parser.error(str(exc))
    build_digest()
    with ReplayServer((str(address), args.port), args.host_alias, args.worker_alias, allowed, args.timeout) as server:
        print(f"Replay worker {args.worker_alias} is listening on {address}:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
