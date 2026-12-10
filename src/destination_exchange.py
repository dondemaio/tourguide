from uuid import uuid4
from dataclasses import dataclass

import yaml

from destinations import duplicate_matches, validate_destination, validate_completeness


MAX_INPUT = 2_000_000


@dataclass
class ImportCandidate:
    index: int
    status: str
    record: dict | None
    message: str = ""


def _parse(text, format):
    if len(text.encode("utf-8")) > MAX_INPUT:
        raise ValueError("Import exceeds size limit")
    if format != "yaml":
        raise ValueError("Unsupported exchange format")
    try:
        records = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError("Invalid YAML import") from exc
    if not isinstance(records, list):
        raise ValueError("YAML import must contain a list")
    return records


def business_data(record):
    return {key: value for key, value in record.items() if key != "id"}


def review_import(text, format, repository):
    records = []
    for raw in _parse(text, format):
        if not isinstance(raw, dict) or "id" in raw:
            records.append(ValueError("Expected a destination mapping without an internal ID"))
        else:
            records.append({**raw, "id": str(uuid4())})
    return review_records(records, repository)


def review_records(records, repository):
    return _review_records(records, repository)


def _review_records(records, repository):
    existing = {record["id"]: record for record in repository.list()}
    seen = set()
    accepted = []
    candidates = []
    for index, raw in enumerate(records):
        try:
            if isinstance(raw, Exception):
                raise raw
            record = validate_destination(raw)
            validate_completeness(record)
            key = record["id"]
            matches = duplicate_matches(record, existing.values())
            if key in seen or duplicate_matches(record, accepted):
                status = "duplicate_in_import"
            elif key in existing:
                status = "identical" if record == existing[key] else "conflict"
            elif matches:
                status = "identical" if any(business_data(record) == business_data(existing[m["id"]]) for m in matches) else ("conflict" if any("provider ID" in m["reasons"] for m in matches) else "potential_duplicate")
            else:
                status = "new"
            seen.add(key)
            if status == "new":
                existing[key] = record
                accepted.append(record)
            candidates.append(ImportCandidate(index, status, record, "; ".join(m["name"] + " (" + ", ".join(m["reasons"]) + ")" for m in matches) if status in ("potential_duplicate", "conflict") else ""))
        except (ValueError, TypeError, RecursionError) as exc:
            candidates.append(ImportCandidate(index, "invalid", None, str(exc)))
    return candidates


def commit_import(candidates, selected_indices, repository):
    """Add selected new records only; never overwrite existing records."""
    selected = set(selected_indices)
    results = []
    for candidate in candidates:
        if candidate.index not in selected:
            continue
        if candidate.status != "new":
            results.append(ImportCandidate(candidate.index, "rejected", candidate.record, "Not a new record"))
            continue
        try:
            current = _review_records([candidate.record], repository)[0]
            if current.status != "new":
                raise ValueError(f"Import candidate is now {current.status}")
            repository.add(candidate.record)
            results.append(ImportCandidate(candidate.index, "added", candidate.record))
        except ValueError as exc:
            results.append(ImportCandidate(candidate.index, "rejected", candidate.record, str(exc)))
    return results


def export_destinations(repository, format, ids=None):
    records = repository.list()
    if ids is not None:
        by_id = {record["id"]: record for record in records}
        try:
            records = [by_id[key] for key in ids]
        except KeyError as exc:
            raise ValueError(f"Unknown destination: {exc.args[0]}") from exc
    if format != "yaml":
        raise ValueError("Unsupported exchange format")
    return yaml.safe_dump([business_data(record) for record in records], allow_unicode=True, sort_keys=False)
