import os, sys, uuid, tempfile, shutil
sys.path.insert(0, os.getcwd())  # run from the repository root
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base
from app.models import EventType, SiteEventView
from app.main import create_app  # factory signature: create_app(engine=..., session_factory=...)
work = tempfile.mkdtemp(prefix='repro-')  # throw-away dir: nothing is written to the work tree
org, site, now = uuid.uuid4(), uuid.uuid4(), datetime.now(timezone.utc)
start = now + timedelta(days=1)  # a future event, so capacity_status has to stay open
eng = create_engine('sqlite+pysqlite:///' + os.path.join(work, 'repro.db'), connect_args={'check_same_thread': False})
Base.metadata.create_all(eng)
add = sessionmaker(bind=eng, expire_on_commit=False)
ids = {}
for eid, kind in (('e-public', 'public'), ('e-member', 'member_only'), ('e-closed', 'closed_door')):
    row = SiteEventView(id=uuid.uuid4(), org_id=org, site_id=site, event_id=eid, title=eid, start_at=start,
        end_at=start + timedelta(hours=1), venue_label='hall',
        event_type=EventType(kind),  # enum member, not a bare string
        industry_tags=['ai'],
        capacity_status='open',  # validate_strings=True matches the member value 'open'
        created_at=now, updated_at=now, synced_at=now)
    ids[eid] = str(row.id)
    with add() as s:
        s.add(row); s.commit()
try:
    c = TestClient(create_app(engine=eng, session_factory=add))
    q = {'org_id': str(org), 'site_id': str(site), 'view': 'list', 'month': start.astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m')}
    items = c.get('/api/site/events', params=q).json()['items']
    assert len(items) == 2 and ids['e-closed'] not in [i['id'] for i in items]
    assert all(i['capacity_status'] == 'open' for i in items), items
    comma = c.get('/api/site/events', params={**q, 'event_type': 'public,member_only'}).json()['items']
    assert [i['id'] for i in comma] == [i['id'] for i in items]  # comma form == repeated form
    d = c.get(f"/api/site/events/{ids['e-public']}")
    assert d.status_code == 200 and len(d.json()) == 12 and d.json()['start_at'].endswith('+08:00')
    r1 = c.get(f"/api/site/events/{ids['e-closed']}")
    r2 = c.get(f'/api/site/events/{uuid.uuid4()}')
    assert r1.content == r2.content and r1.json()['error']['code'] == 'event_not_found'
    p = c.get('/api/site/events', params={**q, 'event_type': 'closed_door'})
    assert p.status_code == 422 and p.json()['error']['code'] == 'invalid_parameter'
finally:
    eng.dispose()
    shutil.rmtree(work, ignore_errors=True)  # no database file survives the run
print('REPRO_ITEMS', len(items))
print('REPRO_OK')