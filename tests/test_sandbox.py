"""Independent-zone character ownership and durable transfer regression tests."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import uuid

from tools.silverfish import native_host_save
from tools.silverfish.campaign import CampaignStore
from tools.silverfish.sandbox import Sandbox, ZONES


class SandboxTransferTest(unittest.IsolatedAsyncioTestCase):
    async def test_transfer_authenticates_fences_leases_and_rejects_stale_replay(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            sandbox = Sandbox(root)
            guest = str(uuid.uuid4())
            credential = "a" * 43
            source_profile, target_profile = root / "source-user", root / "target-user"
            with CampaignStore(root / "source") as source, CampaignStore(root / "target") as target:
                source.register_direct_guest(guest, credential)
                character = source.create_character(guest, credential, "Scout")["character_id"]
                generation = native_host_save.new_slot()
                path = native_host_save.slot_path(source_profile, generation)
                path.parent.mkdir(parents=True)
                path.write_bytes(b"GVAS-test-generation")
                record = native_host_save.record(source_profile, generation, ZONES["observatory"])
                state = {"native_guest_save": dict(record, character_id=character), "health": 173}
                sandbox.attach("observatory", SimpleNamespace(store=source, native_profile=source_profile))
                sandbox.attach("crossroads", SimpleNamespace(store=target, native_profile=target_profile))
                await sandbox.assign(guest, character, "observatory")

                active = source.activate(guest, credential, character)
                source.save_character(active["lease_id"], state)
                request = {
                    "direct": "sandbox-transfer", "source": "observatory", "sequence": 1,
                    "guest_id": guest, "credential": credential, "character_id": character,
                }
                denied = await sandbox.transfer("crossroads", dict(request, credential="b" * 43))
                self.assertEqual(denied["reason"], "guest_unavailable")
                blocked = await sandbox.transfer("crossroads", request)
                self.assertEqual(blocked["reason"], "sandbox_source_busy")
                source.release(active["lease_id"])
                self.assertTrue((await sandbox.transfer("crossroads", request))["accepted"])
                self.assertEqual(target.list_characters(guest, credential)[0]["state"], state)
                native_host_save.verify_record(target_profile, record)
                self.assertTrue((await sandbox.transfer("crossroads", request))["accepted"])

                new_router = Sandbox(root)
                new_router.attach("observatory", SimpleNamespace(store=source, native_profile=source_profile))
                new_router.attach("crossroads", SimpleNamespace(store=target, native_profile=target_profile))
                wrong_zone = await new_router.admit("observatory", request, lambda _: self.fail("Admitted at the source"))
                self.assertEqual(wrong_zone["reason"], "sandbox_character_in_other_zone")
                reverse = dict(request, source="crossroads", sequence=2)
                self.assertTrue((await new_router.transfer("observatory", reverse))["accepted"])
                self.assertEqual((await new_router.transfer("crossroads", request))["reason"], "sandbox_invalid_route")


if __name__ == "__main__":
    unittest.main()
