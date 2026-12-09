from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from mysite.admin.setup import setup_admin
from mysite.api import accommodation, auth, sport

altyn_app = FastAPI(title='Altyn Servis', description='Управление вахтовыми лагерями')
altyn_app.add_middleware(
    CORSMiddleware,
    allow_origins=['http://localhost:3000'],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)

altyn_app.include_router(auth.auth_router)
altyn_app.include_router(accommodation.accommodation_router)
altyn_app.include_router(accommodation.guest_router)
altyn_app.include_router(sport.sport_router)
altyn_app.include_router(sport.sport_booking_router)

setup_admin(altyn_app)


@altyn_app.get('/health', response_model=dict)
async def health():
    return {'status': 'ok'}
