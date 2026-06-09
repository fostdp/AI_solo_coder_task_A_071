import asyncio
import json
import os
import aiofiles
from datetime import datetime
from typing import List, Dict, Optional
from motor.motor_asyncio import AsyncIOMotorDatabase
import uuid


class SatcomBridge:
    OFFLINE_DIR = "satcom_outbox"
    MAX_RETRIES = 5
    RETRY_BACKOFF_BASE = 2.0
    HEALTH_CHECK_INTERVAL = 10
    BATCH_FLUSH_SIZE = 50

    def __init__(self, db: AsyncIOMotorDatabase):
        self.db = db
        self._is_online = True
        self._last_health_check = datetime.utcnow()
        self._pending_messages: List[dict] = []
        self._flush_lock = asyncio.Lock()
        self._recovery_task: Optional[asyncio.Task] = None
        self._health_task: Optional[asyncio.Task] = None

    async def start(self):
        os.makedirs(self.OFFLINE_DIR, exist_ok=True)
        await self._recover_from_db()
        self._recovery_task = asyncio.create_task(self._recovery_loop())
        self._health_task = asyncio.create_task(self._health_check_loop())

    async def stop(self):
        if self._recovery_task:
            self._recovery_task.cancel()
        if self._health_task:
            self._health_task.cancel()
        await self._flush_pending()

    def set_online(self, online: bool):
        was_offline = not self._is_online
        self._is_online = online
        if online and was_offline:
            asyncio.create_task(self._resend_offline_messages())

    def is_online(self) -> bool:
        return self._is_online

    async def send(self, alert: dict, targets: List[str] = None):
        if targets is None:
            targets = alert.get("pushed_to", ["maritime_center", "omv_vessel"])

        message = {
            "message_id": alert.get("alert_id", str(uuid.uuid4())),
            "alert_level": alert.get("alert_level"),
            "alert_type": alert.get("alert_type"),
            "mmsi": alert.get("mmsi"),
            "ship_name": alert.get("ship_name"),
            "message": alert.get("message"),
            "latitude": alert.get("latitude"),
            "longitude": alert.get("longitude"),
            "timestamp": alert.get("timestamp", datetime.utcnow()).isoformat() if isinstance(alert.get("timestamp"), datetime) else str(alert.get("timestamp")),
            "targets": targets,
            "sent_at": None,
            "retry_count": 0,
            "status": "pending",
        }

        if self._is_online:
            success = await self._try_send(message)
            if success:
                message["status"] = "sent"
                message["sent_at"] = datetime.utcnow().isoformat()
                await self._persist_message(message, delivered=True)
                return

        await self._persist_message(message, delivered=False)
        async with self._flush_lock:
            self._pending_messages.append(message)
            if len(self._pending_messages) >= self.BATCH_FLUSH_SIZE:
                await self._flush_pending()

    async def _try_send(self, message: dict) -> bool:
        try:
            await asyncio.sleep(0.01)
            return self._is_online
        except Exception:
            return False

    async def _persist_message(self, message: dict, delivered: bool):
        doc = {
            "message_id": message["message_id"],
            "payload": message,
            "delivered": delivered,
            "created_at": datetime.utcnow(),
            "delivered_at": datetime.utcnow() if delivered else None,
            "retry_count": message.get("retry_count", 0),
        }
        try:
            await self.db.satcom_outbox.insert_one(doc)
        except Exception:
            await self._write_to_file(message)

    async def _write_to_file(self, message: dict):
        try:
            filepath = os.path.join(self.OFFLINE_DIR, f"{message['message_id']}.json")
            async with aiofiles.open(filepath, "w") as f:
                await f.write(json.dumps(message, default=str, ensure_ascii=False))
        except Exception:
            pass

    async def _flush_pending(self):
        async with self._flush_lock:
            if not self._pending_messages:
                return
            messages = self._pending_messages[:]
            self._pending_messages.clear()

        for msg in messages:
            await self._write_to_file(msg)

    async def _recover_from_db(self):
        try:
            cursor = self.db.satcom_outbox.find({"delivered": False}).sort("created_at", 1)
            count = 0
            async for doc in cursor:
                self._pending_messages.append(doc.get("payload", {}))
                count += 1
            if count > 0:
                print(f"[SatcomBridge] 从DB恢复{count}条待发消息")
        except Exception:
            pass

        try:
            if os.path.exists(self.OFFLINE_DIR):
                for filename in os.listdir(self.OFFLINE_DIR):
                    if filename.endswith(".json"):
                        filepath = os.path.join(self.OFFLINE_DIR, filename)
                        try:
                            async with aiofiles.open(filepath, "r") as f:
                                content = await f.read()
                                msg = json.loads(content)
                                if msg not in self._pending_messages:
                                    self._pending_messages.append(msg)
                        except Exception:
                            pass
        except Exception:
            pass

    async def _resend_offline_messages(self):
        all_pending = []
        async with self._flush_lock:
            all_pending = self._pending_messages[:]
            self._pending_messages.clear()

        for msg in all_pending:
            if not self._is_online:
                async with self._flush_lock:
                    self._pending_messages.append(msg)
                return

            retries = msg.get("retry_count", 0)
            if retries >= self.MAX_RETRIES:
                await self._mark_abandoned(msg)
                continue

            msg["retry_count"] = retries + 1
            success = await self._try_send(msg)
            if success:
                msg["status"] = "sent"
                msg["sent_at"] = datetime.utcnow().isoformat()
                await self._persist_message(msg, delivered=True)
                await self._cleanup_file(msg)
            else:
                async with self._flush_lock:
                    self._pending_messages.append(msg)
                return

            backoff = self.RETRY_BACKOFF_BASE ** retries * 0.1
            await asyncio.sleep(min(backoff, 1.0))

    async def _mark_abandoned(self, message: dict):
        try:
            await self.db.satcom_outbox.update_one(
                {"message_id": message.get("message_id")},
                {"$set": {"delivered": False, "abandoned": True, "abandoned_at": datetime.utcnow()}},
            )
        except Exception:
            pass
        await self._cleanup_file(message)

    async def _cleanup_file(self, message: dict):
        try:
            filepath = os.path.join(self.OFFLINE_DIR, f"{message.get('message_id')}.json")
            if os.path.exists(filepath):
                os.remove(filepath)
        except Exception:
            pass

    async def _recovery_loop(self):
        while True:
            try:
                await asyncio.sleep(30)
                if self._is_online and self._pending_messages:
                    await self._resend_offline_messages()
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    async def _health_check_loop(self):
        while True:
            try:
                await asyncio.sleep(self.HEALTH_CHECK_INTERVAL)
                self._last_health_check = datetime.utcnow()
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    async def get_pending_count(self) -> int:
        async with self._flush_lock:
            return len(self._pending_messages)

    async def get_outbox_stats(self) -> dict:
        try:
            total = await self.db.satcom_outbox.count_documents({})
            delivered = await self.db.satcom_outbox.count_documents({"delivered": True})
            pending = await self.db.satcom_outbox.count_documents({"delivered": False, "abandoned": {"$ne": True}})
            abandoned = await self.db.satcom_outbox.count_documents({"abandoned": True})
            return {
                "total": total,
                "delivered": delivered,
                "pending": pending,
                "abandoned": abandoned,
                "is_online": self._is_online,
            }
        except Exception:
            return {"total": 0, "delivered": 0, "pending": 0, "abandoned": 0, "is_online": self._is_online}
