from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from destinations import YamlDestinationRepository


@pytest.mark.parametrize("operation", ["replace", "delete", "add"])
def test_coordinate_write_serializes_catalog_mutations(tmp_path, monkeypatch, operation):
    repo = YamlDestinationRepository(tmp_path / "catalog.yaml")
    record = {"id": "a", "name": "Original", "location": "Address", "draft": True}
    repo.add(record)
    entered, release, editing = Event(), Event(), Event()
    original_write = repo._write

    def delayed_write(records):
        if any(r.get("coordinates") for r in records) and not entered.is_set():
            entered.set()
            assert release.wait(5)
        original_write(records)

    monkeypatch.setattr(repo, "_write", delayed_write)

    def mutate():
        editing.set()
        if operation == "replace":
            repo.replace("a", {**record, "name": "Edited"})
        elif operation == "delete":
            repo.delete("a")
        else:
            repo.add({"id": "b", "name": "Added", "draft": True})

    with ThreadPoolExecutor(max_workers=2) as executor:
        write = executor.submit(repo.store_coordinates, "a", {
            "latitude": 47, "longitude": 8, "location": "Address", "source": "manual"
        })
        try:
            assert entered.wait(5)
            edit = executor.submit(mutate)
            assert editing.wait(5)
            # The edit must not finish while the coordinate write owns the lock.
            from concurrent.futures import TimeoutError
            with pytest.raises(TimeoutError):
                edit.result(timeout=0.2)
        finally:
            release.set()
        assert write.result(timeout=5)
        edit.result(timeout=5)

    if operation == "delete":
        assert repo.list() == []
    else:
        assert repo.get("a")["coordinates"]["latitude"] == 47
        if operation == "replace":
            assert repo.get("a")["name"] == "Edited"
        else:
            assert repo.get("b")["name"] == "Added"
