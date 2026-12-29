import json
import os
import sys
import time
import random
import shutil
import tempfile
from pathlib import Path
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from playwright_stealth import Stealth

from common.config_loader import get
from common.locator_loader import resolve_locator
from encrypt import encrypt_file

HEADLESS = False
USER_AGENT = get("user_agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
COOKIES_FILE = Path("cookies.json")
MAX_LOGIN_WAIT_SECONDS = 180

FACEBOOK_URL = "https://www.facebook.com/"
TWO_STEP_URL_FRAGMENTS = [
    "facebook.com/two_step_verification/authentication",
    "https://www.facebook.com/auth_platform/codesubmit/",
]

PLATFORM = "facebook"


def load_credentials():
    load_dotenv()

    email = os.getenv("FACEBOOK_EMAIL")
    password = os.getenv("FACEBOOK_PASSWORD")

    if not email or not password:
        missing = []
        if not email:
            missing.append("FACEBOOK_EMAIL")
        if not password:
            missing.append("FACEBOOK_PASSWORD")
        raise EnvironmentError("Missing env vars: " + ", ".join(missing))

    return email, password


def load_cookies():
    try:
        with open(COOKIES_FILE, "r", encoding="utf-8") as f:
            cookies = json.load(f)
    except FileNotFoundError:
        return []

    for c in cookies:
        if "sameSite" in c:
            val = str(c["sameSite"]).lower()

            if val in ["no_restriction", "none", "unspecified", "null"]:
                c["sameSite"] = "None"
            elif val == "lax":
                c["sameSite"] = "Lax"
            elif val == "strict":
                c["sameSite"] = "Strict"
            else:
                c["sameSite"] = "Lax"

    return cookies


def save_cookies(context):
    time.sleep(5)
    cookies = context.cookies()

    with open(COOKIES_FILE, "w", encoding="utf-8") as f:
        json.dump(cookies, f, indent=2)


def perform_login(page, email, password):
    page.goto(FACEBOOK_URL, wait_until="domcontentloaded")
    time.sleep(random.uniform(6, 12))
    resolve_locator(page, PLATFORM, "facebook_email_input", "Email input").fill(email)
    time.sleep(random.uniform(6, 12))
    resolve_locator(page, PLATFORM, "facebook_password_input", "Password input").fill(password)
    time.sleep(random.uniform(6, 12))
    resolve_locator(page, PLATFORM, "facebook_login_button", "Log in button").click()
    time.sleep(random.uniform(6, 12))


def wait_for_login_success(page, context, timeout=MAX_LOGIN_WAIT_SECONDS):
    print(f"[STEP] Waiting for login to complete (max {timeout}s)...", flush=True)
    start = time.time()
    two_step_shown = False

    while True:
        url = page.url

        if not two_step_shown and any(fragment in url for fragment in TWO_STEP_URL_FRAGMENTS):
            print("[STEP] Two-step verification detected. Waiting for human to complete 2FA in browser...", flush=True)
            two_step_shown = True

        cookies = context.cookies()
        if any(c.get("name") == "c_user" for c in cookies):
            print("[OK] Login success: c_user cookie detected.", flush=True)
            return

        if time.time() - start > timeout:
            raise PlaywrightTimeoutError("Login timeout")

        time.sleep(2)


def main():
    email, password = load_credentials()
    cookies = load_cookies()

    stealth = Stealth()
    pw_cm = stealth.use_sync(sync_playwright())
    pw = pw_cm.__enter__()

    user_data_dir = tempfile.mkdtemp(prefix="fb_cookie_profile_")

    try:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=HEADLESS,
            no_viewport=True,
            user_agent=USER_AGENT,
            args=[
                "--start-maximized",
                "--disable-blink-features=AutomationControlled",
            ],
        )

        page = context.pages[0] if context.pages else context.new_page()

        if cookies:
            context.add_cookies(cookies)

        perform_login(page, email, password)

        try:
            wait_for_login_success(page, context)
        except PlaywrightTimeoutError:
            print("Login failed / two-step not completed")
            sys.exit(1)

        save_cookies(context)

        encrypt_file(Path("cookies.json"), Path("fb_cookies/fb_cookies.json.encrypted"), os.getenv("DECRYPT_KEY"))

        print("Login successful + cookies saved")

        page.wait_for_timeout(10000)

    finally:
        try:
            if user_data_dir and os.path.exists(user_data_dir):
                shutil.rmtree(user_data_dir, ignore_errors=True)
        except Exception:
            pass
        try:
            pw_cm.__exit__(None, None, None)
        except Exception:
            pass


if __name__ == "__main__":
    main()
