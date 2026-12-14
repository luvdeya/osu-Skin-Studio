import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

from audiofx import convert_ogg_to_wav


class OggDecodeTests(unittest.TestCase):
    def test_vorbis_is_decoded_to_pcm_wav(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "sample.ogg"
            decoded = Path(directory) / "decoded.wav"
            samples = np.sin(np.linspace(0, 4 * np.pi, 12000, dtype=np.float32)) * 0.5
            sf.write(source, samples, 24000, format="OGG", subtype="VORBIS")

            self.assertTrue(convert_ogg_to_wav(source, decoded))
            with wave.open(str(decoded), "rb") as audio:
                self.assertEqual(audio.getframerate(), 24000)
                self.assertEqual(audio.getnchannels(), 1)
                self.assertEqual(audio.getsampwidth(), 2)
                self.assertGreater(audio.getnframes(), 10000)


if __name__ == "__main__":
    unittest.main()
