from datetime import date

from mysite.db.models import Employee, Gender, Guest, ImportBatch, IssueKind, RoomStatus, Stay, StayStatus, UserRole
from tests.conftest import CAMP_2700, auth_headers, make_row


def active_bed(db, personnel_number):
    stay_db = (
        db.query(Stay)
        .join(Employee, Stay.employee_id == Employee.id)
        .filter(Employee.personnel_number == personnel_number, Stay.status == StayStatus.active)
        .first()
    )
    return stay_db.bed.code if stay_db else None


def issues_by_number(data):
    return {issue['personnel_number']: issue for issue in data['issues']}


def test_departure_before_arrival_frees_fixed_bed(world, import_vakhta, db):
    response = import_vakhta(arrivals=[make_row('1002')], departures=[make_row('1001', check_out='12.12.2026')])

    assert response.status_code == 200
    data = response.json()
    assert data['checked_out'] == 1
    assert data['checked_in'] == 1
    assert data['assigned'][0]['reason'] == 'закреплённая кровать'
    assert active_bed(db, '1001') is None
    assert active_bed(db, '1002') == 'П2-101-1'


def test_fixed_bed_taken_by_partner_goes_to_funnel(world, import_vakhta, db):
    response = import_vakhta(arrivals=[make_row('1002')])

    data = response.json()
    assert data['assigned'][0]['bed_code'] == 'П2-101-2'
    assert data['assigned'][0]['reason'].startswith('закреплённая кровать занята сменщиком')
    assert 'дневная смена' in data['assigned'][0]['reason']


def test_fixed_bed_taken_and_no_place_is_unassigned(world, import_vakhta):
    response = import_vakhta(arrivals=[make_row('1030'), make_row('5001', note='Новый сотрудник'), make_row('1002')])

    data = response.json()
    issue = issues_by_number(data)['1002']
    assert issue['kind'] == IssueKind.unassigned
    assert issue['reason'].startswith('закреплённая кровать занята сменщиком')
    assert 'только в комнатах на ремонте' in issue['reason']


def test_invalid_rows_become_problems_without_failing(world, import_vakhta, db):
    response = import_vakhta(
        arrivals=[
            make_row('1002', shift=''),
            make_row('1003', gender=None),
            make_row(None, full_name='Без Номера'),
            make_row('1020', camp='Неизвестный'),
            make_row('1021', camp=CAMP_2700, shift='Ночная', check_in='не дата'),
            make_row('1010', gender='Ж', department='Медслужба'),
        ]
    )

    assert response.status_code == 200
    data = response.json()
    issues = issues_by_number(data)
    assert 'не указана смена' in issues['1002']['reason']
    assert 'не указан пол' in issues['1003']['reason']
    assert 'не указан табельный номер' in issues[None]['reason']
    assert 'неизвестный лагерь' in issues['1020']['reason']
    assert 'неверная дата заезда' in issues['1021']['reason']
    assert data['problems'] == 5
    assert data['checked_in'] == 1
    assert active_bed(db, '1010') == 'П3-201-1'


def test_duplicate_in_list_processed_once(world, import_vakhta, db):
    response = import_vakhta(arrivals=[make_row('1020', camp=CAMP_2700), make_row('1020', camp=CAMP_2700)])

    data = response.json()
    assert data['checked_in'] == 1
    assert data['duplicates'] == 1
    assert data['issues'][0]['kind'] == IssueKind.duplicate
    assert db.query(Stay).filter(Stay.status == StayStatus.active).count() == 2


def test_new_employee_settled_by_funnel(world, import_vakhta, db):
    response = import_vakhta(
        arrivals=[make_row('9001', full_name='Новиков Новичок', shift='Ночная', camp=CAMP_2700, department='Рудник')]
    )

    data = response.json()
    assert data['assigned'][0]['bed_code'] == 'Л2-101-1'
    employee_db = db.query(Employee).filter(Employee.personnel_number == '9001').first()
    assert employee_db.is_new is True
    assert employee_db.bed_id is None


def test_note_not_fixed_ignores_fixed_bed(world, import_vakhta):
    response = import_vakhta(
        arrivals=[make_row('1020', camp=CAMP_2700, note='Новый сотрудник, место НЕ закреплено')],
    )

    data = response.json()
    assert data['assigned'][0]['bed_code'] == 'Л1-101-1'
    assert data['assigned'][0]['reason'] != 'закреплённая кровать'


def test_women_only_on_female_floor(world, import_vakhta, db):
    response = import_vakhta(
        arrivals=[
            make_row('9101', full_name='Асанова Айгуль', gender='Ж', department='Хозслужба'),
            make_row('9102', full_name='Бекова Бермет', gender='ж', department='Хозслужба'),
            make_row('9103', full_name='Сыдыкова Сайкал', gender='Ж', department='Хозслужба'),
            make_row('9104', full_name='Токтосунова Нуриза', gender='Ж', department='Рудник', camp=CAMP_2700),
        ]
    )

    data = response.json()
    placed = {item['personnel_number']: item for item in data['assigned']}
    assert {placed['9101']['bed_code'], placed['9102']['bed_code']} == {'П3-201-1', 'П3-201-2'}
    assert 'женский этаж' in placed['9101']['reason']
    issues = issues_by_number(data)
    assert issues['9103']['kind'] == IssueKind.unassigned
    assert 'нет свободных мест' in issues['9103']['reason'] or 'женских' in issues['9103']['reason']
    assert 'нет женских мест' in issues['9104']['reason']


def test_men_never_on_female_floor(world, import_vakhta, db):
    world['beds']['П2-308-1'].room.status = RoomStatus.active
    db.commit()

    response = import_vakhta(
        arrivals=[make_row('1030'), make_row('1002'), make_row('9201'), make_row('9202')],
    )

    data = response.json()
    beds = {item['bed_code'] for item in data['assigned']}
    assert not any(code.startswith('П3') for code in beds)
    assert 'нет мужских мест' in issues_by_number(data)['9202']['reason']


def test_repair_room_never_used(world, import_vakhta):
    response = import_vakhta(arrivals=[make_row('1030')])

    data = response.json()
    assert data['assigned'][0]['bed_code'] != 'П2-308-1'
    assert data['assigned'][0]['reason'].startswith('комната закреплённой кровати на ремонте')


def test_night_shift_not_in_day_room_and_day_building(world, import_vakhta, db):
    response = import_vakhta(
        arrivals=[
            make_row('1021', camp=CAMP_2700, shift='Ночная', department='Рудник'),
            make_row('9301', camp=CAMP_2700, shift='Ночная', department='Рудник'),
            make_row('9302', shift='Ночная'),
        ]
    )

    data = response.json()
    issues = issues_by_number(data)
    assert active_bed(db, '1021') == 'Л2-101-1'
    assert 'нет места на ночной смене' in issues['9301']['reason']
    placed = {item['personnel_number']: item['bed_code'] for item in data['assigned']}
    assert placed['9302'] == 'П2-102-1'


def test_partners_in_same_list_do_not_share_bed(world, import_vakhta, db):
    db.query(Stay).delete()
    db.commit()

    response = import_vakhta(arrivals=[make_row('1001'), make_row('1002')])

    data = response.json()
    placed = {item['personnel_number']: item for item in data['assigned']}
    assert placed['1001']['bed_code'] == 'П2-101-1'
    assert placed['1002']['bed_code'] != 'П2-101-1'
    assert 'занята сменщиком' in placed['1002']['reason']


def test_already_settled_is_problem(world, import_vakhta):
    response = import_vakhta(arrivals=[make_row('1001')])

    issue = response.json()['issues'][0]
    assert issue['kind'] == IssueKind.problem
    assert 'уже заселён' in issue['reason']


def test_departure_of_not_settled_is_problem(world, import_vakhta):
    response = import_vakhta(departures=[make_row('1003', check_out='12.12.2026')])

    data = response.json()
    assert data['checked_out'] == 0
    assert 'не заселён' in data['issues'][0]['reason']


def test_dry_run_does_not_change_database(world, import_vakhta, db):
    response = import_vakhta(
        arrivals=[make_row('1002'), make_row('9001', shift='')],
        departures=[make_row('1001')],
        dry_run=True,
    )

    assert response.status_code == 200
    data = response.json()
    assert data['dry_run'] is True
    assert data['checked_in'] == 1 and data['checked_out'] == 1 and data['problems'] == 1
    before = {item['building']: item['free'] for item in data['free_before']}
    after = {item['building']: item['free'] for item in data['free_after']}
    assert before == after
    assert active_bed(db, '1001') == 'П2-101-1'
    assert active_bed(db, '1002') is None
    batch_db = db.query(ImportBatch).filter(ImportBatch.id == data['batch_id']).first()
    assert batch_db.dry_run is True and batch_db.problems == 1

    applied = import_vakhta(arrivals=[make_row('1002')], departures=[make_row('1001')]).json()
    assert applied['dry_run'] is False
    assert active_bed(db, '1002') == 'П2-101-1'


def test_free_places_summary(world, client, commandant_headers, import_vakhta):
    summary = {item['building']: item for item in client.get('/accommodation/free', headers=commandant_headers).json()}
    assert summary['П2']['total'] == 4
    assert summary['П2']['occupied'] == 1
    assert summary['П2']['repair'] == 1
    assert summary['П2']['free'] == 2
    assert summary['Л1']['free_night'] == 0

    import_vakhta(arrivals=[make_row('1003', shift='Ночная')])
    summary = {item['building']: item for item in client.get('/accommodation/free', headers=commandant_headers).json()}
    assert summary['П2']['free'] == 1


def test_guests_men_to_guest_building_women_to_female_floor(world, client, commandant_headers, db):
    on_date = date(2026, 12, 14)
    guests = [
        Guest(code='Г-1', full_name='Гость 1', gender=Gender.male, check_in=on_date, check_out=date(2026, 12, 20)),
        Guest(code='Г-2', full_name='Гость 2', gender=Gender.male, check_in=on_date, check_out=date(2026, 12, 20)),
        Guest(code='Г-3', full_name='Гость 3', gender=Gender.male, check_in=on_date, check_out=date(2026, 12, 20)),
        Guest(code='Г-4', full_name='Гостья 4', gender=Gender.female, check_in=on_date, check_out=date(2026, 12, 20)),
    ]
    db.add_all(guests)
    db.commit()

    response = client.post(f'/guest/settle?on_date={on_date}', headers=commandant_headers)

    data = response.json()
    placed = {item['personnel_number']: item['bed_code'] for item in data['assigned']}
    assert placed['Г-1'].startswith('П4') and placed['Г-2'].startswith('П4')
    assert placed['Г-4'].startswith('П3-201')
    issue = issues_by_number(data)['Г-3']
    assert issue['kind'] == IssueKind.unassigned
    assert 'гостевом корпусе' in issue['reason']


def test_guest_checked_out_on_vakhta_date(world, import_vakhta, db):
    guest_db = Guest(
        code='Г-9', full_name='Гость', gender=Gender.male, check_in=date(2026, 12, 8), check_out=date(2026, 12, 12)
    )
    db.add(guest_db)
    db.flush()
    db.add(Stay(guest_id=guest_db.id, bed_id=world['beds']['П4-101-1'].id, check_in=date(2026, 12, 8)))
    db.commit()

    data = import_vakhta(arrivals=[make_row('1002')], departures=[make_row('1001')]).json()

    assert data['checked_out'] == 2
    assert db.query(Stay).filter(Stay.guest_id == guest_db.id).first().status == StayStatus.closed


def test_transfer_checks(world, import_vakhta, client, commandant_headers, db):
    stay_id = db.query(Stay).filter(Stay.status == StayStatus.active).first().id
    beds = world['beds']

    def transfer(bed_code):
        return client.post(
            f'/accommodation/transfer/{stay_id}', json={'bed_id': beds[bed_code].id}, headers=commandant_headers
        )

    assert transfer('П2-308-1').status_code == 409
    assert transfer('П3-201-1').status_code == 409
    assert transfer('П4-101-1').status_code == 409
    assert transfer('Л1-101-1').status_code == 409
    import_vakhta(arrivals=[make_row('1003', shift='Ночная')])
    assert transfer('П2-102-1').status_code == 409

    response = transfer('П2-101-2')
    assert response.status_code == 200
    assert response.json()['bed']['code'] == 'П2-101-2'
    summary = {item['building']: item for item in client.get('/accommodation/free', headers=commandant_headers).json()}
    assert summary['П2']['occupied'] == 2


def test_roles_and_my_place(world, make_user, import_vakhta, client):
    worker = make_user('1001', UserRole.worker, world['employees']['1001'])
    worker_headers = auth_headers(worker)

    assert import_vakhta(arrivals=[make_row('1002')], headers=worker_headers).status_code == 403
    assert client.get('/accommodation/free', headers=worker_headers).status_code == 403
    response = client.get('/accommodation/my', headers=worker_headers)
    assert response.status_code == 200
    assert response.json()['bed']['code'] == 'П2-101-1'


def test_bad_file_rejected(world, client, commandant_headers):
    response = client.post(
        '/accommodation/import', files={'file': ('a.xlsx', b'not excel')}, headers=commandant_headers
    )
    assert response.status_code == 400


def test_login_by_personnel_number(world, make_user, client):
    make_user('1001', UserRole.worker, world['employees']['1001'])

    response = client.post('/auth/login', data={'username': ' 1001 ', 'password': 'pass12345'})
    assert response.status_code == 200
    assert response.json()['role'] == 'worker'
    assert client.post('/auth/login', data={'username': '1001', 'password': 'wrong'}).status_code == 401


def test_lives_in_camp_where_works(world, import_vakhta, db):
    response = import_vakhta(
        arrivals=[
            make_row('1020', camp=CAMP_2700, department='Рудник'),
            make_row('9401', camp=CAMP_2700, department='Рудник'),
        ]
    )

    data = response.json()
    issue = issues_by_number(data)['9401']
    assert issue['kind'] == IssueKind.unassigned
    assert CAMP_2700 in issue['reason']
    assert active_bed(db, '9401') is None


def test_reason_format_for_female_floor(world, import_vakhta):
    response = import_vakhta(arrivals=[make_row('9501', full_name='Асанова Айпери', gender='Ж')])

    assert response.json()['assigned'][0]['reason'] == 'П3 эт. 2: женский этаж, дневная смена'
