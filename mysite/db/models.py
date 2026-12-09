from datetime import date, datetime, time
from enum import Enum as PyEnum
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class UserRole(str, PyEnum):
    commandant = 'commandant'
    worker = 'worker'
    instructor = 'instructor'


class Gender(str, PyEnum):
    male = 'male'
    female = 'female'


class Shift(str, PyEnum):
    day = 'day'
    night = 'night'


class RoomStatus(str, PyEnum):
    active = 'active'
    repair = 'repair'


class StayStatus(str, PyEnum):
    active = 'active'
    closed = 'closed'


class IssueKind(str, PyEnum):
    unassigned = 'unassigned'
    problem = 'problem'
    duplicate = 'duplicate'


class UserProfile(Base):
    __tablename__ = 'user_profile'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    full_name: Mapped[str] = mapped_column(String(150))
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.worker)
    password: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text('true'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    employee_id: Mapped[Optional[int]] = mapped_column(ForeignKey('employee.id'), unique=True, nullable=True)

    refresh_tokens: Mapped[List['RefreshToken']] = relationship(
        'RefreshToken', back_populates='user', cascade='all, delete-orphan'
    )
    employee: Mapped[Optional['Employee']] = relationship('Employee', back_populates='user')
    import_batches: Mapped[List['ImportBatch']] = relationship('ImportBatch', back_populates='created_by')

    def __str__(self):
        return self.username


class RefreshToken(Base):
    __tablename__ = 'refresh_token'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('user_profile.id', ondelete='CASCADE'))
    token: Mapped[str] = mapped_column(String, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped['UserProfile'] = relationship('UserProfile', back_populates='refresh_tokens')


class Camp(Base):
    __tablename__ = 'camp'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)

    buildings: Mapped[List['Building']] = relationship('Building', back_populates='camp')
    employees: Mapped[List['Employee']] = relationship('Employee', back_populates='camp')
    sport_facilities: Mapped[List['SportFacility']] = relationship('SportFacility', back_populates='camp')

    def __str__(self):
        return self.name


class Building(Base):
    __tablename__ = 'building'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    camp_id: Mapped[int] = mapped_column(ForeignKey('camp.id'))
    shift: Mapped[Optional[Shift]] = mapped_column(Enum(Shift), nullable=True)
    for_guests: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))

    camp: Mapped['Camp'] = relationship('Camp', back_populates='buildings')
    rooms: Mapped[List['Room']] = relationship('Room', back_populates='building')

    def __str__(self):
        return self.code


class Room(Base):
    __tablename__ = 'room'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    building_id: Mapped[int] = mapped_column(ForeignKey('building.id'))
    floor: Mapped[int] = mapped_column(Integer)
    capacity: Mapped[int] = mapped_column(Integer)
    is_female_floor: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    status: Mapped[RoomStatus] = mapped_column(Enum(RoomStatus), default=RoomStatus.active)

    building: Mapped['Building'] = relationship('Building', back_populates='rooms')
    beds: Mapped[List['Bed']] = relationship('Bed', back_populates='room')

    def __str__(self):
        return self.code


class Bed(Base):
    __tablename__ = 'bed'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    room_id: Mapped[int] = mapped_column(ForeignKey('room.id'))

    room: Mapped['Room'] = relationship('Room', back_populates='beds')
    employees: Mapped[List['Employee']] = relationship('Employee', back_populates='bed')
    stays: Mapped[List['Stay']] = relationship('Stay', back_populates='bed')

    def __str__(self):
        return self.code


class Employee(Base):
    __tablename__ = 'employee'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    personnel_number: Mapped[str] = mapped_column(String(20), unique=True)
    full_name: Mapped[str] = mapped_column(String(150))
    gender: Mapped[Gender] = mapped_column(Enum(Gender))
    department: Mapped[str] = mapped_column(String(150))
    position: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    camp_id: Mapped[int] = mapped_column(ForeignKey('camp.id'))
    shift: Mapped[Shift] = mapped_column(Enum(Shift))
    bed_id: Mapped[Optional[int]] = mapped_column(ForeignKey('bed.id'), nullable=True)
    is_new: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))

    camp: Mapped['Camp'] = relationship('Camp', back_populates='employees')
    bed: Mapped[Optional['Bed']] = relationship('Bed', back_populates='employees')
    user: Mapped[Optional['UserProfile']] = relationship('UserProfile', back_populates='employee')
    stays: Mapped[List['Stay']] = relationship('Stay', back_populates='employee')
    sport_bookings: Mapped[List['SportBooking']] = relationship('SportBooking', back_populates='employee')

    def __str__(self):
        return f'{self.personnel_number} {self.full_name}'


class Guest(Base):
    __tablename__ = 'guest'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    full_name: Mapped[str] = mapped_column(String(150))
    gender: Mapped[Gender] = mapped_column(Enum(Gender))
    organization: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    purpose: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    check_in: Mapped[date] = mapped_column(Date)
    check_out: Mapped[date] = mapped_column(Date)

    stays: Mapped[List['Stay']] = relationship('Stay', back_populates='guest')

    def __str__(self):
        return f'{self.code} {self.full_name}'


class ImportBatch(Base):
    __tablename__ = 'import_batch'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    file_name: Mapped[str] = mapped_column(String(255))
    vakhta_date: Mapped[date] = mapped_column(Date)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    checked_out: Mapped[int] = mapped_column(Integer, default=0)
    checked_in: Mapped[int] = mapped_column(Integer, default=0)
    unassigned: Mapped[int] = mapped_column(Integer, default=0)
    problems: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey('user_profile.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    created_by: Mapped[Optional['UserProfile']] = relationship('UserProfile', back_populates='import_batches')
    issues: Mapped[List['AllocationIssue']] = relationship(
        'AllocationIssue', back_populates='batch', cascade='all, delete-orphan'
    )
    stays: Mapped[List['Stay']] = relationship('Stay', back_populates='batch')


class Stay(Base):
    __tablename__ = 'stay'
    __table_args__ = (
        CheckConstraint('(employee_id IS NULL) <> (guest_id IS NULL)', name='ck_stay_employee_or_guest'),
        Index('uq_stay_active_bed', 'bed_id', unique=True, postgresql_where=text("status = 'active'")),
        Index('uq_stay_active_employee', 'employee_id', unique=True, postgresql_where=text("status = 'active'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    employee_id: Mapped[Optional[int]] = mapped_column(ForeignKey('employee.id'), nullable=True)
    guest_id: Mapped[Optional[int]] = mapped_column(ForeignKey('guest.id'), nullable=True)
    bed_id: Mapped[int] = mapped_column(ForeignKey('bed.id'))
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey('import_batch.id'), nullable=True)
    check_in: Mapped[date] = mapped_column(Date)
    check_out: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[StayStatus] = mapped_column(Enum(StayStatus), default=StayStatus.active)
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    employee: Mapped[Optional['Employee']] = relationship('Employee', back_populates='stays')
    guest: Mapped[Optional['Guest']] = relationship('Guest', back_populates='stays')
    bed: Mapped['Bed'] = relationship('Bed', back_populates='stays')
    batch: Mapped[Optional['ImportBatch']] = relationship('ImportBatch', back_populates='stays')


class AllocationIssue(Base):
    __tablename__ = 'allocation_issue'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey('import_batch.id', ondelete='CASCADE'))
    personnel_number: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    kind: Mapped[IssueKind] = mapped_column(Enum(IssueKind))
    reason: Mapped[str] = mapped_column(String(255))

    batch: Mapped['ImportBatch'] = relationship('ImportBatch', back_populates='issues')


class SportFacility(Base):
    __tablename__ = 'sport_facility'
    __table_args__ = (UniqueConstraint('name', 'camp_id', name='uq_sport_facility_name_camp'),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100))
    camp_id: Mapped[int] = mapped_column(ForeignKey('camp.id'))
    capacity: Mapped[int] = mapped_column(Integer)
    instructor_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)

    camp: Mapped['Camp'] = relationship('Camp', back_populates='sport_facilities')
    sessions: Mapped[List['SportSession']] = relationship('SportSession', back_populates='facility')

    def __str__(self):
        return f'{self.name} ({self.camp})'


class SportSession(Base):
    __tablename__ = 'sport_session'
    __table_args__ = (CheckConstraint('weekday BETWEEN 0 AND 6', name='ck_sport_session_weekday'),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey('sport_facility.id'))
    weekday: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    session_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    facility: Mapped['SportFacility'] = relationship('SportFacility', back_populates='sessions')
    bookings: Mapped[List['SportBooking']] = relationship('SportBooking', back_populates='session')


class SportBooking(Base):
    __tablename__ = 'sport_booking'
    __table_args__ = (
        UniqueConstraint('session_id', 'booking_date', 'employee_id', name='uq_sport_booking_session_date_employee'),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(ForeignKey('sport_session.id'))
    booking_date: Mapped[date] = mapped_column(Date)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employee.id'))
    attended: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text('false'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    session: Mapped['SportSession'] = relationship('SportSession', back_populates='bookings')
    employee: Mapped['Employee'] = relationship('Employee', back_populates='sport_bookings')
