from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.sie_client import SIEGateway


class VoiceTranscriptionTests(unittest.TestCase):
    def test_configured_openai_transcription_returns_transcript_and_confidence(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "text": "Maggi 12 pack",
                    "language": "english",
                    "segments": [{"text": "Maggi 12 pack", "avg_logprob": -0.5}],
                }

        with tempfile.TemporaryDirectory() as temp_dir:
            audio_path = Path(temp_dir) / "audio.wav"
            audio_path.write_bytes(b"audio")
            with (
                patch("app.sie_client.settings.OPENAI_API_KEY", "local-test-key"),
                patch(
                    "app.sie_client.settings.OPENAI_TRANSCRIPTION_MODEL",
                    "whisper-1",
                ),
                patch("app.sie_client.httpx.post", return_value=FakeResponse()) as post,
            ):
                result = SIEGateway(api_key="").transcribe(str(audio_path))

        self.assertEqual(result.data["transcript"], "Maggi 12 pack")
        self.assertAlmostEqual(result.data["segments"][0]["confidence"], 0.6065, places=3)
        self.assertFalse(result.mock)
        self.assertEqual(result.model, "whisper-1")
        self.assertIn("/audio/transcriptions", post.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
