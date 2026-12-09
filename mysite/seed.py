import csv
import os
from collections import defaultdict
from datetime import date, datetime

from sqlalchemy.orm import Session

from mysite.api.auth import get_password_hash
from mysite.config import (
    COMMANDANT_PASSWORD,
    COMMANDANT_USERNAME,
    DATA_DIR,
    INSTRUCTOR_PASSWORD,
    INSTRUCTOR_USERNAME,
    WORKER_PASSWORD,
)
from mysite.db.database import SessionLocal
from mysite.db.models import (
    Bed,
    Building,
    Camp,
    Employee,
    Gender,
    Guest,
    Room,
    RoomStatus,
    Shift,
    SportFacility,
    SportSession,
    Stay,
    StayStatus,
    UserProfile,
    UserRole,
)

GENDERS = {'м': Gender.male, 'ж': Gender.female}
SHIFTS = {'дневная': Shift.day, 'ночная': Shift.night}
WEEKDAYS = {'пн': 0, 'вт': 1, 'ср': 2, 'чт': 3, 'пт': 4, 'сб': 5, 'вс': 6}


def normalize(value) -> str:
    return ' '.join(str(value).split()) if value is not None else ''


def parse_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(normalize(value), '%d.%m.%Y').date()


def read_csv(file_name: str) -> list[dict]:
    with open(os.path.join(DATA_DIR, file_name), encoding='utf-8-sig', newline='') as csv_file:
        reader = csv.reader(csv_file, delimiter=';')
        header = [normalize(cell).lower() for cell in next(reader)]
        return [
            dict(zip(header, (normalize(cell) for cell in row))) for row in reader if any(normalize(c) for c in row)
        ]


def get_or_create(db: Session, model, lookup: dict, **values):
    obj = db.query(model).filter_by(**lookup).first()
    if obj is None:
        obj = model(**lookup, **values)
        db.add(obj)
        db.flush()
    return obj


def seed_rooms(db: Session) -> None:
    for row in read_csv('комнаты.csv'):
        camp_db = get_or_create(db, Camp, {'name': row['лагерь']})
        building_db = get_or_create(db, Building, {'code': row['корпус']}, camp_id=camp_db.id)
        room_status = RoomStatus.repair if 'ремонт' in row['статус'].lower() else RoomStatus.active
        room_db = get_or_create(
            db,
            Room,
            {'code': row['комната']},
            building_id=building_db.id,
            floor=int(row['этаж']),
            capacity=int(row['мест']),
            is_female_floor=row['женский этаж'].lower() == 'да',
            status=room_status,
        )
        room_db.status = room_status
    db.flush()


def seed_beds(db: Session) -> dict[str, list[str]]:
    rooms = {room_db.code: room_db for room_db in db.query(Room).all()}
    existing = {value for (value,) in db.query(Bed.code)}
    bed_owners = {}
    for row in read_csv('койко_места.csv'):
        if row['койко-место'] not in existing:
            db.add(Bed(code=row['койко-место'], room_id=rooms[row['комната']].id))
        bed_owners[row['койко-место']] = [
            row[key] for key in ('закреплено за (таб. №)', 'сменщик (таб. №)') if row.get(key)
        ]
    db.flush()
    return bed_owners


def seed_employees(db: Session, bed_owners: dict[str, list[str]]) -> None:
    camps = {camp_db.name: camp_db for camp_db in db.query(Camp).all()}
    beds = {bed_db.code: bed_db for bed_db in db.query(Bed).all()}
    owner_bed = {number: code for code, numbers in bed_owners.items() for number in numbers}
    existing = {value for (value,) in db.query(Employee.personnel_number)}
    for row in read_csv('сотрудники.csv'):
        if row['таб. №'] in existing:
            continue
        bed_code = owner_bed.get(row['таб. №'])
        db.add(
            Employee(
                personnel_number=row['таб. №'],
                full_name=row['фио'],
                gender=GENDERS[row['пол'].lower()],
                department=row['подразделение'],
                position=row.get('должность') or None,
                camp_id=camps[row['лагерь']].id,
                shift=SHIFTS[row['смена'].lower()],
                bed_id=beds[bed_code].id if bed_code else None,
            )
        )
    db.flush()


def mark_buildings(db: Session) -> None:
    building_shifts = defaultdict(set)
    rows = (
        db.query(Building.id, Employee.shift)
        .join(Room, Room.building_id == Building.id)
        .join(Bed, Bed.room_id == Room.id)
        .join(Employee, Employee.bed_id == Bed.id)
    )
    for building_id, shift in rows:
        building_shifts[building_id].add(shift)
    for camp_db in db.query(Camp).all():
        split_by_shift = all(len(building_shifts[b.id]) == 1 for b in camp_db.buildings if building_shifts[b.id])
        for building_db in camp_db.buildings:
            shifts = building_shifts[building_db.id]
            building_db.for_guests = not shifts
            building_db.shift = next(iter(shifts)) if split_by_shift and len(shifts) == 1 else None
    db.flush()


def seed_guests(db: Session) -> None:
    existing = {value for (value,) in db.query(Guest.code)}
    for row in read_csv('гости_брони.csv'):
        if row['id'] in existing:
            continue
        db.add(
            Guest(
                code=row['id'],
                full_name=row['фио'],
                gender=GENDERS[row['пол'].lower()],
                organization=row.get('организация') or None,
                purpose=row.get('цель') or None,
                check_in=parse_date(row['дата заезда']),
                check_out=parse_date(row['дата выезда']),
            )
        )
    db.flush()


def seed_stays(db: Session) -> None:
    if db.query(Stay.id).first():
        return
    file_name = next(name for name in sorted(os.listdir(DATA_DIR)) if name.lower().startswith('заселение'))
    beds = {bed_db.code: bed_db for bed_db in db.query(Bed).all()}
    employees = {employee_db.personnel_number: employee_db for employee_db in db.query(Employee).all()}
    guests = {guest_db.code: guest_db for guest_db in db.query(Guest).all()}
    for row in read_csv(file_name):
        person_id = row['таб. № / id']
        is_guest = row['кто'].lower().startswith('гост')
        db.add(
            Stay(
                employee_id=None if is_guest else employees[person_id].id,
                guest_id=guests[person_id].id if is_guest else None,
                bed_id=beds[row['койко-место']].id,
                check_in=parse_date(row['заехал']),
                check_out=parse_date(row['плановый выезд']) if row.get('плановый выезд') else None,
                status=StayStatus.active,
                reason='исходное заселение',
            )
        )
    db.flush()


def seed_sport(db: Session) -> None:
    camps = {camp_db.name: camp_db for camp_db in db.query(Camp).all()}
    facilities = {}
    for row in read_csv('спорт_объекты.csv'):
        facility_db = get_or_create(
            db,
            SportFacility,
            {'name': row['объект'], 'camp_id': camps[row['лагерь']].id},
            capacity=int(row['мест на одно занятие']),
            instructor_name=row.get('инструктор') or None,
        )
        facilities[(row['объект'], row['лагерь'])] = facility_db
    if db.query(SportSession.id).first():
        return
    for row in read_csv('спорт_расписание.csv'):
        db.add(
            SportSession(
                facility_id=facilities[(row['объект'], row['лагерь'])].id,
                weekday=WEEKDAYS[row['день'].lower()[:2]],
                start_time=datetime.strptime(row['начало'], '%H:%M').time(),
                end_time=datetime.strptime(row['конец'], '%H:%M').time(),
                session_type=row.get('тип') or None,
            )
        )
    db.flush()


def seed_users(db: Session) -> None:
    for username, password, full_name, role in (
        (COMMANDANT_USERNAME, COMMANDANT_PASSWORD, 'Комендант', UserRole.commandant),
        (INSTRUCTOR_USERNAME, INSTRUCTOR_PASSWORD, 'Инструктор', UserRole.instructor),
    ):
        if password and not db.query(UserProfile.id).filter(UserProfile.username == username).first():
            db.add(UserProfile(username=username, full_name=full_name, role=role, password=get_password_hash(password)))
    if not WORKER_PASSWORD:
        print('WORKER_PASSWORD не задан, вахтовики пропущены')
        return
    existing = {value for (value,) in db.query(UserProfile.username)}
    worker_hash = get_password_hash(WORKER_PASSWORD)
    for employee_db in db.query(Employee).all():
        if employee_db.personnel_number not in existing:
            db.add(
                UserProfile(
                    username=employee_db.personnel_number,
                    full_name=employee_db.full_name,
                    role=UserRole.worker,
                    password=worker_hash,
                    employee_id=employee_db.id,
                )
            )
    db.flush()


def seed_data(db: Session) -> None:
    seed_rooms(db)
    bed_owners = seed_beds(db)
    seed_employees(db, bed_owners)
    mark_buildings(db)
    seed_guests(db)
    seed_stays(db)
    seed_sport(db)
    seed_users(db)


if __name__ == '__main__':
    with SessionLocal() as db:
        seed_data(db)
        db.commit()
    print('Seed выполнен')
