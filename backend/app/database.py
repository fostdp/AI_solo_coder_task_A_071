from motor.motor_asyncio import AsyncIOMotorClient
import asyncio
from datetime import datetime

MONGO_URI = "mongodb://localhost:27017"
DB_NAME = "windfarm_warning"

client = AsyncIOMotorClient(MONGO_URI, serverSelectionTimeoutMS=3000, connectTimeoutMS=3000)
db = client[DB_NAME]


def get_db():
    return db


async def ping():
    try:
        await asyncio.wait_for(client.admin.command("ping"), timeout=5.0)
        return True
    except Exception:
        return False
