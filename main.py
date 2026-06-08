"""Rule-Based Audio Quality Scorer

Usage: run this file to analyze audio files for simple quality metrics.
"""
from pathlib import Path
import argparse
import json
import os
import sys

import librosa
import numpy as np
import soundfile as sf


def analyze_file(path, cfg=None):
	path = Path(path)
	if not path.exists():
		raise FileNotFoundError(f"File not found: {path}")
	try:
		y, sr = librosa.load(str(path), sr=None, mono=True)
	except Exception as e:
		raise RuntimeError(f"Failed to load {path}: {e}")

	duration = len(y) / float(sr) if sr else 0.0

	# Silence fraction using librosa.effects.split (non-silent intervals)
	try:
		intervals = librosa.effects.split(y, top_db=40)
	except Exception:
		intervals = np.array([[0, len(y)]])
	non_silent_samples = sum((end - start) for start, end in intervals)
	silence_fraction = max(0.0, 1.0 - (non_silent_samples / max(1, len(y))))

	# RMS (per-frame) and mean RMS
	hop_length = 512
	frame_length = 2048
	rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop_length)[0]
	mean_rms = float(np.mean(rms)) if rms.size else 0.0
	rms_db = 20.0 * np.log10(mean_rms + 1e-12)

	# Spectral flatness (mean across frames)
	sfm = librosa.feature.spectral_flatness(y=y + 1e-12, n_fft=frame_length)
	spectral_flatness = float(np.mean(sfm)) if sfm.size else 0.0

	# Activity fraction: fraction of frames with RMS > threshold
	activity_threshold = max(mean_rms * 0.5, 1e-4)
	activity_fraction = float(np.mean(rms > activity_threshold)) if rms.size else 0.0

	# Scoring rules
	score = 100
	penalties = []

	# Rule: Silence > 40% -> -30
	if silence_fraction > 0.4:
		penalties.append({"reason": "High silence fraction", "penalty": 30, "value": silence_fraction})
		score -= 30

	# Rule: Loudness (mean RMS) < 0.5 -> -20
	# RMS is on linear scale (0..1) for normalized audio
	if mean_rms < 0.5:
		penalties.append({"reason": "Low mean RMS (quiet)", "penalty": 20, "value": mean_rms})
		score -= 20

	# Rule: Activity fraction < 0.5 -> -20
	if activity_fraction < 0.5:
		penalties.append({"reason": "Low activity fraction", "penalty": 20, "value": activity_fraction})
		score -= 20

	# Extra rule: Very high spectral flatness indicates noise -> -15
	if spectral_flatness > 0.5:
		penalties.append({"reason": "High spectral flatness (noisy)", "penalty": 15, "value": spectral_flatness})
		score -= 15

	score = max(0, int(round(score)))
	label = "GOOD" if score >= 60 else "BAD"

	result = {
		"file": str(path),
		"duration_seconds": float(duration),
		"silence_fraction": float(silence_fraction),
		"mean_rms": float(mean_rms),
		"mean_rms_db": float(rms_db),
		"spectral_flatness": float(spectral_flatness),
		"activity_fraction": float(activity_fraction),
		"score": score,
		"label": label,
		"penalties": penalties,
	}
	return result


def find_audio_files(folder, exts=None):
	exts = exts or [".wav", ".mp3", ".flac"]
	p = Path(folder)
	if not p.exists() or not p.is_dir():
		raise NotADirectoryError(f"Not a folder: {folder}")
	files = [str(f) for f in p.rglob("*") if f.suffix.lower() in exts]
	return sorted(files)


def print_result(res):
	print("=" * 60)
	print(f"File: {res['file']}")
	print(f"Duration: {res['duration_seconds']:.2f} s")
	print(f"Silence fraction: {res['silence_fraction']*100:.1f}%")
	print(f"Mean RMS: {res['mean_rms']:.6f} ({res['mean_rms_db']:.1f} dB)")
	print(f"Spectral flatness: {res['spectral_flatness']:.3f}")
	print(f"Activity fraction: {res['activity_fraction']*100:.1f}%")
	print("-" * 60)
	print("Penalties:")
	if not res['penalties']:
		print(" - None")
	else:
		for p in res['penalties']:
			val = p.get('value')
			print(f" - {p['reason']}: -{p['penalty']} (value={val})")
	print("-" * 60)
	print(f"Score: {res['score']}  Label: {res['label']}")
	print("=" * 60)


def print_audio_report(result):
	audio_label = result.get("label", "N/A")
	score = int(result.get("score", 0))
	duration_minutes = float(result.get("duration_seconds", 0.0)) / 60.0
	silence_pct = float(result.get("silence_fraction", 0.0)) * 100.0
	activity_pct = float(result.get("activity_fraction", 0.0)) * 100.0
	mean_rms = float(result.get("mean_rms", 0.0))
	spectral_flatness = float(result.get("spectral_flatness", 0.0))
	penalties = result.get("penalties", []) or []

	silence_note = "Good" if silence_pct < 20.0 else "Too much silence"
	loudness_note = "Good" if mean_rms > 0.03 else "Low"
	activity_note = "Good" if activity_pct > 60.0 else "Low speech"
	noise_note = "Good" if spectral_flatness < 0.01 else "High noise"

	if score >= 80:
		suggestion = "Excellent audio quality."
	elif score >= 60:
		suggestion = "Good but can improve."
	else:
		suggestion = "Poor quality."

	print("\n" + "#" * 60)
	print("AUDIO QUALITY REPORT")
	print("#" * 60)
	print(f"Audio Quality: {audio_label}")
	print(f"Score: {score}%")
	print(f"Duration: {duration_minutes:.2f} min")
	print("\nMETRIC SUMMARY")
	print("-" * 60)
	print(f"Silence: {silence_pct:.1f}%  → {silence_note}")
	print(f"Loudness: {mean_rms:.4f}  → {loudness_note}")
	print(f"Activity: {activity_pct:.1f}%  → {activity_note}")
	print(f"Noise: {spectral_flatness:.4f}  → {noise_note}")
	print("-" * 60)

	print("WARNINGS")
	if penalties:
		for p in penalties:
			value = p.get("value")
			formatted_value = f"{value:.3f}" if isinstance(value, float) else value
			print(f"⚠️  {p.get('reason')} (-{p.get('penalty')})  [value={formatted_value}]")
	else:
		print("✅ No significant warnings detected.")
	print("-" * 60)
	print("FINAL SUGGESTION")
	print(f"👉 {suggestion}")
	print("#" * 60 + "\n")


def main():
	parser = argparse.ArgumentParser(description="Rule-Based Audio Quality Scorer")
	group = parser.add_mutually_exclusive_group(required=True)
	group.add_argument("-f", "--file", help="Path to audio file to analyze")
	group.add_argument("-d", "--dir", help="Path to folder to analyze (recursively)")
	parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
	parser.add_argument("--out", help="Optional output JSON file path (when --json used)")
	args = parser.parse_args()

	try:
		results = []
		if args.file:
			res = analyze_file(args.file)
			results.append(res)
			if args.json:
				print(json.dumps(res, indent=2))
			else:
				print_audio_report(res)
		else:
			files = find_audio_files(args.dir)
			if not files:
				print(f"No audio files found in {args.dir}")
				sys.exit(1)
			for fp in files:
				try:
					res = analyze_file(fp)
					results.append(res)
					if args.json:
						print(json.dumps(res))
					else:
						print_audio_report(res)
				except Exception as e:
					print(f"Error analyzing {fp}: {e}")

		if args.json and args.out:
			with open(args.out, "w", encoding="utf-8") as fh:
				json.dump(results, fh, indent=2)

	except FileNotFoundError as e:
		print(f"Error: {e}")
		sys.exit(2)
	except NotADirectoryError as e:
		print(f"Error: {e}")
		sys.exit(3)
	except Exception as e:
		print(f"Unexpected error: {e}")
		sys.exit(4)


if __name__ == '__main__':
	main()

