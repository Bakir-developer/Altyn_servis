import threading
from datetime import time, timedelta

import pytest
from fastapi.testclient import TestClient

from main import altyn_app
from mysite.api.sport import camp_today
from mysite.db.database import SessionLocal
from mysite.db.models import (
    Camp,
    Employee,
    Gender,
    Shift,
    SportBooking,
    SportFacility,
    SportSession,
    UserProfile,
    UserRole,
)
from tests.conftest import CAMP_2700, PIONEER, auth_headers


def next_date(weekday: int, days_ahead: int = 1):
    day = camp_today() + timedelta(days=days_ahead)
    while day.weekday() != weekday:
        day += timedelta(days=1)
    return day


@pytest.fixture
def sport(world, db, make_user):
    pioneer = world['camps'][PIONEER]
    camp_2700 = world['camps'][CAMP_2700]
    facilities = {
        'football': SportFacility(name='Футбол', camp_id=pioneer.id, capacity=2),
        'fitness_2700': SportFacility(name='Фитнес-зал', camp_id=camp_2700.id, capacity=16),
    }
    db.add_all(facilities.values())
    db.flush()
    weekday = (camp_today() + timedelta(days=1)).weekday()
    sessions = {
        'football': SportSession(
            facility_id=facilities['football'].id, weekday=weekday, start_time=time(21), end_time=time(22, 30)
        ),
        'fitness_2700': SportSession(
            facility_id=facilities['fitness_2700'].id, weekday=weekday, start_time=time(6), end_time=time(7, 30)
        ),
    }
    db.add_all(sessions.values())
    db.commit()
    employees = world['employees']
    users = {
        'pioneer_1': make_user('1001', UserRole.worker, employees['1001']),
        'pioneer_2': make_user('1002', UserRole.worker, employees['1002']),
        'pioneer_3': make_user('1003', UserRole.worker, employees['1003']),
        'miner': make_user('1020', UserRole.worker, employees['1020']),
        'instructor': make_user('instructor', UserRole.instructor),
    }
    return {'sessions': sessions, 'users': users, 'date': next_date(weekday)}


def book(client, user_db, session_db, booking_date):
    return client.post(
        '/sport-booking/create',
        json={'session_id': session_db.id, 'booking_date': str(booking_date)},
        headers=auth_headers(user_db),
    )


def test_schedule_only_own_camp(sport, client):
    pioneer_schedule = client.get('/sport/schedule', headers=auth_headers(sport['users']['pioneer_1'])).json()
    miner_schedule = client.get('/sport/schedule', headers=auth_headers(sport['users']['miner'])).json()

    assert {item['facility_name'] for item in pioneer_schedule} == {'Футбол'}
    assert {item['facility_name'] for item in miner_schedule} == {'Фитнес-зал'}
    assert client.get('/sport/schedule?days=7').status_code == 401


def test_booking_overflow_and_is_full(sport, client):
    users, session_db, booking_date = sport['users'], sport['sessions']['football'], sport['date']

    assert book(client, users['pioneer_1'], session_db, booking_date).status_code == 200
    assert book(client, users['pioneer_2'], session_db, booking_date).status_code == 200
    response = book(client, users['pioneer_3'], session_db, booking_date)

    assert response.status_code == 409
    assert response.json()['detail'] == 'Свободных мест нет'
    schedule = client.get(
        f'/sport/schedule?date_from={booking_date}&days=1', headers=auth_headers(users['pioneer_3'])
    ).json()
    assert schedule[0]['booked'] == 2
    assert schedule[0]['is_full'] is True
    assert schedule[0]['is_booked'] is False


def test_double_booking_rejected(sport, client):
    users, session_db, booking_date = sport['users'], sport['sessions']['football'], sport['date']

    assert book(client, users['pioneer_1'], session_db, booking_date).status_code == 200
    assert book(client, users['pioneer_1'], session_db, booking_date).status_code == 409


def test_booking_in_past_rejected(sport, client):
    session_db = sport['sessions']['football']
    past_date = camp_today() - timedelta(days=7 - (session_db.weekday - camp_today().weekday()) % 7)

    response = book(client, sport['users']['pioneer_1'], session_db, past_date)

    assert response.status_code == 400


def test_booking_other_camp_or_wrong_weekday(sport, client):
    users, booking_date = sport['users'], sport['date']

    assert book(client, users['miner'], sport['sessions']['football'], booking_date).status_code == 404
    wrong_day = booking_date + timedelta(days=1)
    assert book(client, users['pioneer_1'], sport['sessions']['football'], wrong_day).status_code == 400


def test_cancel_booking_frees_place(sport, client):
    users, session_db, booking_date = sport['users'], sport['sessions']['football'], sport['date']
    booking_id = book(client, users['pioneer_1'], session_db, booking_date).json()['id']
    book(client, users['pioneer_2'], session_db, booking_date)

    assert (
        client.delete(f'/sport-booking/delete/{booking_id}', headers=auth_headers(users['pioneer_2'])).status_code
        == 404
    )
    response = client.delete(f'/sport-booking/delete/{booking_id}', headers=auth_headers(users['pioneer_1']))

    assert response.status_code == 200
    assert book(client, users['pioneer_3'], session_db, booking_date).status_code == 200


def test_instructor_marks_attendance(sport, client, db):
    users, session_db = sport['users'], sport['sessions']['football']
    booking_db = SportBooking(
        session_id=session_db.id, booking_date=camp_today(), employee_id=users['pioneer_1'].employee_id
    )
    db.add(booking_db)
    db.commit()

    assert (
        client.post(
            f'/sport-booking/attend/{booking_db.id}', json={'attended': True}, headers=auth_headers(users['pioneer_1'])
        ).status_code
        == 403
    )
    response = client.post(
        f'/sport-booking/attend/{booking_db.id}', json={'attended': True}, headers=auth_headers(users['instructor'])
    )

    assert response.status_code == 200
    assert response.json()['attended'] is True


@pytest.fixture
def committed_last_place():
    with SessionLocal() as db:
        camp_db = Camp(name='Гоночный лагерь')
        db.add(camp_db)
        db.flush()
        facility_db = SportFacility(name='Волейбол', camp_id=camp_db.id, capacity=1)
        db.add(facility_db)
        db.flush()
        weekday = (camp_today() + timedelta(days=1)).weekday()
        session_db = SportSession(facility_id=facility_db.id, weekday=weekday, start_time=time(21), end_time=time(22))
        db.add(session_db)
        users = []
        for number in ('8801', '8802', '8803', '8804'):
            employee_db = Employee(
                personnel_number=number,
                full_name=f'Гонщик {number}',
                gender=Gender.male,
                department='ЗИФ',
                camp_id=camp_db.id,
                shift=Shift.day,
            )
            db.add(employee_db)
            db.flush()
            user_db = UserProfile(
                username=number, full_name=employee_db.full_name, password='x', employee_id=employee_db.id
            )
            db.add(user_db)
            users.append(user_db)
        db.commit()
        data = {'session_id': session_db.id, 'date': next_date(weekday), 'users': [auth_headers(u) for u in users]}
        ids = {'camp': camp_db.id, 'facility': facility_db.id, 'session': session_db.id}
    yield data
    with SessionLocal() as db:
        db.query(SportBooking).filter(SportBooking.session_id == ids['session']).delete()
        db.query(SportSession).filter(SportSession.id == ids['session']).delete()
        db.query(SportFacility).filter(SportFacility.id == ids['facility']).delete()
        employee_ids = [e.id for e in db.query(Employee).filter(Employee.camp_id == ids['camp'])]
        db.query(UserProfile).filter(UserProfile.employee_id.in_(employee_ids)).delete()
        db.query(Employee).filter(Employee.id.in_(employee_ids)).delete()
        db.query(Camp).filter(Camp.id == ids['camp']).delete()
        db.commit()


def test_race_for_last_place(committed_last_place):
    session_id, booking_date = committed_last_place['session_id'], committed_last_place['date']
    statuses = []

    def late_booking():
        with TestClient(altyn_app) as race_client:
            response = race_client.post(
                '/sport-booking/create',
                json={'session_id': session_id, 'booking_date': str(booking_date)},
                headers=committed_last_place['users'][1],
            )
            statuses.append(response.status_code)

    with SessionLocal() as first_db:
        first_db.query(SportSession).filter(SportSession.id == session_id).with_for_update().first()
        thread = threading.Thread(target=late_booking)
        thread.start()
        thread.join(timeout=1)
        assert thread.is_alive()
        employee_id = first_db.query(UserProfile.employee_id).filter(UserProfile.username == '8801').scalar()
        first_db.add(SportBooking(session_id=session_id, booking_date=booking_date, employee_id=employee_id))
        first_db.commit()
    thread.join(timeout=10)

    assert statuses == [409]
    with SessionLocal() as db:
        assert db.query(SportBooking).filter(SportBooking.session_id == session_id).count() == 1
