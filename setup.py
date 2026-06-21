"""
setup.py — One-command setup for the Fitment Brain v2
Run: python setup.py
"""
import subprocess, sys, os

BASE = os.path.dirname(os.path.abspath(__file__))

def run(cmd):
    print(f"  -> {cmd}")
    r = subprocess.run(cmd, shell=True, cwd=BASE)
    if r.returncode != 0:
        print("  FAILED"); sys.exit(1)

print("\n" + "=" * 55)
print("  Fitment Brain v2 — Setup")
print("  (stateless, no ML model files, no training step)")
print("=" * 55 + "\n")

print("[1/3] Installing dependencies (Flask only)...")
run(f"{sys.executable} -m pip install -r requirements.txt -q")
print("  Done\n")

print("[2/3] Building data files...")
run(f"{sys.executable} data/exercises.py")
run(f"{sys.executable} data/foods_indian.py")
print("  Done\n")

print("[3/3] Running full test suite (43 checks)...")
run(f"{sys.executable} test_brain.py")
print("  Done\n")

print("=" * 55)
print("  Setup complete!")
print("=" * 55)
print("\n  Start the API server:")
print("      python api/app.py")
print("\n  API running at: http://localhost:8000/api/v2/\n")
