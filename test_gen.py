"""Simple test tone generator for the audio scorer.

Creates a sine wave WAV file suitable for quick testing.
"""
import argparse
from pathlib import Path
import numpy as np
import soundfile as sf


def generate_tone(path, freq=440.0, duration=2.0, sr=22050, amplitude=0.5):
    t = np.linspace(0, duration, int(sr * duration), endpoint=False)
    y = amplitude * np.sin(2 * np.pi * freq * t)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), y, sr)
    return str(path)


def main():
    parser = argparse.ArgumentParser(description="Generate a test sine tone WAV file")
    parser.add_argument("out", help="Output WAV file path")
    parser.add_argument("--freq", type=float, default=440.0, help="Frequency in Hz")
    parser.add_argument("--duration", type=float, default=2.0, help="Duration in seconds")
    parser.add_argument("--sr", type=int, default=22050, help="Sample rate")
    parser.add_argument("--amp", type=float, default=0.5, help="Amplitude (0..1)")
    args = parser.parse_args()
    p = generate_tone(args.out, freq=args.freq, duration=args.duration, sr=args.sr, amplitude=args.amp)
    print(f"Wrote: {p}")


if __name__ == '__main__':
    main()
import numpy as np
import soundfile as sf

def make_tone(path='test_tone.wav', sr=22050, dur=1.0, freq=440.0, amp=0.1):
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    y = amp * np.sin(2 * np.pi * freq * t)
    sf.write(path, y, sr)
    print('Wrote', path)

if __name__ == '__main__':
    make_tone()
