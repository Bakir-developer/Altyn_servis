from sqladmin import ModelView

from mysite.db.models import (
    AllocationIssue,
    Bed,
    Building,
    Camp,
    Employee,
    Guest,
    ImportBatch,
    Room,
    SportBooking,
    SportFacility,
    SportSession,
    Stay,
    UserProfile,
)


class UserProfileView(ModelView, model=UserProfile):
    column_list = [UserProfile.id, UserProfile.username, UserProfile.full_name, UserProfile.role, UserProfile.is_active]
    column_details_exclude_list = [UserProfile.password]
    form_columns = [UserProfile.full_name, UserProfile.role, UserProfile.is_active]
    column_searchable_list = [UserProfile.username, UserProfile.full_name]
    can_create = False
    can_delete = False


class CampView(ModelView, model=Camp):
    column_list = [Camp.id, Camp.name]
    can_delete = False


class BuildingView(ModelView, model=Building):
    column_list = [Building.id, Building.code, Building.camp, Building.shift, Building.for_guests]
    can_delete = False


class RoomView(ModelView, model=Room):
    column_list = [Room.id, Room.code, Room.building, Room.floor, Room.capacity, Room.is_female_floor, Room.status]
    form_columns = [Room.status, Room.is_female_floor]
    column_searchable_list = [Room.code]
    can_create = False
    can_delete = False


class BedView(ModelView, model=Bed):
    column_list = [Bed.id, Bed.code, Bed.room]
    column_searchable_list = [Bed.code]
    can_delete = False


class EmployeeView(ModelView, model=Employee):
    column_list = [
        Employee.id,
        Employee.personnel_number,
        Employee.full_name,
        Employee.gender,
        Employee.department,
        Employee.camp,
        Employee.shift,
        Employee.bed,
        Employee.is_new,
    ]
    column_searchable_list = [Employee.personnel_number, Employee.full_name]
    can_delete = False


class GuestView(ModelView, model=Guest):
    column_list = [
        Guest.id,
        Guest.code,
        Guest.full_name,
        Guest.gender,
        Guest.organization,
        Guest.check_in,
        Guest.check_out,
    ]
    column_searchable_list = [Guest.code, Guest.full_name]


class StayView(ModelView, model=Stay):
    column_list = [
        Stay.id,
        Stay.bed,
        Stay.employee,
        Stay.guest,
        Stay.check_in,
        Stay.check_out,
        Stay.status,
        Stay.reason,
    ]
    can_create = False
    can_edit = False
    can_delete = False


class ImportBatchView(ModelView, model=ImportBatch):
    column_list = [
        ImportBatch.id,
        ImportBatch.file_name,
        ImportBatch.vakhta_date,
        ImportBatch.dry_run,
        ImportBatch.checked_out,
        ImportBatch.checked_in,
        ImportBatch.unassigned,
        ImportBatch.problems,
        ImportBatch.duplicates,
        ImportBatch.created_at,
    ]
    can_create = False
    can_edit = False


class AllocationIssueView(ModelView, model=AllocationIssue):
    column_list = [
        AllocationIssue.id,
        AllocationIssue.batch_id,
        AllocationIssue.personnel_number,
        AllocationIssue.full_name,
        AllocationIssue.kind,
        AllocationIssue.reason,
    ]
    can_create = False
    can_edit = False


class SportFacilityView(ModelView, model=SportFacility):
    column_list = [SportFacility.id, SportFacility.name, SportFacility.camp, SportFacility.capacity]


class SportSessionView(ModelView, model=SportSession):
    column_list = [
        SportSession.id,
        SportSession.facility,
        SportSession.weekday,
        SportSession.start_time,
        SportSession.end_time,
        SportSession.session_type,
    ]


class SportBookingView(ModelView, model=SportBooking):
    column_list = [
        SportBooking.id,
        SportBooking.session_id,
        SportBooking.booking_date,
        SportBooking.employee,
        SportBooking.attended,
    ]
    can_create = False
