from contextlib import ExitStack
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from workbench import db, notifications
from workbench.access import Actor
from test_comments import comment, endpoint, make_document
from test_workbench import acceptance, collaboration, invite, posted, project, run


def join(stack, application, admin, project_id, username, role='editor'):
    member = stack.enter_context(TestClient(application))
    identity = posted(member, '/api/auth/accept-invite', acceptance(invite(admin, project_id, role), username))
    return member, identity


def inbox(client, **params):
    response = client.get('/api/notifications', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_reply_mentions_dedupe_edits_and_self_exclusion(collaboration):
    admin, application = collaboration
    document = make_document(admin)
    with ExitStack() as stack:
        alice, _ = join(stack, application, admin, document['project_id'], 'alice')
        bob, _ = join(stack, application, admin, document['project_id'], 'bob')
        root = comment(alice, document, body='Question')
        reply = comment(admin, document, parent_id=root['id'], body='@alice @ALICE @bob @admin response')
        alice_items = inbox(alice)['items']
        assert len(alice_items) == 1 and alice_items[0]['kind'] == 'comment_mention'
        assert alice_items[0]['href'].endswith(f"?comment={reply['id']}")
        assert inbox(bob)['unread_count'] == 1
        assert inbox(admin)['unread_count'] == 0
        assert admin.patch(f"{endpoint(document)}/{reply['id']}", json={
            'version': 1, 'body': '@alice updated',
        }).status_code == 200
        assert len(inbox(alice)['items']) == 1
        second = comment(admin, document, parent_id=root['id'], body='Follow up')
        assert inbox(alice)['items'][0]['kind'] == 'comment_reply'
        assert inbox(alice)['items'][0]['target_id'] == second['id']
        fresh = comment(admin, document, body='A separate comment')
        assert admin.patch(f"{endpoint(document)}/{fresh['id']}", json={
            'version': 1, 'body': 'Added @bob',
        }).status_code == 200
        assert inbox(bob)['unread_count'] == 2
        assert admin.patch(f"{endpoint(document)}/{fresh['id']}", json={
            'version': 2, 'body': 'Repeat @bob',
        }).status_code == 200
        assert inbox(bob)['unread_count'] == 2


def test_inbox_pagination_read_isolation_and_token_denial(collaboration):
    admin, application = collaboration
    document = make_document(admin)
    with ExitStack() as stack:
        alice, _ = join(stack, application, admin, document['project_id'], 'alice')
        bob, _ = join(stack, application, admin, document['project_id'], 'bob')
        for number in range(5):
            comment(admin, document, body=f'@alice @bob Update {number}')
        first = inbox(alice, limit=2)
        second = inbox(alice, limit=2, offset=2)
        last = inbox(alice, limit=2, offset=4)
        ids = [item['id'] for page in [first, second, last] for item in page['items']]
        assert len(set(ids)) == 5 and first['has_more'] and second['has_more'] and not last['has_more']
        assert bob.post(f'/api/notifications/{ids[0]}/read').status_code == 404
        assert admin.post(f'/api/notifications/{ids[0]}/read').status_code == 404
        read = posted(alice, f'/api/notifications/{ids[0]}/read', {})
        assert posted(alice, f'/api/notifications/{ids[0]}/read', {})['read_at'] == read['read_at']
        assert inbox(alice, unread=True)['unread_count'] == 4
        assert inbox(bob)['unread_count'] == 5
        assert posted(alice, '/api/notifications/read-all', {})['updated'] == 4
        assert not inbox(alice, unread=True)['items']
        assert inbox(bob)['unread_count'] == 5
        token = posted(admin, f"/api/projects/{document['project_id']}/tokens", {
            'name': 'Read token', 'permissions': ['read'],
        })
        agent = stack.enter_context(TestClient(application, headers={'Authorization': f"Bearer {token['token']}"}))
        assert agent.get('/api/notifications').status_code == 403
        assert agent.post('/api/notifications/read-all').status_code == 403
        assert agent.post(f'/api/notifications/{ids[0]}/read').status_code == 403
        for params in [{'limit': 0}, {'limit': 101}, {'offset': -1}]:
            assert alice.get('/api/notifications', params=params).status_code == 422


def test_current_membership_and_deleted_targets_filter_all_operations(collaboration, tmp_path):
    admin, application = collaboration
    document = make_document(admin)
    with ExitStack() as stack:
        alice, identity = join(stack, application, admin, document['project_id'], 'alice')
        first = comment(admin, document, body='@alice first')
        second = comment(admin, document, body='@alice second')
        assert len(inbox(alice)['items']) == 2
        assert admin.delete(f"{endpoint(document)}/{first['id']}?version=1").status_code == 204
        assert inbox(alice)['unread_count'] == 1
        notice = inbox(alice)['items'][0]
        assert notice['target_id'] == second['id']
        assert admin.delete(f"/api/projects/{document['project_id']}/members/{identity['id']}").status_code == 204
        assert inbox(alice)['items'] == []
        assert alice.post(f"/api/notifications/{notice['id']}/read").status_code == 404
        assert posted(alice, '/api/notifications/read-all', {})['updated'] == 0
        comment(admin, document, body='@alice after removal')
        engine = db.open_database(tmp_path)
        with engine.connect() as conn:
            assert len(db.fetch(conn, select(db.notifications).where(db.notifications.c.user_id == identity['id']))) == 2
        engine.dispose()


def test_deleted_document_hides_comments_and_disabled_member_receives_nothing(collaboration, tmp_path):
    admin, application = collaboration
    document = make_document(admin)
    with ExitStack() as stack:
        alice, identity = join(stack, application, admin, document['project_id'], 'alice')
        comment(admin, document, body='@alice notice')
        engine = db.open_database(tmp_path)
        with db.write_transaction(engine) as conn:
            conn.execute(db.documents.update().where(db.documents.c.id == document['id']).values(deleted_at=db.now()))
        assert not inbox(alice)['items']
        with db.write_transaction(engine) as conn:
            conn.execute(db.documents.update().where(db.documents.c.id == document['id']).values(deleted_at=None))
            conn.execute(db.users.update().where(db.users.c.id == identity['id']).values(disabled_at=db.now()))
        comment(admin, document, body='@alice disabled')
        assert alice.get('/api/notifications').status_code == 401
        with engine.connect() as conn:
            assert len(db.fetch(conn, select(db.notifications).where(db.notifications.c.user_id == identity['id']))) == 1
        engine.dispose()


def test_stale_episodes_resolve_on_communication_and_failures_dedupe(collaboration, tmp_path):
    admin, application = collaboration
    item = project(admin)
    engine = db.open_database(tmp_path)
    try:
        with ExitStack() as stack:
            alice, identity = join(stack, application, admin, item['id'], 'alice')
            task = posted(admin, '/api/tasks', {'project_id': item['id'], 'title': 'Assigned task', 'assignee_user_id': identity['id']})
            experiment = run(admin, item['id'], task_id=task['id'])
            posted(alice, '/api/notifications/read-all', {})
            for episode in range(2):
                with db.write_transaction(engine) as conn:
                    old = (datetime.now(timezone.utc) - timedelta(seconds=130 + episode)).isoformat()
                    db.update(conn, db.runs, experiment['id'], {'heartbeat_at': old})
                notifications.sweep_stale_runs(engine)
                notifications.sweep_stale_runs(engine)
                notices = [row for row in inbox(alice)['items'] if row['kind'] == 'run_stale']
                assert len(notices) == episode + 1
                assert sum(row['resolved_at'] is None for row in notices) == 1
                assert len([row for row in inbox(admin)['items'] if row['kind'] == 'run_stale']) == episode + 1
                if episode == 0:
                    assert admin.post(f"/api/runs/{experiment['id']}/heartbeat", json={}).status_code == 200
                else:
                    assert admin.post(f"/api/runs/{experiment['id']}/metrics", json={'metrics': [
                        {'name': 'loss', 'step': 1, 'value': 0.2},
                    ]}).status_code == 200
                assert all(row['resolved_at'] for row in inbox(alice)['items'] if row['kind'] == 'run_stale')
                assert inbox(alice, unread=True)['unread_count'] == 0
            assert admin.patch(f"/api/runs/{experiment['id']}", json={'status': 'failed', 'error': 'Worker exited'}).status_code == 200
            with db.write_transaction(engine) as conn:
                notifications.run_changed(conn, db.get(conn, db.runs, experiment['id']))
            failures = [row for row in inbox(alice)['items'] if row['kind'] == 'run_failed']
            assert len(failures) == 1 and failures[0]['body'] == 'Worker exited'
            assert failures[0]['href'] == f"/projects/{item['id']}/runs/{experiment['id']}"
    finally:
        engine.dispose()


def test_assignment_helper_member_filter_self_exclusion_and_dedupe(collaboration, tmp_path):
    admin, application = collaboration
    item = project(admin)
    with ExitStack() as stack:
        alice, identity = join(stack, application, admin, item['id'], 'alice')
        task = posted(admin, '/api/tasks', {'project_id': item['id'], 'title': 'Assign later'})
        engine = db.open_database(tmp_path)
        with db.write_transaction(engine) as conn:
            owner = conn.execute(select(db.users).where(db.users.c.username == 'admin')).mappings().one()
            assigned = {**task, 'assignee_user_id': identity['id']}
            for _ in range(2):
                notifications.notify_assignment(conn, assigned, Actor(user=dict(owner)), 'same-assignment')
            notifications.notify_assignment(conn, assigned, Actor(user=identity), 'self-assignment')
        assert inbox(alice)['unread_count'] == 1
        assert inbox(alice)['items'][0]['kind'] == 'task_assigned'
        with db.write_transaction(engine) as conn:
            conn.execute(db.tasks.update().where(db.tasks.c.id == task['id']).values(deleted_at=db.now()))
        assert not inbox(alice)['items']
        engine.dispose()


def test_mentions_ignore_email_and_nonmembers_and_match_complete_username(collaboration):
    admin, application = collaboration
    document = make_document(admin)
    elsewhere = project(admin)
    with ExitStack() as stack:
        alice, _ = join(stack, application, admin, document['project_id'], 'alice')
        outsider, _ = join(stack, application, admin, elsewhere['id'], 'outsider')
        comment(admin, document, body='email@alice @alice.extra @outsider @missing')
        assert not inbox(alice)['items']
        assert not inbox(outsider)['items']
        comment(admin, document, body='请 @ALICE 检查')
        assert inbox(alice)['unread_count'] == 1


def test_member_token_run_notifies_owner_only(collaboration, tmp_path):
    admin, application = collaboration
    item = project(admin)
    with ExitStack() as stack:
        alice, _ = join(stack, application, admin, item['id'], 'alice')
        bob, _ = join(stack, application, admin, item['id'], 'bob')
        token = posted(alice, f"/api/projects/{item['id']}/tokens", {'name': 'Personal agent', 'permissions': ['read', 'runs:write']})
        agent = stack.enter_context(TestClient(application, headers={'Authorization': f"Bearer {token['token']}"}))
        experiment = run(agent, item['id'])
        assert agent.patch(f"/api/runs/{experiment['id']}", json={'status': 'failed'}).status_code == 200
        assert inbox(alice)['unread_count'] == 1
        assert inbox(alice)['items'][0]['kind'] == 'run_failed'
        assert inbox(admin)['unread_count'] == 0
        assert inbox(bob)['unread_count'] == 0
