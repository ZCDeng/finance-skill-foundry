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
        from .deps import Principal, Session
        obj = json.loads(raw)
        account = obj["user"]
        account["var"] = Path(account["var"])
        account["organizations"] = tuple(account["organizations"])
        return Session(Principal(**account), obj["csrf"], obj["expires"])

    def pop(self, sid, default=None):
        if self.backend is None:
            return self.local.pop(sid, default)
        if sid:
            self.backend.delete(self._key(sid))

    def revoke(self, root, member):
        if self.backend is None:
            for key, item in list(self.local.items()):
                if item.user.var == root and item.user.id == member:
                    self.local.pop(key, None)
            return
        for key in self.backend.scan_iter(match=self.prefix + "*", count=100):
            raw = self.backend.get(key)
            if raw:
                user = json.loads(raw)["user"]
                if user["var"] == str(root) and user["id"] == member:
                    self.backend.delete(key)
