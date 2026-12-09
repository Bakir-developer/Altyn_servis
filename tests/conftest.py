import os
from datetime import date
from io import BytesIO

from dotenv import load_dotenv

load_dotenv()
TEST_DATABASE_URL = os.getenv('TEST_DATABASE_URL', '')
assert 'test' in TEST_DATABASE_URL, 'TEST_DATABASE_URL должен указывать на тестовую БД'
os.environ['DATABASE_URL'] = TEST_DATABASE_URL
os.environ['SECRET_KEY'] = 'test-secret-key-for-pytest-only-0123456789'

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from main import altyn_app  # noqa: E402
from mysite.api.auth import create_access_token, get_password_hash  # noqa: E402
from mysite.db.database import Base, engine, get_db  # noqa: E402
from mysite.db.models import (  # noqa: E402
    Bed,
    Building,
    Camp,
    Employee,
    Gender,
    Room,
    RoomStatus,
    Shift,
    Stay,
    StayStatus,
    UserProfile,
    UserRole,
)

TestingSessionLocal = sessionmaker(bind=engine)

PASSWORD = 'pass12345'
PIONEER = 'Пионерский лагерь'
CAMP_2700 = 'Лагерь 2700'
HEADER = ['№', 'Таб. №', 'ФИО', 'Пол', 'Подразделение', 'Должность', 'Смена', 'Лагерь', 'Дата заезда', 'Дата выезда']


@pytest.fixture(scope='session', autouse=True)
def create_tables():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection, join_transaction_mode='create_savepoint')
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def client(db):
    def override_get_db():
        yield db

    altyn_app.dependency_overrides[get_db] = override_get_db
    with TestClient(altyn_app) as test_client:
        yield test_client
    altyn_app.dependency_overrides.clear()


def auth_headers(user_db: UserProfile) -> dict:
    token = create_access_token({'sub': user_db.username, 'user_id': user_db.id})
    return {'Authorization': f'Bearer {token}'}


def make_row(
    personnel_number,
    full_name='Тестов Тест',
    gender='М',
    department='ЗИФ',
    shift='Дневная',
    camp=PIONEER,
    check_in='12.12.2026',
    check_out='27.12.2026',
    note=None,
):
    return [personnel_number, full_name, gender, department, 'Рабочий', shift, camp, check_in, check_out, note]


def make_vakhta_file(arrivals=(), departures=()) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in ((' ЗАЕЗД ', arrivals), ('Выезд', departures)):
        sheet = workbook.create_sheet(title)
        sheet.append(['Список работников на вахту'])
        sheet.append([])
        sheet.append([])
        sheet.append([f'  {cell.upper()} ' if cell == 'Таб. №' else cell for cell in HEADER] + ['Примечание'])
        for number, row in enumerate(rows, start=1):
            sheet.append([number, *row])
            if number == 1:
                sheet.append([])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def make_user(db):
    def _make_user(username, role=UserRole.worker, employee_db=None):
        user_db = UserProfile(
            username=username,
            full_name=f'Тест {username}',
            role=role,
            password=get_password_hash(PASSWORD),
            employee_id=employee_db.id if employee_db else None,
        )
        db.add(user_db)
        db.commit()
        db.refresh(user_db)
        return user_db

    return _make_user


@pytest.fixture
def commandant(make_user):
    return make_user('commandant', UserRole.commandant)


@pytest.fixture
def commandant_headers(commandant):
    return auth_headers(commandant)


@pytest.fixture
def world(db):
    pioneer = Camp(name=PIONEER)
    camp_2700 = Camp(name=CAMP_2700)
    db.add_all([pioneer, camp_2700])
    db.flush()
    buildings = {
        'П2': Building(code='П2', camp_id=pioneer.id),
        'П3': Building(code='П3', camp_id=pioneer.id),
        'П4': Building(code='П4', camp_id=pioneer.id, for_guests=True),
        'Л1': Building(code='Л1', camp_id=camp_2700.id, shift=Shift.day),
        'Л2': Building(code='Л2', camp_id=camp_2700.id, shift=Shift.night),
    }
    db.add_all(buildings.values())
    db.flush()
    rooms_data = [
        ('П2-101', 'П2', 1, 2, False, RoomStatus.active),
        ('П2-102', 'П2', 1, 1, False, RoomStatus.active),
        ('П2-308', 'П2', 3, 1, False, RoomStatus.repair),
        ('П3-201', 'П3', 2, 2, True, RoomStatus.active),
        ('П4-101', 'П4', 1, 2, False, RoomStatus.active),
        ('Л1-101', 'Л1', 1, 1, False, RoomStatus.active),
        ('Л2-101', 'Л2', 1, 1, False, RoomStatus.active),
    ]
    beds = {}
    for code, building_code, floor, capacity, is_female_floor, room_status in rooms_data:
        room_db = Room(
            code=code,
            building_id=buildings[building_code].id,
            floor=floor,
            capacity=capacity,
            is_female_floor=is_female_floor,
            status=room_status,
        )
        db.add(room_db)
        db.flush()
        for number in range(1, capacity + 1):
            bed_db = Bed(code=f'{code}-{number}', room_id=room_db.id)
            db.add(bed_db)
            db.flush()
            beds[bed_db.code] = bed_db
    employees_data = [
        ('1001', Gender.male, 'ЗИФ', pioneer, Shift.day, 'П2-101-1'),
        ('1002', Gender.male, 'ЗИФ', pioneer, Shift.day, 'П2-101-1'),
        ('1003', Gender.male, 'ЗИФ', pioneer, Shift.night, 'П2-102-1'),
        ('1010', Gender.female, 'Медслужба', pioneer, Shift.day, 'П3-201-1'),
        ('1020', Gender.male, 'Рудник', camp_2700, Shift.day, 'Л1-101-1'),
        ('1021', Gender.male, 'Рудник', camp_2700, Shift.night, 'Л2-101-1'),
        ('1030', Gender.male, 'ЗИФ', pioneer, Shift.day, 'П2-308-1'),
    ]
    employees = {}
    for personnel_number, gender, department, camp_db, shift, bed_code in employees_data:
        employee_db = Employee(
            personnel_number=personnel_number,
            full_name=f'Сотрудник {personnel_number}',
            gender=gender,
            department=department,
            camp_id=camp_db.id,
            shift=shift,
            bed_id=beds[bed_code].id,
        )
        db.add(employee_db)
        employees[personnel_number] = employee_db
    db.flush()
    db.add(
        Stay(
            employee_id=employees['1001'].id,
            bed_id=beds['П2-101-1'].id,
            check_in=date(2026, 11, 27),
            check_out=date(2026, 12, 12),
            status=StayStatus.active,
        )
    )
    db.commit()
    return {'camps': {PIONEER: pioneer, CAMP_2700: camp_2700}, 'beds': beds, 'employees': employees}


@pytest.fixture
def import_vakhta(client, commandant_headers):
    def _import_vakhta(arrivals=(), departures=(), dry_run=False, headers=None):
        return client.post(
            f'/accommodation/import?dry_run={str(dry_run).lower()}',
            files={'file': ('Вахта.xlsx', make_vakhta_file(arrivals, departures))},
            headers=headers or commandant_headers,
        )

    return _import_vakhta
