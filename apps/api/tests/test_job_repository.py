import pytest
from sqlcipher3 import dbapi2 as sqlcipher

from jobn_api.job_models import JobSourceCreate, JobSourceUpdate, NormalizedJob, SourceType
from jobn_api.job_repository import JobRepository
from jobn_api.repository import NotFoundError
from jobn_api.storage import EncryptedStorage


@pytest.fixture
def repository(tmp_path):
    storage = EncryptedStorage(tmp_path)
    connection = storage.unlock()
    assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005"
    yield JobRepository(storage)
    storage.lock()


def source(repository, source_type=SourceType.greenhouse, identifier="acme"):
    return repository.create_source(
        JobSourceCreate(
            source_type=source_type,
            label=f"{identifier} jobs",
            source_identifier=identifier,
        )
    )


def job(external_id="one", url="https://jobs.example/one", **changes):
    values = {
        "external_id": external_id,
        "title": "Python Engineer",
        "company": "Acme",
        "description": "Build encrypted local software",
        "location": "Paris",
        "country": "France",
        "workplace_type": "hybrid",
        "employment_type": "Full-time",
        "compensation_min": 70_000,
        "compensation_max": 90_000,
        "currency": "EUR",
        "public_job_url": url,
        "application_url": url,
        "provenance_state": "direct_ats_verified",
        "payload_hash": f"hash-{external_id}",
    }
    values.update(changes)
    return NormalizedJob(**values)


def test_source_crud_rejects_secrets_and_enforces_foreign_keys(repository):
    created = source(repository)
    assert repository.get_source(created.id).source_identifier == "acme"
    assert len(repository.list_sources()) == 1
    updated = repository.update_source(
        created.id, JobSourceUpdate(label="Acme careers", configuration={"region": "eu"})
    )
    assert updated.label == "Acme careers"
    with pytest.raises(ValueError, match="Secrets"):
        repository.update_source(created.id, JobSourceUpdate(configuration={"api_token": "x"}))
    repository.delete_source(created.id)
    with pytest.raises(NotFoundError):
        repository.get_source(created.id)


def test_delete_single_source_removes_job_and_cascaded_reference(repository):
    created = source(repository)
    repository.ingest(created.id, [job()])

    repository.delete_source(created.id)

    assert repository.list_jobs() == []
    with repository.storage.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM job_source_refs").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_delete_source_preserves_shared_job_until_last_reference(repository):
    first = source(repository)
    second = source(repository, SourceType.lever, "lever")
    repository.ingest(first.id, [job("first")])
    repository.ingest(second.id, [job("second")])

    repository.delete_source(first.id)

    jobs = repository.list_jobs()
    assert len(jobs) == 1
    with repository.storage.transaction() as connection:
        refs = connection.execute(
            "SELECT source_id,is_active FROM job_source_refs"
        ).fetchall()
    assert [(row["source_id"], row["is_active"]) for row in refs] == [(second.id, 1)]

    repository.delete_source(second.id)

    assert repository.list_jobs() == []
    with repository.storage.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM job_source_refs").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_delete_source_rolls_back_source_and_refs_if_orphan_cleanup_fails(repository):
    created = source(repository)
    repository.ingest(created.id, [job()])
    with repository.storage.transaction() as connection:
        connection.execute(
            "CREATE TRIGGER reject_job_delete BEFORE DELETE ON jobs "
            "BEGIN SELECT RAISE(ABORT, 'forced cleanup failure'); END"
        )

    with pytest.raises(sqlcipher.IntegrityError, match="forced cleanup failure"):
        repository.delete_source(created.id)

    assert repository.get_source(created.id).id == created.id
    assert len(repository.list_jobs()) == 1
    with repository.storage.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM job_source_refs").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_sync_run_lifecycle(repository):
    created = source(repository)
    run_id = repository.start_run(created.id)
    assert repository.list_runs()[0].status == "running"
    repository.finish_run(run_id, fetched=3, inserted=2, deduplicated=1)
    run = repository.list_runs()[0]
    assert (run.status, run.fetched, run.inserted, run.deduplicated) == ("success", 3, 2, 1)
    with pytest.raises(NotFoundError):
        repository.finish_run("missing")


def test_ingestion_sql_updates_deterministically(repository):
    created = source(repository)
    assert repository.ingest(created.id, [job()]) == {
        "inserted": 1,
        "updated": 0,
        "deduplicated": 0,
    }
    assert repository.ingest(created.id, [job(title="Senior Python Engineer")]) == {
        "inserted": 0,
        "updated": 1,
        "deduplicated": 0,
    }
    jobs = repository.list_jobs()
    assert len(jobs) == 1
    assert jobs[0].title == "Senior Python Engineer"


def test_exact_url_deduplication_keeps_multi_source_references(repository):
    greenhouse = source(repository)
    lever = source(repository, SourceType.lever, "acme-lever")
    repository.ingest(greenhouse.id, [job("greenhouse-1")])
    result = repository.ingest(lever.id, [job("lever-9")])
    assert result == {"inserted": 0, "updated": 0, "deduplicated": 1}
    assert len(repository.list_jobs()) == 1
    with repository.storage.transaction() as connection:
        refs = connection.execute("SELECT source_id,is_active FROM job_source_refs").fetchall()
    assert {(row["source_id"], row["is_active"]) for row in refs} == {
        (greenhouse.id, 1),
        (lever.id, 1),
    }


def test_filters_use_normalized_encrypted_records(repository):
    created = source(repository)
    repository.ingest(
        created.id,
        [job(), job("two", "https://jobs.example/two", title="Designer", country="Spain")],
    )
    assert len(repository.list_jobs(text="encrypted")) == 2
    assert [item.title for item in repository.list_jobs(country="France")] == ["Python Engineer"]
    assert len(repository.list_jobs(employment_type="full")) == 2
    assert len(repository.list_jobs(min_compensation=85_000)) == 2
    assert len(repository.list_jobs(source="greenhouse", workplace_type="hybrid")) == 2
    assert repository.list_jobs(status="closed") == []


def test_empty_sync_closes_and_reappearance_reopens(repository):
    created = source(repository)
    repository.ingest(created.id, [job()])
    repository.ingest(created.id, [])
    assert repository.list_jobs()[0].status == "closed"
    repository.ingest(created.id, [job()])
    assert repository.list_jobs()[0].status == "open"


def test_disappearance_from_one_source_preserves_shared_open_job(repository):
    first = source(repository)
    second = source(repository, SourceType.lever, "lever")
    repository.ingest(first.id, [job("first")])
    repository.ingest(second.id, [job("second")])
    repository.ingest(first.id, [])
    assert repository.list_jobs()[0].status == "open"
    repository.ingest(second.id, [])
    assert repository.list_jobs()[0].status == "closed"


def test_ingestion_failure_rolls_back_all_rows(repository, monkeypatch):
    created = source(repository)
    original = repository._insert_job_values
    calls = 0

    def fail_second(item, timestamp):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("forced transaction failure")
        return original(item, timestamp)

    monkeypatch.setattr(repository, "_insert_job_values", fail_second)
    with pytest.raises(RuntimeError, match="forced"):
        repository.ingest(
            created.id,
            [job("one"), job("two", "https://jobs.example/two")],
        )
    assert repository.list_jobs() == []
    with repository.storage.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM job_source_refs").fetchone()[0] == 0
