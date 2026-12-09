from collections import Counter, defaultdict
from datetime import date, datetime
from io import BytesIO
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy.orm import Session, joinedload

from mysite.api.dependencies import get_current_employee, require_role
from mysite.config import MAX_UPLOAD_SIZE
from mysite.db.database import get_db
from mysite.db.models import (
    AllocationIssue,
    Bed,
    Building,
    Camp,
    Employee,
    Gender,
    Guest,
    ImportBatch,
    IssueKind,
    Room,
    RoomStatus,
    Shift,
    Stay,
    StayStatus,
    UserProfile,
    UserRole,
)
from mysite.db.schema import (
    AllocationIssueListSchema,
    FreeBedSummarySchema,
    GuestListSchema,
    ImportBatchListSchema,
    ImportResultSchema,
    StayDetailSchema,
    StayListSchema,
    StayTransferSchema,
)

accommodation_router = APIRouter(prefix='/accommodation', tags=['Accommodation'])
guest_router = APIRouter(prefix='/guest', tags=['Guest'])

COLUMNS = {
    'таб.№': 'personnel_number',
    'фио': 'full_name',
    'пол': 'gender',
    'подразделение': 'department',
    'должность': 'position',
    'смена': 'shift',
    'лагерь': 'camp',
    'датазаезда': 'check_in',
    'датавыезда': 'check_out',
    'примечание': 'note',
}
GENDERS = {'м': Gender.male, 'муж': Gender.male, 'ж': Gender.female, 'жен': Gender.female}
SHIFTS = {'дневная': Shift.day, 'день': Shift.day, 'ночная': Shift.night, 'ночь': Shift.night}
SHIFT_NAME = {Shift.day: 'дневная', Shift.night: 'ночная'}
SHIFT_ON = {Shift.day: 'дневной', Shift.night: 'ночной'}
NEW_EMPLOYEE_NOTE = 'место не закреплено'


def normalize(value) -> str:
    return ' '.join(str(value).split()) if value is not None else ''


def parse_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(normalize(value), '%d.%m.%Y').date()


def parse_personnel_number(value) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return normalize(value)


def read_sheet(sheet) -> list[tuple[int, dict]]:
    rows = list(sheet.iter_rows(values_only=True))
    for header_index, row in enumerate(rows[:30]):
        header = [normalize(cell).lower().replace(' ', '') for cell in row]
        if 'таб.№' in header:
            break
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f'В листе «{sheet.title}» не найден заголовок «Таб. №»'
        )
    keys = [COLUMNS.get(cell) for cell in header]
    result = []
    for number, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if not any(normalize(cell) for cell in row):
            continue
        result.append((number, {key: value for key, value in zip(keys, row) if key}))
    return result


def read_workbook(content: bytes) -> tuple[list, list]:
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Не удалось прочитать Excel-файл')
    sheets = {normalize(sheet.title).lower(): sheet for sheet in workbook.worksheets}
    if 'заезд' not in sheets and 'выезд' not in sheets:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='В файле нет листов «Заезд» и «Выезд»')
    arrivals = read_sheet(sheets['заезд']) if 'заезд' in sheets else []
    departures = read_sheet(sheets['выезд']) if 'выезд' in sheets else []
    return arrivals, departures


def detect_vakhta_date(arrivals: list, departures: list) -> date:
    dates = Counter()
    for rows, key in ((arrivals, 'check_in'), (departures, 'check_out')):
        for _, row in rows:
            try:
                dates[parse_date(row.get(key))] += 1
            except (TypeError, ValueError):
                continue
        if dates:
            return dates.most_common(1)[0][0]
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Не удалось определить дату вахты')


def load_state(db: Session) -> dict:
    beds = (
        db.query(Bed)
        .options(joinedload(Bed.room).joinedload(Room.building).joinedload(Building.camp))
        .order_by(Bed.code)
        .all()
    )
    state = {'beds': beds, 'bed_by_id': {bed_db.id: bed_db for bed_db in beds}, 'occupant': {}, 'room_shifts': {}}
    state['room_shifts'] = defaultdict(Counter)
    stays = db.query(Stay).options(joinedload(Stay.employee)).filter(Stay.status == StayStatus.active).all()
    for stay_db in stays:
        employee_db = stay_db.employee
        occupy(
            state,
            state['bed_by_id'][stay_db.bed_id],
            employee_db.shift if employee_db else None,
            employee_db.bed_id if employee_db else None,
        )
    return state


def occupy(state: dict, bed_db: Bed, shift: Shift | None, fixed_bed_id: int | None = None):
    state['occupant'][bed_db.id] = {'shift': shift, 'fixed_bed_id': fixed_bed_id}
    if shift is not None:
        state['room_shifts'][bed_db.room_id][shift] += 1


def shift_fits(state: dict, bed_db: Bed, shift: Shift) -> bool:
    building_shift = bed_db.room.building.shift
    if building_shift is not None and building_shift != shift:
        return False
    return all(room_shift == shift for room_shift in state['room_shifts'][bed_db.room_id])


def department_rank(db: Session) -> Counter:
    rows = (
        db.query(Employee.department, Room.building_id)
        .join(Bed, Employee.bed_id == Bed.id)
        .join(Room, Bed.room_id == Room.id)
        .all()
    )
    return Counter(rows)


def find_bed(state: dict, camp_db: Camp, shift: Shift, gender: Gender, department: str, rank: Counter):
    candidates = [
        bed_db
        for bed_db in state['beds']
        if bed_db.room.building.camp_id == camp_db.id and not bed_db.room.building.for_guests
    ]
    if not candidates:
        return None, f'нет мест в лагере «{camp_db.name}»'
    candidates = [bed_db for bed_db in candidates if bed_db.id not in state['occupant']]
    if not candidates:
        return None, f'нет свободных мест в лагере «{camp_db.name}»'
    candidates = [bed_db for bed_db in candidates if shift_fits(state, bed_db, shift)]
    if not candidates:
        return None, f'нет места на {SHIFT_ON[shift]} смене в лагере «{camp_db.name}»'
    is_female = gender == Gender.female
    candidates = [bed_db for bed_db in candidates if bed_db.room.is_female_floor == is_female]
    if not candidates:
        gender_text = 'женских' if is_female else 'мужских'
        return None, f'нет {gender_text} мест в лагере «{camp_db.name}»'
    candidates = [bed_db for bed_db in candidates if bed_db.room.status == RoomStatus.active]
    if not candidates:
        return None, f'свободные места в лагере «{camp_db.name}» только в комнатах на ремонте'

    bed_db = min(
        candidates,
        key=lambda b: (-rank[(department, b.room.building_id)], -state['room_shifts'][b.room_id][shift], b.code),
    )
    details = ['женский этаж'] if bed_db.room.is_female_floor else []
    details.append(f'{SHIFT_NAME[shift]} смена')
    if rank[(department, bed_db.room.building_id)]:
        details.append('корпус подразделения')
    return bed_db, f'{bed_db.room.building.code} эт. {bed_db.room.floor}: {", ".join(details)}'


def check_fixed_bed(state: dict, employee_db: Employee, shift: Shift):
    bed_db = state['bed_by_id'].get(employee_db.bed_id)
    if bed_db.room.status == RoomStatus.repair:
        return None, 'комната закреплённой кровати на ремонте'
    occupant = state['occupant'].get(bed_db.id)
    if occupant:
        if occupant['fixed_bed_id'] == bed_db.id:
            return None, 'закреплённая кровать занята сменщиком'
        return None, 'закреплённая кровать занята'
    if not shift_fits(state, bed_db, shift):
        return None, 'в комнате закреплённой кровати живёт другая смена'
    return bed_db, 'закреплённая кровать'


def validate_arrival(row: dict, camps: dict) -> dict:
    personnel_number = parse_personnel_number(row.get('personnel_number'))
    gender_text = normalize(row.get('gender')).lower()
    shift_text = normalize(row.get('shift')).lower()
    camp_name = normalize(row.get('camp'))
    if not gender_text:
        raise ValueError('не указан пол')
    if gender_text not in GENDERS:
        raise ValueError(f'неизвестный пол «{gender_text}»')
    if not shift_text:
        raise ValueError('не указана смена')
    if shift_text not in SHIFTS:
        raise ValueError(f'неизвестная смена «{shift_text}»')
    if not camp_name:
        raise ValueError('не указан лагерь')
    camp_db = camps.get(camp_name.lower())
    if camp_db is None:
        raise ValueError(f'неизвестный лагерь «{camp_name}»')
    try:
        check_in = parse_date(row.get('check_in'))
    except (TypeError, ValueError):
        raise ValueError('неверная дата заезда')
    try:
        check_out = parse_date(row['check_out']) if normalize(row.get('check_out')) else None
    except (TypeError, ValueError):
        raise ValueError('неверная дата выезда')
    return {
        'personnel_number': personnel_number,
        'full_name': normalize(row.get('full_name')),
        'gender': GENDERS[gender_text],
        'shift': SHIFTS[shift_text],
        'camp': camp_db,
        'department': normalize(row.get('department')),
        'position': normalize(row.get('position')) or None,
        'check_in': check_in,
        'check_out': check_out,
        'is_new_note': NEW_EMPLOYEE_NOTE in normalize(row.get('note')).lower(),
    }


def find_guest_bed(state: dict, guest_db: Guest):
    if guest_db.gender == Gender.female:
        candidates = [bed_db for bed_db in state['beds'] if bed_db.room.is_female_floor]
        empty_reason = 'нет женских мест для гостей'
    else:
        candidates = [
            bed_db for bed_db in state['beds'] if bed_db.room.building.for_guests and not bed_db.room.is_female_floor
        ]
        empty_reason = 'нет мест в гостевом корпусе'
    candidates = [
        bed_db
        for bed_db in candidates
        if bed_db.id not in state['occupant'] and bed_db.room.status == RoomStatus.active
    ]
    if not candidates:
        return None, empty_reason
    bed_db = candidates[0]
    place = 'женский этаж' if bed_db.room.is_female_floor else 'гостевой корпус'
    return bed_db, f'{bed_db.room.building.code} эт. {bed_db.room.floor}: {place}'


def free_summary(db: Session, state: dict | None = None) -> list[dict]:
    state = state or load_state(db)
    groups = {}
    for bed_db in state['beds']:
        building_db = bed_db.room.building
        key = (building_db.camp.name, building_db.code, bed_db.room.is_female_floor)
        group = groups.setdefault(
            key,
            {
                'camp': key[0],
                'building': key[1],
                'is_female_floor': key[2],
                'total': 0,
                'occupied': 0,
                'repair': 0,
                'free': 0,
                'free_day': 0,
                'free_night': 0,
            },
        )
        group['total'] += 1
        if bed_db.id in state['occupant']:
            group['occupied'] += 1
        elif bed_db.room.status == RoomStatus.repair:
            group['repair'] += 1
        else:
            group['free'] += 1
            group['free_day'] += shift_fits(state, bed_db, Shift.day)
            group['free_night'] += shift_fits(state, bed_db, Shift.night)
    return [groups[key] for key in sorted(groups)]


def add_issue(result: dict, kind: IssueKind, reason: str, personnel_number: str | None, full_name: str | None):
    result['issues'].append(
        {'personnel_number': personnel_number or None, 'full_name': full_name or None, 'kind': kind, 'reason': reason}
    )


def process_departures(db: Session, departures: list, vakhta_date: date, result: dict):
    seen = {}
    for number, row in departures:
        personnel_number = parse_personnel_number(row.get('personnel_number'))
        full_name = normalize(row.get('full_name'))
        if not personnel_number:
            add_issue(result, IssueKind.problem, f'выезд, строка {number}: не указан табельный номер', None, full_name)
            continue
        if personnel_number in seen:
            add_issue(
                result,
                IssueKind.duplicate,
                f'выезд: повтор табельного номера (строки {seen[personnel_number]} и {number})',
                personnel_number,
                full_name,
            )
            continue
        seen[personnel_number] = number
        stay_db = (
            db.query(Stay)
            .join(Employee, Stay.employee_id == Employee.id)
            .filter(Employee.personnel_number == personnel_number, Stay.status == StayStatus.active)
            .first()
        )
        if stay_db is None:
            add_issue(result, IssueKind.problem, 'выезд: сотрудник не заселён', personnel_number, full_name)
            continue
        try:
            check_out = parse_date(row.get('check_out'))
        except (TypeError, ValueError):
            check_out = vakhta_date
        stay_db.status = StayStatus.closed
        stay_db.check_out = check_out
        result['checked_out'] += 1

    guest_stays = (
        db.query(Stay)
        .join(Guest, Stay.guest_id == Guest.id)
        .filter(Stay.status == StayStatus.active, Guest.check_out <= vakhta_date)
        .all()
    )
    for stay_db in guest_stays:
        stay_db.status = StayStatus.closed
        stay_db.check_out = stay_db.guest.check_out
        result['checked_out'] += 1
    db.flush()


def process_arrivals(db: Session, arrivals: list, state: dict, batch_db: ImportBatch, result: dict):
    camps = {camp_db.name.lower(): camp_db for camp_db in db.query(Camp).all()}
    employees = {employee_db.personnel_number: employee_db for employee_db in db.query(Employee).all()}
    active_beds = {
        stay_db.employee_id: stay_db.bed.code
        for stay_db in db.query(Stay).filter(Stay.status == StayStatus.active, Stay.employee_id.isnot(None))
    }
    rank = department_rank(db)
    seen = {}
    for number, row in arrivals:
        personnel_number = parse_personnel_number(row.get('personnel_number'))
        full_name = normalize(row.get('full_name'))
        if personnel_number in seen:
            add_issue(
                result,
                IssueKind.duplicate,
                f'повтор табельного номера в списке (строки {seen[personnel_number]} и {number})',
                personnel_number,
                full_name,
            )
            continue
        try:
            if not personnel_number:
                raise ValueError('не указан табельный номер')
            seen[personnel_number] = number
            arrival = validate_arrival(row, camps)
            employee_db = employees.get(personnel_number)
            if employee_db is None and not arrival['full_name']:
                raise ValueError('новый сотрудник без ФИО')
        except ValueError as error:
            add_issue(result, IssueKind.problem, f'строка {number}: {error}', personnel_number, full_name)
            continue

        if employee_db is not None and employee_db.id in active_beds:
            add_issue(
                result,
                IssueKind.problem,
                f'уже заселён: {active_beds[employee_db.id]}',
                personnel_number,
                employee_db.full_name,
            )
            continue
        if employee_db is None:
            employee_db = Employee(
                personnel_number=personnel_number,
                full_name=arrival['full_name'],
                gender=arrival['gender'],
                department=arrival['department'],
                position=arrival['position'],
                camp_id=arrival['camp'].id,
                shift=arrival['shift'],
                is_new=True,
            )
            db.add(employee_db)
            db.flush()
            employees[personnel_number] = employee_db
        elif arrival['is_new_note'] and not employee_db.is_new:
            employee_db.is_new = True

        bed_db, fixed_note = None, None
        if not employee_db.is_new and employee_db.bed_id is not None:
            bed_db, fixed_note = check_fixed_bed(state, employee_db, arrival['shift'])
            reason = fixed_note
        if bed_db is None:
            bed_db, reason = find_bed(
                state, arrival['camp'], arrival['shift'], arrival['gender'], arrival['department'], rank
            )
            if fixed_note:
                reason = f'{fixed_note}; {reason}'
        if bed_db is None:
            add_issue(result, IssueKind.unassigned, reason, personnel_number, employee_db.full_name)
            continue

        db.add(
            Stay(
                employee_id=employee_db.id,
                bed_id=bed_db.id,
                batch_id=batch_db.id,
                check_in=arrival['check_in'],
                check_out=arrival['check_out'],
                status=StayStatus.active,
                reason=reason,
            )
        )
        occupy(state, bed_db, arrival['shift'], employee_db.bed_id)
        active_beds[employee_db.id] = bed_db.code
        result['checked_in'] += 1
        result['assigned'].append(
            {
                'personnel_number': personnel_number,
                'full_name': employee_db.full_name,
                'bed_code': bed_db.code,
                'reason': reason,
            }
        )
    db.flush()


def process_guests(db: Session, on_date: date, state: dict, batch_db: ImportBatch, result: dict):
    guests = (
        db.query(Guest)
        .filter(Guest.check_in <= on_date, Guest.check_out > on_date, ~Guest.stays.any())
        .order_by(Guest.check_in, Guest.code)
        .all()
    )
    for guest_db in guests:
        bed_db, reason = find_guest_bed(state, guest_db)
        if bed_db is None:
            add_issue(result, IssueKind.unassigned, f'гость: {reason}', guest_db.code, guest_db.full_name)
            continue
        db.add(
            Stay(
                guest_id=guest_db.id,
                bed_id=bed_db.id,
                batch_id=batch_db.id,
                check_in=max(guest_db.check_in, on_date),
                check_out=guest_db.check_out,
                status=StayStatus.active,
                reason=reason,
            )
        )
        occupy(state, bed_db, None)
        result['checked_in'] += 1
        result['assigned'].append(
            {
                'personnel_number': guest_db.code,
                'full_name': guest_db.full_name,
                'bed_code': bed_db.code,
                'reason': reason,
            }
        )
    db.flush()


def save_batch(db: Session, batch_db: ImportBatch, result: dict):
    counts = Counter(issue['kind'] for issue in result['issues'])
    batch_db.checked_out = result['checked_out']
    batch_db.checked_in = result['checked_in']
    batch_db.unassigned = counts[IssueKind.unassigned]
    batch_db.problems = counts[IssueKind.problem]
    batch_db.duplicates = counts[IssueKind.duplicate]
    batch_db.issues = [AllocationIssue(**issue) for issue in result['issues']]
    db.flush()


def run_allocation(
    db: Session,
    file_name: str,
    vakhta_date: date,
    dry_run: bool,
    current_user: UserProfile,
    arrivals: list,
    departures: list,
) -> dict:
    result = {'checked_out': 0, 'checked_in': 0, 'assigned': [], 'issues': [], 'free_before': free_summary(db)}
    batch_data = {'file_name': file_name, 'vakhta_date': vakhta_date, 'created_by_id': current_user.id}
    batch_db = ImportBatch(**batch_data, dry_run=dry_run)
    db.add(batch_db)
    db.flush()

    process_departures(db, departures, vakhta_date, result)
    state = load_state(db)
    process_arrivals(db, arrivals, state, batch_db, result)
    process_guests(db, vakhta_date, state, batch_db, result)
    result['free_after'] = free_summary(db, state)

    if dry_run:
        db.rollback()
        batch_db = ImportBatch(**batch_data, dry_run=True)
        db.add(batch_db)
    save_batch(db, batch_db, result)
    db.commit()
    db.refresh(batch_db)
    return {
        **result,
        'batch_id': batch_db.id,
        'file_name': file_name,
        'vakhta_date': vakhta_date,
        'dry_run': dry_run,
        'unassigned': batch_db.unassigned,
        'problems': batch_db.problems,
        'duplicates': batch_db.duplicates,
    }


def get_active_stay_or_404(stay_id: int, db: Session) -> Stay:
    stay_db = db.query(Stay).filter(Stay.id == stay_id, Stay.status == StayStatus.active).with_for_update().first()
    if not stay_db:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Заселение не найдено')
    return stay_db


def check_transfer(db: Session, stay_db: Stay, bed_db: Bed):
    room_db = bed_db.room
    building_db = room_db.building
    if bed_db.id == stay_db.bed_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Это текущее место')
    if room_db.status == RoomStatus.repair:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Комната на ремонте')
    busy = db.query(Stay.id).filter(Stay.bed_id == bed_db.id, Stay.status == StayStatus.active).first()
    if busy:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Койко-место занято')
    person = stay_db.employee or stay_db.guest
    if person.gender == Gender.female and not room_db.is_female_floor:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Женщин селят только на женский этаж')
    if person.gender == Gender.male and room_db.is_female_floor:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Женский этаж только для женщин')
    employee_db = stay_db.employee
    if employee_db is None:
        return
    if building_db.for_guests:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Гостевой корпус только для гостей')
    if building_db.camp_id != employee_db.camp_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Сотрудник живёт в лагере, где работает')
    if building_db.shift is not None and building_db.shift != employee_db.shift:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Корпус другой смены')
    other_shift = (
        db.query(Stay.id)
        .join(Employee, Stay.employee_id == Employee.id)
        .join(Bed, Stay.bed_id == Bed.id)
        .filter(
            Bed.room_id == room_db.id,
            Stay.status == StayStatus.active,
            Stay.id != stay_db.id,
            Employee.shift != employee_db.shift,
        )
        .first()
    )
    if other_shift:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='В комнате живёт другая смена')


@accommodation_router.post('/import', response_model=ImportResultSchema)
async def import_accommodation(
    file: UploadFile = File(...),
    dry_run: bool = False,
    vakhta_date: date | None = None,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    content = await file.read(MAX_UPLOAD_SIZE + 1)
    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail='Файл слишком большой')
    arrivals, departures = read_workbook(content)
    vakhta_date = vakhta_date or detect_vakhta_date(arrivals, departures)
    return run_allocation(db, file.filename or 'vakhta.xlsx', vakhta_date, dry_run, current_user, arrivals, departures)


@guest_router.post('/settle', response_model=ImportResultSchema)
async def settle_guest(
    on_date: date,
    dry_run: bool = False,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    return run_allocation(db, 'гости_брони', on_date, dry_run, current_user, [], [])


@accommodation_router.get('/list', response_model=List[StayListSchema])
async def list_accommodation(
    camp_id: int | None = None,
    building: str | None = None,
    personnel_number: str | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=600),
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    query = (
        db.query(Stay)
        .join(Bed, Stay.bed_id == Bed.id)
        .join(Room, Bed.room_id == Room.id)
        .join(Building, Room.building_id == Building.id)
        .filter(Stay.status == StayStatus.active)
    )
    if camp_id is not None:
        query = query.filter(Building.camp_id == camp_id)
    if building:
        query = query.filter(Building.code.ilike(building.strip()))
    if personnel_number:
        query = query.join(Employee, Stay.employee_id == Employee.id).filter(
            Employee.personnel_number == personnel_number.strip()
        )
    return query.order_by(Bed.code).offset(skip).limit(limit).all()


@accommodation_router.get('/free', response_model=List[FreeBedSummarySchema])
async def free_accommodation(
    camp_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    summary = free_summary(db)
    if camp_id is not None:
        camp_db = db.query(Camp).filter(Camp.id == camp_id).first()
        if not camp_db:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Лагерь не найден')
        summary = [group for group in summary if group['camp'] == camp_db.name]
    return summary


@accommodation_router.get('/my', response_model=StayDetailSchema)
async def my_accommodation(
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.worker)),
):
    employee_db = get_current_employee(current_user)
    stay_db = db.query(Stay).filter(Stay.employee_id == employee_db.id, Stay.status == StayStatus.active).first()
    if not stay_db:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Вы сейчас не заселены')
    return stay_db


@accommodation_router.post('/transfer/{stay_id}', response_model=StayDetailSchema)
async def transfer_accommodation(
    stay_id: int,
    stay_data: StayTransferSchema,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    stay_db = get_active_stay_or_404(stay_id, db)
    bed_db = db.query(Bed).filter(Bed.id == stay_data.bed_id).with_for_update().first()
    if not bed_db:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Койко-место не найдено')
    check_transfer(db, stay_db, bed_db)

    stay_db.bed_id = bed_db.id
    stay_db.reason = f'перенос комендантом на {bed_db.code}'
    db.commit()
    db.refresh(stay_db)
    return stay_db


@accommodation_router.get('/batch/list', response_model=List[ImportBatchListSchema])
async def list_import_batch(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    return db.query(ImportBatch).order_by(ImportBatch.id.desc()).offset(skip).limit(limit).all()


@accommodation_router.get('/issue/list', response_model=List[AllocationIssueListSchema])
async def list_allocation_issue(
    batch_id: int,
    kind: IssueKind | None = None,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    query = db.query(AllocationIssue).filter(AllocationIssue.batch_id == batch_id)
    if kind is not None:
        query = query.filter(AllocationIssue.kind == kind)
    return query.order_by(AllocationIssue.id).all()


@guest_router.get('/list', response_model=List[GuestListSchema])
async def list_guest(
    on_date: date | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.commandant)),
):
    query = db.query(Guest)
    if on_date is not None:
        query = query.filter(Guest.check_in <= on_date, Guest.check_out > on_date)
    return query.order_by(Guest.check_in, Guest.code).offset(skip).limit(limit).all()
