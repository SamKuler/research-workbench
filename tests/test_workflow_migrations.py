import sqlite3

from sqlalchemy import select

from workbench import db


def test_existing_task_and_bibliography_rows_upgrade_once_without_data_loss(tmp_path):
    path = tmp_path / 'workbench.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.executescript('''
            CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                created_at TEXT NOT NULL, budget_usd FLOAT, external_links JSON NOT NULL DEFAULT '[]');
            CREATE TABLE tasks (id TEXT PRIMARY KEY, deleted_at TEXT, project_id TEXT NOT NULL REFERENCES projects(id),
                milestone_id TEXT, title TEXT NOT NULL, description TEXT NOT NULL, status TEXT NOT NULL,
                priority TEXT NOT NULL, due_at TEXT, budget_usd FLOAT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE "references" (id TEXT PRIMARY KEY, deleted_at TEXT, project_id TEXT NOT NULL REFERENCES projects(id),
                title TEXT NOT NULL, authors TEXT NOT NULL, year INTEGER, venue TEXT NOT NULL, url TEXT NOT NULL,
                doi TEXT NOT NULL, notes TEXT NOT NULL, reading_status TEXT NOT NULL,
                version INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            INSERT INTO projects VALUES ('project', 'Synthetic upgrade', '', '2026-01-01', 100, '[]');
            INSERT INTO tasks VALUES ('task', NULL, 'project', NULL, 'Existing task', 'Preserved', 'queued', 'p1',
                NULL, 20, '2026-01-01', '2026-01-02');
            INSERT INTO "references" VALUES ('reference', NULL, 'project', 'Existing reference', 'Author', 2026, '', '',
                'https://doi.org/10.1000%2FEXAMPLE', 'Retained notes', 'read', 4, '2026-01-01', '2026-01-02');
        ''')
    for _ in range(2):
        engine = db.open_database(tmp_path)
        with engine.connect() as connection:
            task = db.get(connection, db.tasks, 'task')
            assert task['title'] == 'Existing task' and task['description'] == 'Preserved'
            assert task['version'] == 1 and task['assignee_user_id'] is None and task['claimed_at'] is None
            reference = db.get(connection, db.references, 'reference')
            assert reference['version'] == 4 and reference['notes'] == 'Retained notes'
            assert reference['doi_normalized'] == '10.1000/example' and reference['bibliography'] == {}
            assert reference['updated_at'] == '2026-01-02'
            assert connection.execute(select(db.notifications)).all() == []
            assert connection.execute(select(db.metric_point_versions)).all() == []
        engine.dispose()
    engine = db.open_database(tmp_path)
    with db.write_transaction(engine) as connection:
        updated = db.update(connection, db.tasks, 'task', {'title': 'Updated'})
        assert updated['version'] == 2
        removed = db.update(connection, db.tasks, 'task', {'deleted_at': db.now()})
        assert removed['version'] == 3 and removed['deleted_at']
        restored = db.update(connection, db.tasks, 'task', {'deleted_at': None, 'version': 4})
        assert restored['version'] == 4 and restored['deleted_at'] is None
    engine.dispose()
