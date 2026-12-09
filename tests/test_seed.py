from mysite.db.models import Bed, Building, Employee, Room, RoomStatus, SportFacility, SportSession, Stay, UserProfile
from mysite.seed import seed_data


def test_seed_real_data_and_idempotent(db):
    seed_data(db)
    seed_data(db)
    db.commit()

    working_beds = db.query(Bed).join(Room).filter(Room.status == RoomStatus.active).count()
    assert working_beds == 596
    assert db.query(Employee).count() == 1018
    assert db.query(Stay).count() == 511
    assert db.query(SportFacility).count() == 4
    assert db.query(SportSession).count() == 50
    assert db.query(UserProfile).count() == 1020
    buildings = {building_db.code: building_db for building_db in db.query(Building)}
    assert buildings['П4'].for_guests is True
    assert buildings['Л1'].shift == 'day' and buildings['Л2'].shift == 'night'
    assert buildings['П1'].shift is None
    female_beds = db.query(Bed).join(Room).filter(Room.is_female_floor.is_(True)).count()
    assert female_beds == 40
