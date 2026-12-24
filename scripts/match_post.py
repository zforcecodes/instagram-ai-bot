import argparse
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


ARCHIVE_URL = "https://cricsheet.org/downloads/recently_added_30_male_json.zip"
MATCH_KEY = "ind-vs-sl-2nd-t20i-2026-12-24"
MATCH_DATE = "2026-12-24"
MATCH_EVENT = "sri lanka tour of india"
MATCH_NUMBER = 2
MATCH_VENUE = "barabati stadium"
TEAMS = {"India", "Sri Lanka"}
IMAGE_PATH = Path("public/india-vs-sri-lanka-2nd-t20i-2026.jpg")
RESULT_PATH = Path("match-result.json")
STATE_PATH = Path("state/published-result.json")
LOGO_PATH = Path("assets/zforce-logo.jpeg")
DATA_CREDIT = "Match data: Cricsheet.org (ODC-By 1.0) https://cricsheet.org/licensing/"
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024


def _normalise(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).split())


def _is_target_match(match):
    info = match.get("info", {})
    event = info.get("event", {})
    event_name = _normalise(event.get("name", ""))
    teams = set(info.get("teams", []))
    dates = info.get("dates", [])
    venue = _normalise(info.get("venue", ""))
    match_number = event.get("match_number")

    return (
        MATCH_DATE in dates
        and info.get("match_type") in {"IT20", "T20I"}
        and info.get("gender") == "male"
        and teams == TEAMS
        and MATCH_EVENT in event_name
        and str(match_number) == str(MATCH_NUMBER)
        and MATCH_VENUE in venue
    )


def _is_final(outcome):
    if not isinstance(outcome, dict):
        return False
    if outcome.get("winner") in TEAMS:
        return True
    return _normalise(outcome.get("result", "")) in {
        "abandoned",
        "draw",
        "no result",
        "tie",
    }


def _team_scores(match):
    scores = {}
    for innings in match.get("innings", []):
        team = innings.get("team")
        if team not in TEAMS or innings.get("super_over"):
            continue

        runs = 0
        wickets = 0
        for over in innings.get("overs", []):
            for delivery in over.get("deliveries", []):
                runs += int(delivery.get("runs", {}).get("total", 0))
                wickets += sum(
                    1
                    for wicket in delivery.get("wickets", [])
                    if _normalise(wicket.get("kind", "")) != "retired hurt"
                )
        scores[team] = {"runs": runs, "wickets": min(wickets, 10)}
    return scores


def _result_text(outcome):
    winner = outcome.get("winner")
    margin = outcome.get("by", {})
    if winner:
        if "runs" in margin:
            return f"{winner} won by {margin['runs']} runs"
        if "wickets" in margin:
            return f"{winner} won by {margin['wickets']} wickets"
        return f"{winner} won"

    result = _normalise(outcome.get("result", ""))
    return {
        "abandoned": "Match abandoned",
        "draw": "Match drawn",
        "no result": "Match ended with no result",
        "tie": "Match tied",
    }[result]


def _download_archive():
    request = urllib.request.Request(
        ARCHIVE_URL,
        headers={"User-Agent": "ZForce-Instagram-Results/1.0"},
    )
    content = bytearray()
    with urllib.request.urlopen(request, timeout=60) as response:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            content.extend(chunk)
            if len(content) > MAX_ARCHIVE_BYTES:
                raise ValueError("Cricsheet recent-match archive exceeded 50 MB.")
    return bytes(content)


def find_final_match(archive_bytes):
    matches = []
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        for name in archive.namelist():
            if not name.lower().endswith(".json"):
                continue
            match = json.loads(archive.read(name))
            if _is_target_match(match) and _is_final(match.get("info", {}).get("outcome")):
                matches.append((Path(name).stem, match))

    if len(matches) > 1:
        raise ValueError("Cricsheet returned multiple completed records for the target match.")
    if not matches:
        return None

    cricsheet_id, match = matches[0]
    outcome = match["info"]["outcome"]
    scores = _team_scores(match)
    return {
        "match_key": MATCH_KEY,
        "cricsheet_id": cricsheet_id,
        "date": MATCH_DATE,
        "event": "Sri Lanka tour of India, 2026",
        "match": "2nd T20I",
        "venue": match["info"].get("venue", "Barabati Stadium"),
        "scores": scores,
        "result": _result_text(outcome),
    }


def _score_text(team, scores):
    score = scores.get(team)
    if score is None:
        return f"{team}: no innings recorded"
    return f"{team} {score['runs']}/{score['wickets']}"


def build_caption(result):
    india = _score_text("India", result["scores"])
    sri_lanka = _score_text("Sri Lanka", result["scores"])
    return (
        f"India vs Sri Lanka | 2nd T20I\n"
        f"{india} | {sri_lanka}\n"
        f"{result['result']}.\n\n"
        f"#INDvSL #TeamIndia #T20I\n"
        f"{DATA_CREDIT}"
    )


def _font(size, bold=False):
    candidates = (
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        )
        if bold
        else (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/arial.ttf",
        )
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _draw_centered(draw, text, y, font, fill, max_width=940, center_x=540):
    while draw.textbbox((0, 0), text, font=font)[2] > max_width and getattr(font, "size", 0) > 18:
        font = _font(font.size - 2, bold=True)
    bounds = draw.textbbox((0, 0), text, font=font)
    x = center_x - (bounds[2] - bounds[0]) // 2
    draw.text((x, y - bounds[1]), text, font=font, fill=fill)


def render_post(result, logo_path=LOGO_PATH, output_path=IMAGE_PATH):
    canvas = Image.new("RGB", (1080, 1080), "#101827")
    draw = ImageDraw.Draw(canvas)
    gold = "#F4B942"
    white = "#FFFFFF"
    muted = "#D3D8E0"

    draw.rectangle((0, 0, 1080, 14), fill=gold)
    logo = Image.open(logo_path).convert("RGBA")
    logo = ImageOps.fit(logo, (250, 250), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (250, 250), 0)
    ImageDraw.Draw(mask).ellipse((2, 2, 248, 248), fill=255)
    logo.putalpha(mask)
    canvas.paste(logo, (415, 42), logo)

    draw = ImageDraw.Draw(canvas)
    _draw_centered(draw, "MATCH RESULT", 320, _font(58, bold=True), gold)
    _draw_centered(draw, "INDIA VS SRI LANKA  |  2ND T20I", 398, _font(32, bold=True), white)

    for x0, team in ((80, "India"), (560, "Sri Lanka")):
        draw.rounded_rectangle(
            (x0, 470, x0 + 440, 710),
            radius=24,
            fill="#1B2738",
            outline=gold,
            width=3,
        )
        _draw_centered(
            draw,
            team.upper(),
            510,
            _font(30, bold=True),
            muted,
            max_width=400,
            center_x=x0 + 220,
        )
        score = result["scores"].get(team)
        score_label = (
            f"{score['runs']}/{score['wickets']}"
            if score is not None
            else "NO INNINGS"
        )
        _draw_centered(
            draw,
            score_label,
            570,
            _font(64, bold=True),
            white,
            max_width=400,
            center_x=x0 + 220,
        )

    _draw_centered(draw, result["result"].upper(), 775, _font(40, bold=True), gold)
    _draw_centered(
        draw,
        result["venue"],
        846,
        _font(26),
        white,
    )
    _draw_centered(
        draw,
        "DATA: CRICSHEET.ORG  |  ODC-BY 1.0",
        1002,
        _font(20),
        muted,
    )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="JPEG", quality=92, optimize=True)


def _write_action_output(ready):
    value = f"ready={'true' if ready else 'false'}\n"
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write(value)
    else:
        print(value.strip())


def prepare():
    if STATE_PATH.exists():
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if state.get("match_key") == MATCH_KEY and state.get("status") == "published":
            print("This match has already been published.")
            _write_action_output(False)
            return

    match = find_final_match(_download_archive())
    if match is None:
        print("The final match data is not in Cricsheet's recent archive yet.")
        _write_action_output(False)
        return

    match["caption"] = build_caption(match)
    RESULT_PATH.write_text(json.dumps(match, indent=2), encoding="utf-8")
    render_post(match)
    print(match["caption"])
    _write_action_output(True)


def _meta_post(api_base, endpoint, payload):
    request = urllib.request.Request(
        f"{api_base}/{endpoint}",
        data=urllib.parse.urlencode(payload).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            error_body = json.loads(error.read().decode("utf-8"))
            message = error_body.get("error", {}).get("message", "request rejected")
        except (json.JSONDecodeError, UnicodeDecodeError):
            message = "request rejected"
        raise RuntimeError(f"Meta API {endpoint} failed (HTTP {error.code}): {message}") from error

    if "error" in body:
        raise RuntimeError(f"Meta API {endpoint} failed: {body['error'].get('message', 'request rejected')}")
    return body


def _wait_for_public_image(image_url):
    request = urllib.request.Request(image_url, method="HEAD")
    last_error = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                if response.status == 200:
                    return
        except (urllib.error.HTTPError, urllib.error.URLError) as error:
            last_error = error
        if attempt < 4:
            time.sleep(3)
    raise RuntimeError(f"Generated image is not publicly reachable: {last_error}")


def publish():
    user_id = os.environ.get("INSTAGRAM_USER_ID", "")
    access_token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    api_version = os.environ.get("META_GRAPH_API_VERSION", "v23.0")

    if not user_id or not access_token:
        raise RuntimeError("Set INSTAGRAM_USER_ID and INSTAGRAM_ACCESS_TOKEN in GitHub Actions secrets.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise RuntimeError("GITHUB_REPOSITORY must identify the public image-hosting repository.")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", api_version):
        raise RuntimeError("META_GRAPH_API_VERSION must look like v23.0.")
    if not RESULT_PATH.exists() or not IMAGE_PATH.exists():
        raise FileNotFoundError("The prepared result JSON or public image is missing.")

    result = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    if result.get("match_key") != MATCH_KEY:
        raise ValueError("Prepared result does not match the configured India vs Sri Lanka fixture.")

    image_relative_path = urllib.parse.quote(IMAGE_PATH.as_posix(), safe="/")
    image_url = (
        f"https://raw.githubusercontent.com/{repository}/"
        f"{urllib.parse.quote(branch, safe='')}/{image_relative_path}"
    )
    _wait_for_public_image(image_url)
    api_base = f"https://graph.facebook.com/{api_version}"
    encoded_user_id = urllib.parse.quote(user_id, safe="")

    container = _meta_post(
        api_base,
        f"{encoded_user_id}/media",
        {
            "image_url": image_url,
            "caption": result["caption"],
            "access_token": access_token,
        },
    )
    container_id = container.get("id")
    if not container_id:
        raise RuntimeError("Meta did not return a media container ID.")

    published = _meta_post(
        api_base,
        f"{encoded_user_id}/media_publish",
        {
            "creation_id": container_id,
            "access_token": access_token,
        },
    )
    media_id = published.get("id")
    if not media_id:
        raise RuntimeError("Meta did not return a published media ID.")

    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "match_key": MATCH_KEY,
        "status": "published",
        "cricsheet_id": result["cricsheet_id"],
        "instagram_media_id": media_id,
    }
    temporary_path = STATE_PATH.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary_path.replace(STATE_PATH)
    print(f"Published Instagram media {media_id}.")


def publish_test_post():
    user_id = os.environ.get("INSTAGRAM_USER_ID", "")
    access_token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    api_version = os.environ.get("META_GRAPH_API_VERSION", "v23.0")

    if not re.fullmatch(r"\d+", user_id):
        raise RuntimeError("INSTAGRAM_USER_ID must be the numeric Instagram account ID.")
    if not access_token:
        raise RuntimeError("Set INSTAGRAM_ACCESS_TOKEN in GitHub Actions secrets.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise RuntimeError("GITHUB_REPOSITORY must identify the public image-hosting repository.")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", api_version):
        raise RuntimeError("META_GRAPH_API_VERSION must look like v23.0.")

    requested_image_path = Path(
        os.environ.get("INSTAGRAM_TEST_IMAGE_PATH", LOGO_PATH.as_posix())
    )
    if requested_image_path.is_absolute():
        raise RuntimeError("INSTAGRAM_TEST_IMAGE_PATH must be relative to the repository.")
    try:
        repository_root = Path.cwd().resolve()
        image_path = requested_image_path.resolve(strict=True)
        relative_image_path = image_path.relative_to(repository_root).as_posix()
    except (OSError, ValueError) as error:
        raise RuntimeError("The test image must be an existing repository file.") from error
    if not image_path.is_file() or image_path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
        raise RuntimeError("The test image must be a repository JPEG or PNG file.")

    image_url = (
        f"https://raw.githubusercontent.com/{repository}/"
        f"{urllib.parse.quote(branch, safe='')}/{urllib.parse.quote(relative_image_path, safe='/')}"
    )
    _wait_for_public_image(image_url)
    api_base = f"https://graph.facebook.com/{api_version}"
    encoded_user_id = urllib.parse.quote(user_id, safe="")
    caption = os.environ.get(
        "INSTAGRAM_TEST_CAPTION",
        "TEST POST - Please ignore. Verifying Instagram publishing for @thezforce.",
    ).strip()
    if not caption or len(caption) > 2200:
        raise ValueError("INSTAGRAM_TEST_CAPTION must contain 1 to 2200 characters.")

    container = _meta_post(
        api_base,
        f"{encoded_user_id}/media",
        {
            "image_url": image_url,
            "caption": caption,
            "access_token": access_token,
        },
    )
    container_id = container.get("id")
    if not container_id:
        raise RuntimeError("Meta did not return a test media container ID.")

    published = _meta_post(
        api_base,
        f"{encoded_user_id}/media_publish",
        {
            "creation_id": container_id,
            "access_token": access_token,
        },
    )
    media_id = published.get("id")
    if not media_id:
        raise RuntimeError("Meta did not return a published test media ID.")
    print(f"Published Instagram test media {media_id}.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "publish", "test-publish"))
    args = parser.parse_args()

    if args.command == "prepare":
        prepare()
    elif args.command == "publish":
        publish()
    else:
        publish_test_post()


if __name__ == "__main__":
    main()
