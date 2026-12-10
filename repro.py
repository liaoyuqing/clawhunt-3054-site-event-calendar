import os, sys, uuid, tempfile, shutil
sys.path.insert(0, os.getcwd())  # run from the repository root
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base
from app.models import EventType, SiteEventView
from app.main import create_app  # create_app(engine=..., session_factory=...)
work = tempfile.mkdtemp(prefix='repro-')  # throw-away dir, the work tree stays untouched
org, site, now = uuid.uuid4(), uuid.uuid4(), datetime.now(timezone.utc)
start = now + timedelta(days=1)
eng = create_engine('sqlite+pysqlite:///' + os.path.join(work, 'repro.db'), connect_args={'check_same_thread': False})
Base.metadata.create_all(eng)
add = sessionmaker(bind=eng, expire_on_commit=False)
ids = {}
rows = [dict(event_id='e-public', event_type='public', industry_tags=['ai']),  # tag first
        dict(event_id='e-last', event_type='public', industry_tags=['biotech', 'ai']),  # tag last
        dict(event_id='e-mid', event_type='public', industry_tags=['biotech', 'ai', 'iot']),  # tag middle
        dict(event_id='e-closed', event_type='closed_door', industry_tags=['ai'])]
for spec in rows:
    row = SiteEventView(id=uuid.uuid4(), org_id=org, site_id=site, event_id=spec['event_id'], title=spec['event_id'],
        start_at=start, end_at=start + timedelta(hours=1), venue_label='hall',
        event_type=EventType(spec['event_type']),  # enum member, not a bare string
        industry_tags=spec['industry_tags'], capacity_status='open',
        created_at=now, updated_at=now, synced_at=now)
    ids[spec['event_id']] = str(row.id)
    with add() as s:
        s.add(row); s.commit()
month = start.astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m')
try:
    c = TestClient(create_app(engine=eng, session_factory=add))
    q = {'org_id': str(org), 'site_id': str(site), 'view': 'list', 'month': month}
    items = c.get('/api/site/events', params=q).json()['items']
    assert len(items) == 3 and ids['e-closed'] not in [i['id'] for i in items]
    assert all(i['capacity_status'] == 'open' for i in items), items
    d = c.get(f"/api/site/events/{ids['e-public']}")
    assert d.status_code == 200 and len(d.json()) == 12 and d.json()['start_at'].endswith('+08:00')
    r1 = c.get(f"/api/site/events/{ids['e-closed']}")
    r2 = c.get(f'/api/site/events/{uuid.uuid4()}')
    assert r1.content == r2.content and r1.json()['error']['code'] == 'event_not_found'
    tag = c.get('/api/site/events', params={**q, 'industry_tag': 'ai'}).json()['items']
    assert sorted(i['id'] for i in tag) == sorted([ids['e-public'], ids['e-last'], ids['e-mid']])  # any slot
    p = c.get('/api/site/events', params={**q, 'event_type': 'closed_door'})
    assert p.status_code == 422 and p.json()['error']['code'] == 'invalid_parameter'
    free = c.get('/api/site/events', params={'view': 'list', 'month': month})  # no tenant, no config
    assert free.status_code == 200 and free.json()['page']['total'] == 3 and free.json()['page']['month'] == month
finally:
    eng.dispose()
    shutil.rmtree(work, ignore_errors=True)
print(len(items), 'items'); print('NO_TENANT_OK'); print('REPRO_OK')
