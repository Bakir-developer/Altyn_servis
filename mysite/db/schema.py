from datetime import date, datetime, time

from pydantic import BaseModel, ConfigDict, Field

from .models import Gender, IssueKind, RoomStatus, Shift, StayStatus, UserRole


class LoginSchema(BaseModel):
    username: str = Field(max_length=50)
    password: str = Field(max_length=128)


class RefreshTokenSchema(BaseModel):
    refresh_token: str


class TokenSchema(BaseModel):
    access_token: str
    refresh_token: str
    user_id: int
    role: UserRole
    type: str = 'bearer'


class UserProfileDetailSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: UserRole
    employee_id: int | None = None


class BuildingShortSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    shift: Shift | None = None
    for_guests: bool


class RoomShortSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    floor: int
    capacity: int
    is_female_floor: bool
    status: RoomStatus
    building: BuildingShortSchema


class BedShortSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str


class BedDetailSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    room: RoomShortSchema


class EmployeeShortSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    personnel_number: str
    full_name: str
    gender: Gender
    shift: Shift


class EmployeeListSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    personnel_number: str
    full_name: str
    gender: Gender
    department: str
    position: str | None = None
    camp_id: int
    shift: Shift
    bed: BedShortSchema | None = None
    is_new: bool


class GuestListSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    full_name: str
    gender: Gender
    organization: str | None = None
    purpose: str | None = None
    check_in: date
    check_out: date


class GuestShortSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    full_name: str
    gender: Gender


class StayListSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bed: BedShortSchema
    employee: EmployeeShortSchema | None = None
    guest: GuestShortSchema | None = None
    check_in: date
    check_out: date | None = None
    status: StayStatus
    reason: str | None = None


class StayDetailSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bed: BedDetailSchema
    employee: EmployeeShortSchema | None = None
    guest: GuestShortSchema | None = None
    check_in: date
    check_out: date | None = None
    status: StayStatus
    reason: str | None = None


class StayTransferSchema(BaseModel):
    bed_id: int


class FreeBedSummarySchema(BaseModel):
    camp: str
    building: str
    is_female_floor: bool
    total: int
    occupied: int
    repair: int
    free: int
    free_day: int
    free_night: int


class AssignmentSchema(BaseModel):
    personnel_number: str
    full_name: str
    bed_code: str
    reason: str


class AllocationIssueListSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    personnel_number: str | None = None
    full_name: str | None = None
    kind: IssueKind
    reason: str


class ImportBatchListSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    vakhta_date: date
    dry_run: bool
    checked_out: int
    checked_in: int
    unassigned: int
    problems: int
    duplicates: int
    created_at: datetime


class ImportResultSchema(BaseModel):
    batch_id: int
    file_name: str
    vakhta_date: date
    dry_run: bool
    checked_out: int
    checked_in: int
    unassigned: int
    problems: int
    duplicates: int
    assigned: list[AssignmentSchema]
    issues: list[AllocationIssueListSchema]
    free_before: list[FreeBedSummarySchema]
    free_after: list[FreeBedSummarySchema]


class SportFacilityListSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    camp_id: int
    capacity: int
    instructor_name: str | None = None


class SportScheduleSchema(BaseModel):
    session_id: int
    facility_id: int
    facility_name: str
    camp_id: int
    session_date: date
    weekday: int
    start_time: time
    end_time: time
    session_type: str | None = None
    capacity: int
    booked: int
    is_full: bool
    is_booked: bool


class SportBookingCreateSchema(BaseModel):
    session_id: int
    booking_date: date


class SportBookingAttendSchema(BaseModel):
    attended: bool


class SportBookingListSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    booking_date: date
    employee: EmployeeShortSchema
    attended: bool
    created_at: datetime
