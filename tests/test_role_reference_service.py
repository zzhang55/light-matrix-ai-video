import base64
import unittest

from services.role_reference_service import (
    normalize_role_reference_drafts,
    role_specs_for_dialogue,
)


def wav_data_url():
    raw = b"RIFF" + (b"\x00" * 4) + b"WAVE" + (b"\x00" * 24)
    return "data:audio/wav;base64," + base64.b64encode(raw).decode()


class RoleReferenceServiceTests(unittest.TestCase):
    def test_voice_over_is_a_staff_role_and_customer_stays_separate(self):
        specs = role_specs_for_dialogue([
            {
                "segment_id": "hook",
                "speaker_role": "画外音",
                "visibility": "voice_over",
            },
            {
                "segment_id": "reply",
                "speaker_role": "顾客",
                "visibility": "on_screen",
            },
        ])
        self.assertEqual([item["role_id"] for item in specs], ["staff", "customer"])
        self.assertFalse(specs[0]["visible_on_screen"])
        self.assertTrue(specs[1]["visible_on_screen"])

    def test_staff_stays_primary_when_customer_speaks_first(self):
        specs = role_specs_for_dialogue([
            {
                "segment_id": "question",
                "speaker_role": "顾客",
                "visibility": "off_screen",
            },
            {
                "segment_id": "answer",
                "speaker_role": "店员",
                "visibility": "on_screen",
            },
        ])
        self.assertEqual([item["role_id"] for item in specs], ["staff", "customer"])

    def test_audio_and_person_are_bound_to_one_role(self):
        specs = role_specs_for_dialogue([
            {
                "segment_id": "hook",
                "speaker_role": "店员",
                "visibility": "on_screen",
            },
            {
                "segment_id": "reply",
                "speaker_role": "顾客",
                "visibility": "on_screen",
            },
        ])
        result = normalize_role_reference_drafts({
            "roles": [
                {
                    "role_id": "staff",
                    "person_asset_id": 11,
                    "voice_reference": {
                        "name": "staff.wav",
                        "purpose": "voice_style",
                        "data_url": wav_data_url(),
                        "consent_confirmed": True,
                    },
                },
                {"role_id": "customer"},
            ],
        }, role_specs=specs, allowed_person_asset_ids=[11])
        staff, customer = result["roles"]
        self.assertEqual(staff["person_asset_id"], 11)
        self.assertEqual(staff["voice_mode"], "reference")
        self.assertEqual(staff["voice_reference"]["mime_type"], "audio/wav")
        self.assertEqual(customer["person_mode"], "generated")
        self.assertEqual(customer["voice_mode"], "generated")

    def test_same_face_cannot_be_used_for_two_roles(self):
        specs = role_specs_for_dialogue([
            {"segment_id": "a", "speaker_role": "店员"},
            {"segment_id": "b", "speaker_role": "顾客"},
        ])
        with self.assertRaisesRegex(ValueError, "同一张人物照"):
            normalize_role_reference_drafts({
                "roles": [
                    {"role_id": "staff", "person_asset_id": 11},
                    {"role_id": "customer", "person_asset_id": 11},
                ],
            }, role_specs=specs, allowed_person_asset_ids=[11])

    def test_raw_voice_requires_explicit_consent(self):
        specs = role_specs_for_dialogue([
            {"segment_id": "hook", "speaker_role": "店长"},
        ])
        with self.assertRaisesRegex(ValueError, "声音本人"):
            normalize_role_reference_drafts({
                "roles": [{
                    "role_id": "staff",
                    "voice_reference": {
                        "name": "staff.wav",
                        "purpose": "voice_style",
                        "data_url": wav_data_url(),
                    },
                }],
            }, role_specs=specs, allowed_person_asset_ids=[])


if __name__ == "__main__":
    unittest.main()
