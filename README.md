# Rule-Based Audio Quality Scorer

This project provides a small rule-based audio quality scorer using `librosa`.

Features

- Analyze a single audio file or all supported audio files in a folder (recursively).
- Supported formats: `.wav`, `.mp3`, `.flac` (via `librosa` backends).
- Metrics computed: silence fraction, mean RMS (and dB), spectral flatness, activity fraction.
- Simple rule-based penalties applied to produce a final score (0..100) and label (`GOOD` / `BAD`).
- JSON output option and batch folder processing.
- `test_gen.py` to create a simple sine tone WAV for testing.

Install dependencies

Run this in your VS Code terminal (Windows PowerShell) from the project folder:

```powershell
python -m pip install -r requirements.txt
```

Generate a test tone (example)

```powershell
python test_gen.py samples/tone.wav --freq 440 --duration 3 --amp 0.5
```

Analyze a single file and get a friendly quality report

```powershell
python main.py -f samples/tone.wav
```

Analyze a folder (recursively)

```powershell
python main.py -d samples
```

If you need JSON output instead, add `--json`:

```powershell
python main.py -f samples/tone.wav --json
```

How to run

1. Open PowerShell in `c:\Users\DELL\audio-quality-project`
2. Install dependencies:
   ```powershell
   python -m pip install -r requirements.txt
   ```
3. Analyze one file:
   ```powershell
   python main.py -f samples/tone.wav
   ```
4. Analyze a folder:
   ```powershell
   python main.py -d samples
   ```
5. Run the web frontend:
   ```powershell
   python app.py
   ```
   Then open `http://127.0.0.1:5000` in a browser.

JSON output (print) for a single file

```powershell
python main.py -f samples/tone.wav --json
```

Save JSON results to disk when processing a folder

```powershell
python main.py -d samples --json --out results.json
```

Run the web frontend

```powershell
python app.py
```

Then open your browser at `http://127.0.0.1:5000` and paste an audio URL.

Notes

- The scoring rules are implemented in `main.py`. Defaults:
	- silence fraction &gt; 40% → -30
	- mean RMS &lt; 0.5 → -20
	- activity fraction &lt; 0.5 → -20
	- spectral flatness &gt; 0.5 → -15
- These thresholds are configurable by editing `main.py` if you need different behavior.

If you run into errors loading files, ensure `ffmpeg` is installed on your system for non-wav formats, or convert files to WAV.

