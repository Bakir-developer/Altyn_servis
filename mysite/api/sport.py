from datetime import date, datetime, timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from mysite.api.dependencies import get_current_employee, get_current_user, require_role
from mysite.config import CAMP_TIMEZONE
from mysite.db.database import get_db
from mysite.db.models import SportBooking, SportFacility, SportSession, UserProfile, UserRole
from mysite.db.schema import (
    SportBookingAttendSchema,
    SportBookingCreateSchema,
    SportBookingListSchema,
    SportFacilityListSchema,
    SportScheduleSchema,
)

sport_router = APIRouter(prefix='/sport', tags=['Sport'])
sport_booking_router = APIRouter(prefix='/sport-booking', tags=['SportBooking'])


def camp_today() -> date:
    return datetime.now(CAMP_TIMEZONE).date()


def visible_camp_id(current_user: UserProfile, camp_id: int | None) -> int | None:
    if current_user.role == UserRole.worker:
        return get_current_employee(current_user).camp_id
    return camp_id


def booked_counts(db: Session, session_ids: list[int], date_from: date, date_to: date) -> dict:
    rows = (
        db.query(SportBooking.session_id, SportBooking.booking_date, func.count(SportBooking.id))
        .filter(
            SportBooking.session_id.in_(session_ids),
            SportBooking.booking_date >= date_from,
            SportBooking.booking_date <= date_to,
        )
        .group_by(SportBooking.session_id, SportBooking.booking_date)
        .all()
    )
    return {(session_id, booking_date): count for session_id, booking_date, count in rows}


@sport_router.get('/facility/list', response_model=List[SportFacilityListSchema])
async def list_sport_facility(
    camp_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(get_current_user),
):
    query = db.query(SportFacility)
    camp_id = visible_camp_id(current_user, camp_id)
    if camp_id is not None:
        query = query.filter(SportFacility.camp_id == camp_id)
    return query.order_by(SportFacility.id).all()


@sport_router.get('/schedule', response_model=List[SportScheduleSchema])
async def schedule_sport(
    date_from: date | None = None,
    days: int = Query(7, ge=1, le=14),
    camp_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(get_current_user),
):
    date_from = date_from or camp_today()
    date_to = date_from + timedelta(days=days - 1)
    query = db.query(SportSession).join(SportFacility).options(joinedload(SportSession.facility))
    camp_id = visible_camp_id(current_user, camp_id)
    if camp_id is not None:
        query = query.filter(SportFacility.camp_id == camp_id)
    sessions = query.all()
    counts = booked_counts(db, [session_db.id for session_db in sessions], date_from, date_to)
    my_bookings = set()
    if current_user.role == UserRole.worker:
        my_bookings = set(
            db.query(SportBooking.session_id, SportBooking.booking_date)
            .filter(
                SportBooking.employee_id == current_user.employee_id,
                SportBooking.booking_date >= date_from,
                SportBooking.booking_date <= date_to,
            )
            .all()
        )

    schedule = []
    for offset in range(days):
        session_date = date_from + timedelta(days=offset)
        for session_db in sessions:
            if session_db.weekday != session_date.weekday():
                continue
            booked = counts.get((session_db.id, session_date), 0)
            schedule.append(
                {
                    'session_id': session_db.id,
                    'facility_id': session_db.facility_id,
                    'facility_name': session_db.facility.name,
                    'camp_id': session_db.facility.camp_id,
                    'session_date': session_date,
                    'weekday': session_db.weekday,
                    'start_time': session_db.start_time,
                    'end_time': session_db.end_time,
                    'session_type': session_db.session_type,
                    'capacity': session_db.facility.capacity,
                    'booked': booked,
                    'is_full': booked >= session_db.facility.capacity,
                    'is_booked': (session_db.id, session_date) in my_bookings,
                }
            )
    return sorted(schedule, key=lambda item: (item['session_date'], item['start_time'], item['facility_id']))


@sport_booking_router.post('/create', response_model=SportBookingListSchema)
async def create_sport_booking(
    sport_booking_data: SportBookingCreateSchema,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.worker)),
):
    employee_db = get_current_employee(current_user)
    session_db = (
        db.query(SportSession).filter(SportSession.id == sport_booking_data.session_id).with_for_update().first()
    )
    if not session_db or session_db.facility.camp_id != employee_db.camp_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Занятие не найдено')
    if sport_booking_data.booking_date < camp_today():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Нельзя записаться на прошедшую дату')
    if sport_booking_data.booking_date.weekday() != session_db.weekday:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='В этот день занятия нет')

    exists = (
        db.query(SportBooking.id)
        .filter(
            SportBooking.session_id == session_db.id,
            SportBooking.booking_date == sport_booking_data.booking_date,
            SportBooking.employee_id == employee_db.id,
        )
        .first()
    )
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Вы уже записаны на это занятие')
    booked = (
        db.query(func.count(SportBooking.id))
        .filter(
            SportBooking.session_id == session_db.id,
            SportBooking.booking_date == sport_booking_data.booking_date,
        )
        .scalar()
    )
    if booked >= session_db.facility.capacity:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Свободных мест нет')

    sport_booking_db = SportBooking(**sport_booking_data.model_dump(), employee_id=employee_db.id)
    db.add(sport_booking_db)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Вы уже записаны на это занятие')
    db.refresh(sport_booking_db)
    return sport_booking_db


@sport_booking_router.get('/list', response_model=List[SportBookingListSchema])
async def list_sport_booking(
    session_id: int | None = None,
    booking_date: date | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(get_current_user),
):
    query = db.query(SportBooking)
    if current_user.role == UserRole.worker:
        query = query.filter(SportBooking.employee_id == get_current_employee(current_user).id)
    if session_id is not None:
        query = query.filter(SportBooking.session_id == session_id)
    if booking_date is not None:
        query = query.filter(SportBooking.booking_date == booking_date)
    return query.order_by(SportBooking.booking_date, SportBooking.id).offset(skip).limit(limit).all()


@sport_booking_router.delete('/delete/{sport_booking_id}', response_model=dict)
async def delete_sport_booking(
    sport_booking_id: int,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.worker)),
):
    employee_db = get_current_employee(current_user)
    sport_booking_db = (
        db.query(SportBooking)
        .filter(SportBooking.id == sport_booking_id, SportBooking.employee_id == employee_db.id)
        .first()
    )
    if not sport_booking_db:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Запись не найдена')
    if sport_booking_db.booking_date < camp_today():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Прошедшую запись отменить нельзя')

    db.delete(sport_booking_db)
    db.commit()
    return {'message': 'Запись отменена'}


@sport_booking_router.post('/attend/{sport_booking_id}', response_model=SportBookingListSchema)
async def attend_sport_booking(
    sport_booking_id: int,
    sport_booking_data: SportBookingAttendSchema,
    db: Session = Depends(get_db),
    current_user: UserProfile = Depends(require_role(UserRole.instructor)),
):
    sport_booking_db = db.query(SportBooking).filter(SportBooking.id == sport_booking_id).first()
    if not sport_booking_db:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Запись не найдена')
    if sport_booking_db.booking_date > camp_today():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Занятие ещё не прошло')

    sport_booking_db.attended = sport_booking_data.attended
    db.commit()
    db.refresh(sport_booking_db)
    return sport_booking_db
