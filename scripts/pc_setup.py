"""One-time PC setup for Wild Pact (run by SETUP_WILD_PACT.bat). Safe to run again.

1. Reuses your existing free keys: finds client_secret.json and the .env with PEXELS/PIXABAY/GROQ/OPENROUTER keys
   from your other projects (Margin Ledger / Shorts folders) and copies them into credentials\\ and .env (gitignored).
2. Opens Google sign-in once: pick the WILD PACT channel, then Allow.
3. Pushes the login + keys to GitHub Actions secrets of malikasad079/wild-pact (needs `gh auth login` done once).
4. Uploads the channel banner.
5. Registers Windows Task Scheduler jobs: long video Fri-Mon 20:30 (uploads for Sun/Tue 15:00 UTC),
   reviews every night 23:00, plus the daily Short when PC mode is chosen (--pc-shorts).
"""
from __future__ import annotations

import base64
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CRED = ROOT / "credentials"
REPO = "malikasad079/wild-pact"
PY = sys.executable
SEARCH = [r"C:\Shorts", r"D:\Margin Ledger", r"D:\Projects", r"C:\Users\*\Documents", r"D:\\"]
KEYS = ("PEXELS_API_KEY", "PIXABAY_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY")


def find(pattern: str) -> list[str]:
    hits = []
    for base in SEARCH:
        for depth in ("", "*", os.path.join("*", "*"), os.path.join("*", "*", "*")):
            hits += glob.glob(os.path.join(base, depth, pattern))
    return [h for h in dict.fromkeys(hits) if "wild-pact" not in h.lower()]


def step_keys() -> None:
    CRED.mkdir(exist_ok=True)
    if not (CRED / "client_secret.json").exists():
        found = find("client_secret*.json")
        if not found:
            sys.exit("client_secret.json not found. Copy it from your Margin Ledger credentials folder into "
                     f"{CRED} and run again.")
        shutil.copy(found[0], CRED / "client_secret.json")
        print(f"client secret copied from {found[0]}")
    env = ROOT / ".env"
    have = {}
    if env.exists():
        have = dict(line.split("=", 1) for line in env.read_text().splitlines() if "=" in line)
    for f in find(".env"):
        try:
            for line in Path(f).read_text(encoding="utf-8", errors="ignore").splitlines():
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k in KEYS and v and k not in have:
                    have[k] = v
                    print(f"{k} found in {f}")
        except OSError:
            pass
    env.write_text("".join(f"{k}={v}\n" for k, v in have.items()))
    missing = [k for k in KEYS[:2] if k not in have]
    if missing:
        print(f"WARNING: {missing} not found. Footage needs a free Pexels or Pixabay key in {env}.")


def step_login() -> None:
    if not (CRED / "token.json").exists():
        print("\n>>> A Google window opens: choose your account, then the WILD PACT channel, then Allow.\n")
        subprocess.check_call([PY, "-m", "src.upload", "--auth-setup"], cwd=ROOT)
    subprocess.check_call([PY, "-m", "src.upload", "--whoami"], cwd=ROOT)


def step_secrets() -> None:
    gh = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"

    def put(name: str, value: str) -> None:
        subprocess.run([gh, "secret", "set", name, "--repo", REPO, "--body", value], check=True,
                       capture_output=True)
        print(f"secret {name} set")
    put("CLIENT_SECRET_JSON", base64.b64encode((CRED / "client_secret.json").read_bytes()).decode())
    put("TOKEN_JSON", base64.b64encode((CRED / "token.json").read_bytes()).decode())
    for line in (ROOT / ".env").read_text().splitlines():
        k, _, v = line.partition("=")
        if k in KEYS and v:
            put(k, v)


def step_banner() -> None:
    flag = ROOT / "credentials" / ".banner_done"
    if not flag.exists():
        subprocess.check_call([PY, "-m", "src.pipeline", "--banner"], cwd=ROOT)
        flag.write_text("ok")


def step_tasks(pc_shorts: bool) -> None:
    long_bat = ROOT / "scripts" / "run_long.bat"
    # two evenings for each release (Sunday, Tuesday): if the PC is off on one, the other makes the video.
    # A run that finds the next release already filled stops at once.
    jobs = [("WildPact Long Sat", "FRI,SAT"), ("WildPact Long Mon", "SUN,MON")]
    for name, day in jobs:
        subprocess.run(["schtasks", "/Create", "/F", "/TN", name, "/SC", "WEEKLY", "/D", day, "/ST", "20:30",
                        "/TR", f'"{long_bat}"'], check=True)
        print(f"task '{name}' registered")
    subprocess.run(["schtasks", "/Create", "/F", "/TN", "WildPact Review", "/SC", "DAILY", "/ST", "23:00",
                    "/TR", f'"{ROOT / "scripts" / "run_review.bat"}"'], check=True)
    print("task 'WildPact Review' registered (23:00)")
    if pc_shorts:
        for name, at in (("WildPact Short", "18:30"), ("WildPact Short late", "21:45"), ("WildPact Short noon", "12:00")):
            subprocess.run(["schtasks", "/Create", "/F", "/TN", name, "/SC", "DAILY", "/ST", at,
                            "/TR", f'"{ROOT / "scripts" / "run_short.bat"}"'], check=True)
        print("tasks 'WildPact Short' registered (18:30, again 21:45 and 12:00 if one is missing)")
    # run missed tasks as soon as the PC wakes (StartWhenAvailable)
    ps = ("Get-ScheduledTask -TaskName 'WildPact*' | ForEach-Object { $s=$_.Settings; $s.StartWhenAvailable=$true; "
          "$s.DisallowStartIfOnBatteries=$false; $s.StopIfGoingOnBatteries=$false; $s.WakeToRun=$true; $s.Priority=5; Set-ScheduledTask -TaskName $_.TaskName -Settings $s | Out-Null }")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps])


if __name__ == "__main__":
    step_keys()
    step_login()
    step_secrets()
    step_banner()
    step_tasks("--pc-shorts" in sys.argv)
    print("\nWild Pact setup complete.")
