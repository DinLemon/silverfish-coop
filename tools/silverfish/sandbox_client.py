"""Client commands for the two-zone sandbox."""

import asyncio
from hashlib import sha256
import json

from . import direct_ip, link, runtime
from .control import select_run, submit
from .service import PROTOCOL, _character_catalog, join_game, validate_invite


def checked(result):
    if result.get("ok") is not True:
        raise RuntimeError(result.get("error", "The sandbox command failed."))
    return result


async def transfer(host, port, connection, source, character, sequence):
    request = {
        "direct": "sandbox-transfer", "source": source, "character_id": character, "sequence": sequence,
        "guest_id": connection.details["guest_id"], "credential": connection.details["credential"],
    }
    try:
        async with asyncio.timeout(45):
            while True:
                reply = await link.direct_request(
                    host, port, request, certificate=connection.details["certificate"],
                )
                if reply.get("accepted") is True:
                    return
                if reply.get("reason") != "sandbox_source_busy":
                    raise RuntimeError(reply.get("reason", "The destination refused the character."))
                await asyncio.sleep(0.5)
    except (TimeoutError, link.LinkError):
        raise RuntimeError("The server did not confirm the transfer. Restart the same profile to retry.") from None


async def play(work, profile, host, ports, start, name, headless, password=""):
    directory = select_run(work, "clients", profile)
    build = runtime.staged_build(work)
    location_file = directory / "sandbox-location.json"
    previous = runtime.read_json(location_file) if location_file.exists() else {}
    if previous:
        start = previous["zone"]
        if previous["host"] != host or previous["ports"] != ports:
            raise ValueError("Use a different profile for another sandbox server.")
        character = previous["character"]
    else:
        character = None

    async def connect(zone, fingerprint=None):
        return await direct_ip.connect(
            directory, host, ports[zone], password, build, PROTOCOL,
            verified_fingerprint=fingerprint, sandbox=True,
        )

    current = start
    sequence = previous.get("sequence", 0)
    destination = previous.get("destination")
    connection = await connect(current)
    if character is None:
        invite = validate_invite(connection.session(), build, catalog=True)
        catalog = checked(await _character_catalog(invite, None, None))
        characters = catalog["characters"]
        if not characters:
            created = checked(await _character_catalog(invite, name, None))
            character = created["character"]["character_id"]
        else:
            character = characters[0]["character_id"]
    fingerprint = sha256(connection.details["certificate"].encode("utf-8")).hexdigest()

    def save_location():
        runtime.write_json(location_file, {
            "host": host, "ports": ports, "zone": current, "character": character,
            "sequence": sequence, "destination": destination,
        })

    while True:
        if destination is None:
            save_location()
            destination = await join_game(work, directory, connection, headless, character, sandbox=True)
            if destination is None:
                return
            save_location()
        await transfer(host, ports[destination], connection, current, character, sequence + 1)
        current = destination
        sequence += 1
        destination = None
        save_location()
        connection = await connect(current, fingerprint)
        print(json.dumps({"zone": current, "character_id": character}), flush=True)


async def change_zone(work, profile, destination):
    directory = select_run(work, "clients", profile)
    return checked(await submit(directory / "run", "sandbox-travel", target=destination))
