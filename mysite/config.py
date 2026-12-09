import os
from datetime import timedelta, timezone

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv('DATABASE_URL')

SECRET_KEY = os.getenv('SECRET_KEY')
ALGORITHM = os.getenv('ALGORITHM', 'HS256')
ACCESS_EXPIRE_TOKEN = int(os.getenv('ACCESS_EXPIRE_TOKEN', 15))
REFRESH_EXPIRE_TOKEN = int(os.getenv('REFRESH_EXPIRE_TOKEN', 7))

COMMANDANT_USERNAME = os.getenv('COMMANDANT_USERNAME', 'commandant')
COMMANDANT_PASSWORD = os.getenv('COMMANDANT_PASSWORD')
INSTRUCTOR_USERNAME = os.getenv('INSTRUCTOR_USERNAME', 'instructor')
INSTRUCTOR_PASSWORD = os.getenv('INSTRUCTOR_PASSWORD')
WORKER_PASSWORD = os.getenv('WORKER_PASSWORD')

DATA_DIR = os.getenv('DATA_DIR', 'data')
CAMP_TIMEZONE = timezone(timedelta(hours=int(os.getenv('CAMP_UTC_OFFSET', 6))))
MAX_UPLOAD_SIZE = int(os.getenv('MAX_UPLOAD_SIZE', 5 * 1024 * 1024))
