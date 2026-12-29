import os
import sys
import json
import time
from pathlib import Path
from urllib.parse import urlencode
import urllib.request
import urllib.error

from dotenv import load_dotenv

from common.config_loader import get

# =========================
# ENV
# =========================
def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())

load_env()

# =========================
# CONFIG
# =========================
GEMINI_MODEL = "gemini-3.5-flash-lite"
IMAGE_API_URL = "https://bing-works.onrender.com/generate"
ASPECT = "square"

MAX_IMAGE_CHARS = 1800
GEMINI_COMMAND_CHARS = 1500
MAX_POLICY_RETRIES = 5

TOPICS_FILE = Path("json/umang_fb_topics.json")
POST_FILE = Path("json/post.json")
IMAGE_DIR = Path("image")
IMAGE_DIR.mkdir(exist_ok=True)
IMAGE_PATH = IMAGE_DIR / "image.png"


# =========================
# GEMINI TEXT HELPER
# =========================
def gemini_generate_text(prompt: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("❌ GEMINI_API_KEY not set in environment/.env")
    try:
        from google import genai
    except ImportError:
        raise RuntimeError("❌ google-genai is not installed. Run: pip install -r requirements.txt")

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    return (response.text or "").strip()


# =========================
# CHARACTER LIMIT (strict 1800)
# =========================
def char_count(text: str) -> int:
    return len(text)


def enforce_char_limit(prompt: str) -> str:
    """Keep rewriting via gemini until prompt is within 1800 chars.
    Gemini is instructed to stay under 1500 chars; the hard check is 1800.
    No retry limit here - loop until within limit."""
    current = prompt
    while char_count(current) > MAX_IMAGE_CHARS:
        print(f"[STEP] Prompt exceeds {MAX_IMAGE_CHARS} chars ({char_count(current)}). Rewriting via gemini...", flush=True)
        rewrite_prompt = (
            f"Rewrite the following image-generation prompt so it is strictly under {GEMINI_COMMAND_CHARS} characters "
            f"(absolute hard limit is {MAX_IMAGE_CHARS} characters). Keep the image intent and meaning intact. "
            f"Return ONLY the rewritten prompt, no markdown, no explanation, no quotes.\n\nPrompt:\n{current}"
        )
        current = gemini_generate_text(rewrite_prompt)
        current = current.strip().strip('"').strip()
        print(f"[STEP] Rewritten prompt length: {char_count(current)} chars", flush=True)
    return current


# =========================
# IMAGE GENERATION API
# =========================
def call_image_api(prompt: str, aspect: str = ASPECT, api_key: str = None):
    if not api_key:
        api_key = os.getenv("API_KEY")
    if not api_key:
        print("API_KEY not found in .env", flush=True)
        return None, "API_KEY not found"

    params = {"prompt": prompt, "aspect": aspect, "x_api_key": api_key}
    url = IMAGE_API_URL + "?" + urlencode(params)
    req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = resp.read().decode("utf-8")
            print(resp.status, flush=True)
            print(body, flush=True)
            return resp.status, body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(e.code, flush=True)
        print(body, flush=True)
        return e.code, body
    except urllib.error.URLError as e:
        print("URL error:", e, flush=True)
        return None, str(e)


def download_images(image_urls: list) -> bool:
    if not image_urls:
        print("[WARNING] No image URLs to download.", flush=True)
        return False
    try:
        urllib.request.urlretrieve(image_urls[0], str(IMAGE_PATH))
        print(f"✅ Image downloaded successfully: {IMAGE_PATH}", flush=True)
        return True
    except Exception as e:
        print(f"[WARNING] Could not download image: {e}", flush=True)
        return False


def parse_api_response(body: str) -> dict:
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {}


def generate_image_for_prompt(base_prompt: str) -> bool:
    prompt = enforce_char_limit(base_prompt)
    failed_prompts: list = []

    for attempt in range(1, MAX_POLICY_RETRIES + 1):
        print(f"[STEP] Calling image generation API (attempt {attempt}/{MAX_POLICY_RETRIES})", flush=True)
        status, body = call_image_api(prompt)

        if status == 200:
            data = parse_api_response(body)
            images = data.get("images", []) if isinstance(data, dict) else []
            urls = [img.get("url") for img in images if isinstance(img, dict) and img.get("url")]
            if urls:
                return download_images(urls)
            print("[WARNING] 200 response but no image URLs found.", flush=True)
            return False

        if status == 400:
            data = parse_api_response(body)
            detail = str(data.get("detail", ""))
            is_policy = "content policy" in detail.lower() or "policy" in detail.lower()
            if is_policy:
                print(f"[STEP] Prompt rejected by Bing policy. Rewriting via gemini (attempt {attempt}/{MAX_POLICY_RETRIES})...", flush=True)
                failed_prompts.append(prompt)

                reference = ""
                if failed_prompts:
                    reference = (
                        "The following prompts were already tried and failed / hit policy issues. "
                        "Do NOT reuse them. Use them only as reference for what to avoid.\n"
                        + "\n".join(f"- {p}" for p in failed_prompts)
                        + "\n\n"
                    )

                rewrite_prompt = (
                    f"The following image-generation prompt was rejected by Bing image generation content policy. "
                    f"Rewrite it so it is Bing image generation policy-compliant while keeping the same image intent. "
                    f"Return ONLY the rewritten prompt, no markdown, no explanation, no quotes.\n\n"
                    f"{reference}"
                    f"Prompt to fix:\n{prompt}"
                )
                prompt = gemini_generate_text(rewrite_prompt)
                prompt = prompt.strip().strip('"').strip()
                prompt = enforce_char_limit(prompt)
                continue
            else:
                print(f"[ERROR] API 400 (non-policy): {body}", flush=True)
                return False

        print(f"[ERROR] API returned status {status}: {body[:500]}", flush=True)
        return False

    print(f"[ERROR] Max policy retries ({MAX_POLICY_RETRIES}) reached without success.", flush=True)
    return False


# =========================
# TOPIC STATE HELPERS
# =========================
def can_run_image_script():
    print("[STEP] Checking status in json/umang_fb_topics.json...", flush=True)
    topics_file = Path("json/umang_fb_topics.json")
    if not topics_file.exists():
        print("[INFO] 'json/umang_fb_topics.json' not found. Execution stopped.", flush=True)
        return False, None

    try:
        with topics_file.open("r", encoding="utf-8") as f:
            topics = json.load(f)
    except Exception as e:
        print(f"[ERROR] Error reading topics file: {e}.", flush=True)
        return False, None

    if not topics or not isinstance(topics, list):
        print("[INFO] Topics list is empty.", flush=True)
        return False, None

    last_processed_item = None
    for item in topics:
        if isinstance(item, dict) and "content_generated" in item:
            last_processed_item = item

    if last_processed_item is None:
        print("[INFO] No processed entry found.", flush=True)
        return False, None

    cg = last_processed_item.get("content_generated") is True
    ig = last_processed_item.get("image_generated") is True

    if cg and not ig:
        print(f"[OK] Last post '{last_processed_item.get('topic')}' validation clear! Running Image Generation.", flush=True)
        return True, last_processed_item.get("topic")
    else:
        print(f"[INFO] Script halted! Condition did not match: content_generated={cg}, image_generated={ig}.", flush=True)
        return False, None


def update_image_status_in_json(topic_text: str):
    print("[STEP] Updating image status in json/umang_fb_topics.json...", flush=True)
    topics_file = Path("json/umang_fb_topics.json")
    if not topics_file.exists():
        return

    with topics_file.open("r", encoding="utf-8") as f:
        topics = json.load(f)

    for item in topics:
        if item.get("topic") == topic_text:
            item["image_generated"] = True
            break

    with topics_file.open("w", encoding="utf-8") as f:
        json.dump(topics, f, indent=4, ensure_ascii=False)
    print("[OK] Image status successfully updated (image_generated=True) in json/umang_fb_topics.json", flush=True)


# =========================
# MAIN
# =========================
def run():
    print("[START] Script started", flush=True)

    from common.locator_loader import apply_auto_correct
    apply_auto_correct()

    can_run, topic = can_run_image_script()
    if not can_run:
        print("[INFO] Pre-conditions not met. Exiting script gracefully...", flush=True)
        sys.exit(0)

    print("[STEP] Loading post JSON...", flush=True)
    if not POST_FILE.exists():
        print("[ERROR] 'json/post.json' file not found.", flush=True)
        sys.exit(1)

    with POST_FILE.open("r", encoding="utf-8") as json_file:
        post_data = json.load(json_file)

    post_title = post_data.get("title", topic)
    post_keywords = post_data.get("keywords", [])
    print(f"[OK] Post Title extracted: {post_title}", flush=True)
    print(f"[OK] Post Keywords extracted: {post_keywords}", flush=True)

    base_prompt = (
        f'Create image for a Facebook post with title: "{post_title}". '
        f"Image must in the ratio 1:1. This will be a hero image to this Facebook post. "
        f"Image must be engaging. The core idea of the image must revolve around these keywords: {post_keywords}. "
        f"Output only the final image directly."
    )
    base_prompt = " ".join(base_prompt.split())
    print(f"[STEP] Base prompt: '{base_prompt}'", flush=True)

    success = generate_image_for_prompt(base_prompt)
    if not success:
        print("[ERROR] Image generation failed. Exiting script...", flush=True)
        sys.exit(1)

    update_image_status_in_json(topic)

    print("[DONE] Image generation successfully processed.", flush=True)


if __name__ == "__main__":
    run()
