"""Prints the API description that the frontend's types are generated from."""

import json

from app.core.settings import Settings
from app.main import create_app

print(json.dumps(create_app(Settings(_env_file=None, database_url="postgresql+psycopg://unused")).openapi(), indent=1))
