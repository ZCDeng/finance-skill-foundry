"""Short-lived browser sessions shared by API replicas when Redis is configured."""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
import math
import os
from pathlib import Path
import time


class Sessions:
    def __init__(self, root):
        self.local = {}
        self.prefix = "foundry:login:" + hashlib.sha256(str(root).encode()).hexdigest() + ":"
        self.backend = None
        if url := os.getenv("FOUNDRY_REDIS_URL"):
            from redis import Redis
            self.backend = Redis.from_url(url, decode_responses=True, socket_connect_timeout=3)

    def _key(self, sid):
        return self.prefix + hashlib.sha256(sid.encode()).hexdigest()

    def __setitem__(self, sid, item):
        if self.backend is None:
            self.local = {k: v for k, v in self.local.items() if v.expires > time.time()}
            self.local[sid] = item
            return
        self.backend.set(self._key(sid), json.dumps(asdict(item), default=str),
                         ex=max(1, math.ceil(item.expires - time.time())))

    def __contains__(self, sid):
        value = self.get(sid)
        return value is not None and value.expires > time.time()

    def get(self, sid):
        if not sid:
            return None
        if self.backend is None:
            return self.local.get(sid)
        raw = self.backend.get(self._key(sid))
        if not raw:
            return None
        return self._decode(raw)

    @staticmethod
    def _decode(raw):
        from .deps import Principal, Session
        obj = json.loads(raw)
        account = obj.pop("user")
        account["var"] = Path(account["var"])
        account["organizations"] = tuple(account["organizations"])
        account["roles"] = tuple(account.get("roles", (account["role"],)))
        return Session(Principal(**account), **obj)

    def pop(self, sid, default=None):
        if self.backend is None:
            return self.local.pop(sid, default)
        if sid:
            self.backend.delete(self._key(sid))

    def devices(self, root, member):
        if self.backend is None:
            entries = list(self.local.items())
        else:
            entries = ((key, self._decode(raw)) for key in self.backend.scan_iter(match=self.prefix + "*", count=100)
                       if (raw := self.backend.get(key)))
        for key, item in entries:
            if item.user.var == root and item.user.id == member and item.expires > time.time():
                yield key, item

    def device_id(self, key):
        return (key if self.backend is not None else self._key(key))[-64:]

    def revoke(self, root, member, *, keep=None, device=None):
        removed = 0
        for key, item in self.devices(root, member):
            if item.csrf == keep or (device and device != self.device_id(key)):
                continue
            if self.backend is None:
                self.local.pop(key, None)
            else:
                self.backend.delete(key)
            removed += 1
        return removed
