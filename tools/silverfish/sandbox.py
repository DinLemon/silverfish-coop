"""Host two concurrent stock maps with individually transferable characters."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from getpass import getpass
import json
import os
from pathlib import Path
import shutil
import uuid

from . import direct_ip, native_host_save, runtime
from .campaign import AuthenticationError, CampaignError, CharacterError, LeaseError
from .control import select_run, submit
from .travel import CROSSROADS, OBSERVATORY


ZONES = {"observatory": OBSERVATORY, "crossroads": CROSSROADS}
PORTS = {"observatory": 7777, "crossroads": 7778}


@dataclass
class Zone:
    controller: object

    @property
    def store(self):
        return self.controller.store

    @property
    def profile(self):
        return self.controller.native_profile


def refused(reason):
    return {"accepted": False, "reason": reason}


class Sandbox:
    def __init__(self, work):
        self.work = work
        self.path = work / "sandbox-zones.json"
        self.locations = runtime.read_json(self.path) if self.path.exists() else {}
        self.zones = {}
        self.lock = asyncio.Lock()

    def attach(self, area, controller):
        if area not in ZONES or not controller.native_profile:
            raise ValueError("A sandbox zone needs a native save profile.")
        self.zones[area] = Zone(controller)

    def detach(self, area):
        self.zones.pop(area, None)

    async def assign(self, guest, character, zone, sequence=0):
        locations = dict(self.locations)
        locations[guest] = {"character": character, "zone": zone, "sequence": sequence}
        await asyncio.to_thread(runtime.write_json, self.path, locations)
        self.locations = locations

    async def admit(self, zone, request, admit):
        async with self.lock:
            guest = request["guest_id"]
            location = self.locations.get(guest)
            if location and location["zone"] != zone:
                return refused("sandbox_character_in_other_zone")
            if request.get("catalog") is True:
                return admit(request)
            character = request["character_id"]
            if location and location["character"] != character:
                return refused("sandbox_character_mismatch")
            if not location:
                try:
                    names = self.zones[zone].store.list_characters(guest, request["credential"])
                except CampaignError:
                    return refused("guest_unavailable")
                if not any(row["character_id"] == character for row in names):
                    return refused("guest_unavailable")
                await self.assign(guest, character, zone)
            return admit(request)

    async def transfer(self, destination, request):
        sequence = request.get("sequence")
        if (set(request) != {"direct", "source", "guest_id", "credential", "character_id", "sequence"}
                or type(sequence) is not int or not 1 <= sequence < 2**53
                or any(type(value) is not str for name, value in request.items() if name != "sequence")
                or request["source"] not in ZONES or destination == request["source"]):
            return refused("sandbox_invalid_route")
        source = request["source"]
        guest, credential, character = (request[key] for key in ("guest_id", "credential", "character_id"))
        async with self.lock:
            location = self.locations.get(guest)
            if not location or location["character"] != character:
                return refused("guest_unavailable")
            if not all(label in self.zones for label in (source, destination)):
                return refused("sandbox_zone_unavailable")
            origin, target = self.zones[source], self.zones[destination]
            last = location.get("sequence", 0)
            if location["zone"] == destination and sequence == last:
                try:
                    target.store.list_characters(guest, credential)
                except CampaignError:
                    return refused("guest_unavailable")
                return {"accepted": True, "game_access": False}
            if location["zone"] != source or sequence != last + 1:
                return refused("sandbox_invalid_route")
            try:
                await asyncio.to_thread(self.copy_character, origin, target, guest, credential, character)
                await self.assign(guest, character, destination, sequence)
            except LeaseError:
                return refused("sandbox_source_busy")
            except (AuthenticationError, CharacterError):
                return refused("guest_unavailable")
            except (OSError, CampaignError, ValueError):
                return refused("sandbox_save_unavailable")
            return {"accepted": True, "game_access": False}

    @staticmethod
    def copy_character(source, target, guest, credential, character):
        identity, record = source.store.export_zone_character(guest, credential, character)
        saved = native_host_save.guest_record(source.profile, record["state"].get("native_guest_save"), character)
        original = native_host_save.slot_path(source.profile, saved["slot"])
        destination = native_host_save.slot_path(target.profile, saved["slot"])
        def prepare():
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                temporary = destination.with_suffix(f".{uuid.uuid4().hex}.tmp")
                try:
                    with original.open("rb") as source, temporary.open("xb") as output:
                        shutil.copyfileobj(source, output)
                        output.flush()
                        os.fsync(output.fileno())
                    temporary.replace(destination)
                finally:
                    temporary.unlink(missing_ok=True)
            native_host_save.verify_record(target.profile, saved)

        target.store.import_zone_character(guest, character, identity, record, prepare=prepare)


async def serve(work, bind, ports, password, fixtures=False):
    from .service import host_game

    router = Sandbox(work)
    async with asyncio.TaskGroup() as tasks:
        for label, area in ZONES.items():
            directory = select_run(work, "campaigns", "sandbox-" + label)
            tasks.create_task(host_game(
                work, directory, bind, ports[label], True, native_events=True,
                native_guest=True, native_zones=True, native_zone_walls=True,
                expanded_zones=True, fixtures=fixtures,
                start_zone=area, max_guests=2, direct_password=password, sandbox=(router, label),
            ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--observatory-port", type=int, default=PORTS["observatory"])
    parser.add_argument("--crossroads-port", type=int, default=PORTS["crossroads"])
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve")
    server.add_argument("--bind", default="127.0.0.1")
    server.add_argument("--password", action="store_true", help="prompt for a session password")
    server.add_argument("--fixtures", action="store_true", help=argparse.SUPPRESS)
    join = commands.add_parser("play")
    join.add_argument("--profile", required=True)
    join.add_argument("--host", default="127.0.0.1")
    join.add_argument("--zone", choices=ZONES, default="observatory")
    join.add_argument("--name", required=True)
    join.add_argument("--headless", action="store_true")
    join.add_argument("--password", action="store_true", help="prompt for a session password")
    travel = commands.add_parser("travel")
    travel.add_argument("--profile", required=True)
    travel.add_argument("zone", choices=ZONES)
    stop = commands.add_parser("stop")
    args = parser.parse_args()
    ports = {"observatory": args.observatory_port, "crossroads": args.crossroads_port}
    if len(set(ports.values())) != len(ZONES) or any(not 1 <= port <= 65535 for port in ports.values()):
        parser.error("Choose two distinct UDP ports from 1 to 65535.")
    work = args.work.resolve(strict=True)
    try:
        if args.command == "serve":
            if args.bind not in {"127.0.0.1", "::1"} and (not args.password or args.fixtures):
                parser.error("Non-loopback hosting requires a password and disables test fixtures.")
            password = getpass("Sandbox password: ") if args.password else ""
            if args.password and not password:
                parser.error("Enter a sandbox password.")
            asyncio.run(serve(work, args.bind, ports, password, args.fixtures))
        elif args.command == "play":
            from .sandbox_client import play
            password = getpass("Sandbox password: ") if args.password else ""
            asyncio.run(play(work, args.profile, args.host, ports, args.zone, args.name, args.headless, password))
        elif args.command == "travel":
            from .sandbox_client import change_zone
            print(json.dumps(asyncio.run(change_zone(work, args.profile, args.zone))))
        else:
            async def shutdown():
                for label in ZONES:
                    directory = select_run(work, "campaigns", "sandbox-" + label)
                    result = await submit(directory / "run", "stop")
                    print(json.dumps(result))
            asyncio.run(shutdown())
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
