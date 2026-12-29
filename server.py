"""Tiny in-memory room server for the Two of Us photo booth prototype."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from threading import RLock
import json
import os
import secrets
import string
import time
import uuid
import base64
import re

ROOMS = {}
LOCK = RLock()
COLORS = {"yellow": "#ffdc50", "blue": "#1714c7"}
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ"
FRAME_ROWS = {"two": 2, "three": 3, "four": 4}


def make_code():
    return "".join(secrets.choice(string.digits) for _ in range(3)) + "".join(secrets.choice(ALPHABET) for _ in range(3))


def public_room(room):
    players = []
    for seat in (1, 2):
        player = room["players"].get(seat)
        if player:
            players.append({"id": player["id"], "seat": seat, "name": player["name"], "color": player["color"], "ready": player["ready"], "cursor": player["cursor"], "frame": player["frame"], "photoCount": len(player["photos"]), "photoVersions": player["photoVersions"], "liked": player.get("liked", False)})
    return {"code": room["code"], "phase": room["phase"], "frame": room["frame"], "players": players, "decorations": room.get("decorations", {})}


class Handler(SimpleHTTPRequestHandler):
    def _json(self, data, status=200):
        payload = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _body(self):
        size = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(size) or b"{}")

    def _image(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/")
        body = self._body()
        with LOCK:
            if path == "/api/rooms":
                code = make_code()
                while code in ROOMS:
                    code = make_code()
                player = {"id": uuid.uuid4().hex, "name": "", "color": None, "ready": False, "cursor": None, "frame": None, "photos": [], "photoVersions": [], "liked": False}
                room = {"code": code, "players": {1: player}, "phase": "waiting", "frame": None, "decorations": {}, "updated": time.time()}
                ROOMS[code] = room
                return self._json({"playerId": player["id"], "seat": 1, "room": public_room(room)}, 201)

            parts = path.split("/")
            if len(parts) < 4 or parts[1] != "api" or parts[2] != "rooms":
                return self._json({"error": "Not found"}, 404)
            code, action = parts[3].upper(), parts[4] if len(parts) > 4 else ""
            room = ROOMS.get(code)
            if not room:
                return self._json({"error": "Room not found. Check the code and try again."}, 404)
            room["updated"] = time.time()

            if action == "join":
                if room["phase"] == "left":
                    return self._json({"error": "This room has been closed."}, 410)
                if room["players"].get(2):
                    return self._json({"error": "This room already has two people."}, 409)
                player = {"id": uuid.uuid4().hex, "name": "", "color": None, "ready": False, "cursor": None, "frame": None, "photos": [], "photoVersions": [], "liked": False}
                room["players"][2] = player
                return self._json({"playerId": player["id"], "seat": 2, "room": public_room(room)}, 201)

            player = next((p for p in room["players"].values() if p["id"] == body.get("playerId")), None)
            if not player:
                return self._json({"error": "Player session not found."}, 403)

            if action == "profile":
                name = str(body.get("name", "")).strip()[:18]
                color = body.get("color")
                if color is not None and color not in COLORS:
                    return self._json({"error": "Choose one of the available colors."}, 400)
                other = room["players"].get(1 if room["players"].get(1) is not player else 2)
                if color and other and other["color"] == color:
                    return self._json({"error": "That color has already been picked."}, 409)
                player["name"], player["color"] = name, color
                return self._json({"room": public_room(room)})

            if action == "ready":
                if not player["name"] or not player["color"]:
                    return self._json({"error": "Add your name and choose an available color first."}, 400)
                player["ready"] = True
                if all(room["players"].get(seat) and room["players"][seat]["ready"] for seat in (1, 2)):
                    room["phase"] = "frames"
                return self._json({"room": public_room(room)})

            if action == "choice":
                if room["phase"] not in ("frames", "booth"):
                    return self._json({"error": "Both players need to be ready first."}, 409)
                frame = body.get("frame")
                if frame not in ("four", "two", "three"):
                    return self._json({"error": "Choose one of the photo strips."}, 400)
                player["frame"] = frame
                first, second = room["players"].get(1), room["players"].get(2)
                if first and second and first["frame"] and first["frame"] == second["frame"]:
                    room["frame"] = frame
                    room["phase"] = "booth"
                else:
                    room["phase"] = "frames"
                return self._json({"room": public_room(room)})

            if action == "photo":
                if room["phase"] != "booth" or room["frame"] not in FRAME_ROWS:
                    return self._json({"error": "The photo booth is not ready yet."}, 409)
                try:
                    index = int(body.get("index", -1))
                    data_url = str(body.get("dataUrl", ""))
                    match = re.fullmatch(r"data:image/jpeg;base64,([A-Za-z0-9+/=]+)", data_url)
                    if not match:
                        raise ValueError
                    image = base64.b64decode(match.group(1), validate=True)
                    if len(image) > 1_500_000:
                        return self._json({"error": "That photo is too large. Try again."}, 413)
                except (TypeError, ValueError):
                    return self._json({"error": "Could not read that photo. Please try again."}, 400)
                expected = FRAME_ROWS[room["frame"]]
                if index != len(player["photos"]) or index >= expected:
                    return self._json({"error": "That photo slot is not ready yet."}, 409)
                player["photos"].append(image)
                player["photoVersions"].append(int(time.time() * 1000))
                return self._json({"room": public_room(room)})

            if action == "retake":
                if room["phase"] != "booth" or room["frame"] not in FRAME_ROWS:
                    return self._json({"error": "The photo booth is not ready yet."}, 409)
                needed = FRAME_ROWS[room["frame"]]
                if any(len(room["players"][seat]["photos"]) != needed for seat in (1, 2)):
                    return self._json({"error": "Retake unlocks after both photo strips are complete."}, 409)
                for participant in room["players"].values():
                    participant["photos"].clear()
                    participant["photoVersions"].clear()
                    participant["liked"] = False
                room["decorations"] = {}
                return self._json({"room": public_room(room)})

            if action == "like":
                if room["phase"] != "booth" or room["frame"] not in FRAME_ROWS:
                    return self._json({"error": "Photo review is not ready yet."}, 409)
                needed = FRAME_ROWS[room["frame"]]
                if any(not room["players"].get(seat) or len(room["players"][seat]["photos"]) != needed for seat in (1, 2)):
                    return self._json({"error": "Both photo strips need to be complete before review."}, 409)
                player["liked"] = True
                if all(room["players"][seat]["liked"] for seat in (1, 2)):
                    room["phase"] = "decorate"
                return self._json({"room": public_room(room)})

            if action == "decorate":
                if room["phase"] != "decorate" or room["frame"] not in FRAME_ROWS:
                    return self._json({"error": "Finish photo review before decorating."}, 409)
                try:
                    cell = int(body.get("cell", -1))
                    sticker = str(body.get("sticker", ""))
                except (TypeError, ValueError):
                    return self._json({"error": "Choose a sticker and a photo."}, 400)
                allowed = {"♥", "♡", "✿", "✦", "☻", "★"}
                if not 0 <= cell < FRAME_ROWS[room["frame"]] * 2 or sticker not in allowed:
                    return self._json({"error": "Choose a sticker and a photo."}, 400)
                room.setdefault("decorations", {})[str(cell)] = sticker
                return self._json({"room": public_room(room)})

            if action == "leave":
                room["phase"] = "left"
                room["ended_by"] = next(seat for seat, candidate in room["players"].items() if candidate is player)
                return self._json({"room": public_room(room)})

            if action == "cursor":
                try:
                    x = min(1, max(0, float(body.get("x", 0))))
                    y = min(1, max(0, float(body.get("y", 0))))
                    player["cursor"] = {"x": x, "y": y, "at": time.time()}
                except (TypeError, ValueError):
                    return self._json({"error": "Invalid cursor position."}, 400)
                return self._json({"ok": True})

        return self._json({"error": "Unknown action."}, 404)

    def do_GET(self):
        parsed = urlparse(self.path)
        parts = parsed.path.rstrip("/").split("/")
        if len(parts) == 7 and parts[1:3] == ["api", "rooms"] and parts[4] == "photo":
            code, seat, index = parts[3].upper(), int(parts[5]), int(parts[6])
            with LOCK:
                room = ROOMS.get(code)
                player = room["players"].get(seat) if room else None
                if player and 0 <= index < len(player["photos"]):
                    return self._image(player["photos"][index])
            return self._json({"error": "Photo not found."}, 404)
        if len(parts) == 4 and parts[1:3] == ["api", "rooms"]:
            code = parts[3].upper()
            with LOCK:
                room = ROOMS.get(code)
                if not room:
                    return self._json({"error": "Room not found."}, 404)
                room["updated"] = time.time()
                return self._json({"room": public_room(room)})
        return super().do_GET()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"Two of Us is running on port {port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
