import base64
import unittest

from services.script_reference_audio_service import (
    MAX_REFERENCE_AUDIO_BYTES,
    decode_reference_audio,
    normalize_reference_audio,
)


def data_url(mime, raw):
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


class ScriptReferenceAudioServiceTests(unittest.TestCase):
    def test_accepts_supported_audio_signatures(self):
        fixtures = (
            ("audio/mpeg", b"ID3\x04\x00\x00\x00\x00\x00\x00", "mp3"),
            ("audio/wav", b"RIFF\x10\x00\x00\x00WAVEfmt ", "wav"),
            ("audio/mp4", b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00", "m4a"),
            ("audio/aac", b"\xff\xf1\x50\x80\x00\x1f\xfc", "aac"),
        )
        for mime, raw, expected_extension in fixtures:
            with self.subTest(mime=mime):
                decoded, extension, _ = decode_reference_audio(
                    data_url(mime, raw)
                )
                self.assertEqual(decoded, raw)
                self.assertEqual(extension, expected_extension)

    def test_normalizes_purpose_and_size(self):
        raw = b"ID3\x04\x00\x00\x00\x00\x00\x00"
        result = normalize_reference_audio({
            "name": "老板语气.mp3",
            "purpose": "voice_style",
            "data_url": data_url("audio/mpeg", raw),
        })
        self.assertEqual(result["name"], "老板语气.mp3")
        self.assertEqual(result["purpose"], "voice_style")
        self.assertEqual(result["size_bytes"], len(raw))

    def test_rejects_unsupported_mismatch_and_oversize(self):
        with self.assertRaisesRegex(ValueError, "仅支持"):
            decode_reference_audio(data_url("audio/ogg", b"OggS"))
        with self.assertRaisesRegex(ValueError, "不一致"):
            decode_reference_audio(data_url("audio/mpeg", b"not mp3"))
        oversized = b"ID3" + b"0" * 20
        with self.assertRaisesRegex(ValueError, "不能超过"):
            decode_reference_audio(
                data_url("audio/mpeg", oversized),
                max_bytes=len(oversized) - 1,
            )
        self.assertEqual(MAX_REFERENCE_AUDIO_BYTES, 15 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
