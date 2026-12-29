import argparse
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ARCHIVE_URLS = (
    "https://cricsheet.org/downloads/recently_played_30_male_json.zip",
    "https://cricsheet.org/downloads/recently_played_30_female_json.zip",
)
CRICKETDATA_API_BASE = "https://api.cricapi.com/v1"
CRICKETDATA_OFFSETS = (0, 25)
INTERNATIONAL_MATCH_TYPES = {"test", "odi", "t20"}
AUTOMATION_START_DATE = "2026-12-24"
PREPARED_PATH = Path("prepared-matches.json")
STATE_PATH = Path("state/published-matches.json")
TEMPLATE_PATH = Path("assets/zforce-live-score-template.png")
LOGO_PATH = Path("assets/zforce-logo.jpeg")
FIXTURE_PATH = Path("data/india-fixtures-2026-2027.json")
PREMATCH_PREPARED_PATH = Path("prepared-prematches.json")
PREMATCH_STATE_PATH = Path("state/published-prematches.json")
DATA_CREDIT = "Match data: CricketData.org"
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
INDIA_TIMEZONE = timezone(timedelta(hours=5, minutes=30))


def _normalise(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).split())


def _is_india_international(match):
    info = match.get("info", {})
    return (
        info.get("team_type") == "international"
        and info.get("gender") in {"male", "female"}
        and _normalise(info.get("match_type", "")) in INTERNATIONAL_MATCH_TYPES
        and isinstance(info.get("teams"), list)
        and len(info["teams"]) == 2
        and "India" in info["teams"]
    )


def _is_final(outcome, teams):
    if not isinstance(outcome, dict):
        return False
    if outcome.get("winner") in teams:
        return True
    return _normalise(outcome.get("result", "")) in {
        "abandoned",
        "draw",
        "no result",
        "tie",
    }


def _team_scores(match):
    teams = match.get("info", {}).get("teams", [])
    scores = {team: [] for team in teams}
    for innings in match.get("innings", []):
        team = innings.get("team")
        if team not in scores or innings.get("super_over"):
            continue

        runs = 0
        wickets = 0
        legal_balls = 0
        for over in innings.get("overs", []):
            for delivery in over.get("deliveries", []):
                runs += int(delivery.get("runs", {}).get("total", 0))
                wickets += sum(
                    1
                    for wicket in delivery.get("wickets", [])
                    if _normalise(wicket.get("kind", "")) != "retired hurt"
                )
                extras = delivery.get("extras", {})
                if "wides" not in extras and "noballs" not in extras:
                    legal_balls += 1
        scores[team].append(
            {
                "runs": runs,
                "wickets": min(wickets, 10),
                "overs": f"{legal_balls // 6}.{legal_balls % 6}",
            }
        )
    return scores


def _result_text(outcome, teams):
    winner = outcome.get("winner")
    margin = outcome.get("by") or {}
    if winner in teams:
        if "innings" in margin:
            runs = margin.get("runs", 0)
            unit = "run" if runs == 1 else "runs"
            return f"{winner} won by an innings and {runs} {unit}"
        if "runs" in margin:
            runs = margin["runs"]
            unit = "run" if runs == 1 else "runs"
            return f"{winner} won by {runs} {unit}"
        if "wickets" in margin:
            wickets = margin["wickets"]
            unit = "wicket" if wickets == 1 else "wickets"
            return f"{winner} won by {wickets} {unit}"
        return f"{winner} won"

    result = _normalise(outcome.get("result", ""))
    return {
        "abandoned": "Match abandoned",
        "draw": "Match drawn",
        "no result": "Match ended with no result",
        "tie": "Match tied",
    }[result]


def _download_archive(archive_url):
    request = urllib.request.Request(
        archive_url,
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


def _cricketdata_request(api_key, offset):
    query = urllib.parse.urlencode({"apikey": api_key, "offset": offset})
    request = urllib.request.Request(
        f"{CRICKETDATA_API_BASE}/currentMatches?{query}",
        headers={"User-Agent": "ZForce-Instagram-Results/1.0"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        body = json.loads(response.read().decode("utf-8"))
    if body.get("status") != "success":
        raise RuntimeError(
            f"CricketData currentMatches failed: {body.get('status', 'unknown')}"
        )
    data = body.get("data")
    if not isinstance(data, list):
        raise ValueError("CricketData currentMatches data must be a JSON array.")
    return data


def _cricketdata_team_map(match):
    teams = match.get("teams", [])
    if not isinstance(teams, list) or len(teams) != 2:
        return None
    india_team = next(
        (
            team
            for team in teams
            if team in {"India", "India Women"}
        ),
        None,
    )
    if india_team is None:
        return None
    opponent = next(team for team in teams if team != india_team)
    if any(token in opponent.casefold() for token in ("u19", " emerging", " a")):
        return None
    return india_team, opponent


def _cricketdata_score_map(match, teams):
    scores = {team: [] for team in teams}
    score_rows = match.get("score", [])
    if not isinstance(score_rows, list):
        return scores

    for index, row in enumerate(score_rows):
        if not isinstance(row, dict):
            continue
        inning = _normalise(row.get("inning", ""))
        matched_team = None
        for team in teams:
            team_normalised = _normalise(team)
            if inning.startswith(team_normalised + " inning "):
                matched_team = team
                break
        if matched_team is None:
            combined = inning.replace(" inning ", "|").split("|", 1)[0]
            combined_teams = [
                part.strip() for part in combined.split(",") if part.strip()
            ]
            if combined_teams:
                matched_team = next(
                    (
                        team
                        for team in teams
                        if _normalise(team) == combined_teams[-1]
                    ),
                    None,
                )
        if matched_team is None and index < len(teams):
            matched_team = teams[index]
        if matched_team is None:
            continue
        try:
            runs = int(row.get("r", 0))
            wickets = int(row.get("w", 0))
        except (TypeError, ValueError):
            continue
        overs = str(row.get("o", "0"))
        scores[matched_team].append(
            {"runs": runs, "wickets": min(wickets, 10), "overs": overs}
        )
    return scores


def find_cricketdata_final_matches(api_key, start_date=AUTOMATION_START_DATE):
    matches = {}
    for offset in CRICKETDATA_OFFSETS:
        for match in _cricketdata_request(api_key, offset):
            if match.get("matchEnded") is not True:
                continue
            team_map = _cricketdata_team_map(match)
            if team_map is None:
                continue
            match_type = _normalise(match.get("matchType", ""))
            if match_type not in {"test", "odi", "t20"}:
                continue
            match_date = match.get("date", "")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", match_date):
                continue
            if match_date < start_date:
                continue
            india_team, opponent = team_map
            teams = match.get("teams", [])
            gender = "female" if india_team == "India Women" else "male"
            match_id = match.get("id")
            if not isinstance(match_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]+", match_id
            ):
                raise ValueError("Unexpected CricketData match ID.")
            matches[match_id] = {
                "match_key": match_id,
                "cricsheet_id": match_id,
                "date": match_date,
                "teams": teams,
                "gender": gender,
                "match_type": {"test": "Test", "odi": "ODI", "t20": "T20I"}[
                    match_type
                ],
                "match_label": match.get("name", "India international"),
                "venue": match.get("venue", "International cricket"),
                "scores": _cricketdata_score_map(match, teams),
                "result": match.get("status", "Match completed"),
            }
    return sorted(
        matches.values(),
        key=lambda result: (result["date"], result["match_key"]),
    )


def _match_format(info):
    return {"test": "Test", "odi": "ODI", "t20": "T20I"}[
        _normalise(info.get("match_type", ""))
    ]


def find_final_matches(archive_blobs, start_date=AUTOMATION_START_DATE):
    matches = {}
    for archive_bytes in archive_blobs:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            for name in archive.namelist():
                if not name.lower().endswith(".json"):
                    continue
                match = json.loads(archive.read(name))
                info = match.get("info", {})
                teams = info.get("teams", [])
                outcome = info.get("outcome")
                if not _is_india_international(match) or not _is_final(outcome, teams):
                    continue

                match_dates = info.get("dates", [])
                if not match_dates:
                    continue
                match_date = max(match_dates)
                if match_date < start_date:
                    continue

                event = info.get("event", {})
                event_name = event.get("name", "")
                match_number = event.get("match_number")
                stage = event.get("match_type")
                detail = (
                    f"Match {match_number}"
                    if match_number is not None
                    else stage or ""
                )
                match_format = _match_format(info)
                match_label = " | ".join(
                    part for part in (event_name, detail, match_format) if part
                )
                cricsheet_id = Path(name).stem
                if not re.fullmatch(r"[A-Za-z0-9_-]+", cricsheet_id):
                    raise ValueError(f"Unexpected Cricsheet match ID: {cricsheet_id}")

                matches[cricsheet_id] = {
                    "match_key": cricsheet_id,
                    "cricsheet_id": cricsheet_id,
                    "date": match_date,
                    "teams": teams,
                    "gender": info["gender"],
                    "match_type": match_format,
                    "match_label": match_label,
                    "venue": info.get("venue", "International cricket"),
                    "scores": _team_scores(match),
                    "result": _result_text(outcome, teams),
                }

    return sorted(
        matches.values(),
        key=lambda result: (result["date"], result["cricsheet_id"]),
    )


def _score_text(team, scores, match_type):
    innings = scores.get(team, [])
    if not innings:
        return f"{team}: no innings recorded"
    score_parts = []
    for score in innings:
        part = f"{score['runs']}/{score['wickets']}"
        if match_type != "Test":
            part += f" ({score['overs']} overs)"
        score_parts.append(part)
    return f"{team} {' & '.join(score_parts)}"


def build_caption(result):
    teams = result["teams"]
    scores = " | ".join(
        _score_text(team, result["scores"], result["match_type"])
        for team in teams
    )
    hashtags = ["#TeamIndia", "#Cricket"]
    hashtags.append(
        {"Test": "#TestCricket", "ODI": "#ODI", "T20I": "#T20I"}[
            result["match_type"]
        ]
    )
    if result["gender"] == "female":
        hashtags.append("#WomenInBlue")
    return (
        f"{teams[0]} vs {teams[1]} | {result['match_type']}\n"
        f"{result['match_label']}\n"
        f"{scores}\n"
        f"{result['result']}.\n\n"
        f"{' '.join(hashtags)}\n"
        f"{DATA_CREDIT}"
    )


def _result_signature(result):
    teams = sorted(_normalise(team) for team in result["teams"])
    return "|".join(
        (result["date"], result["gender"], result["match_type"], *teams)
    )


def _published_signatures(state):
    return {
        record["result_signature"]
        for record in state["published"].values()
        if isinstance(record, dict)
        and isinstance(record.get("result_signature"), str)
    }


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


def _image_score_text(team, result):
    innings = result["scores"].get(team, [])
    if not innings:
        return "NO SCORE"
    if result["match_type"] == "Test" and len(innings) > 1:
        return " & ".join(
            f"{score['runs']}/{score['wickets']}" for score in innings
        )
    score = innings[-1]
    return f"{score['runs']}/{score['wickets']} ({score['overs']} Ov)"


def _team_code(team):
    words = re.findall(r"[A-Za-z]+", team)
    if len(words) > 1:
        return "".join(word[0] for word in words[:3]).upper()
    return words[0][:3].upper() if words else ""


def render_post(result, template_path=TEMPLATE_PATH, output_path=None):
    canvas = Image.open(template_path).convert("RGB")
    if canvas.size != (768, 768):
        raise ValueError("The ZForce live-score template must be 768 x 768 pixels.")
    draw = ImageDraw.Draw(canvas)
    teams = result["teams"]
    panels = (
        {
            "team": teams[0],
            "header": (145, 402, 352, 470),
            "header_color": "#073B82",
            "code_center": 91,
            "header_center": 248,
            "score_box": (45, 488, 342, 579),
            "score_center": 193,
        },
        {
            "team": teams[1],
            "header": (523, 402, 720, 470),
            "header_color": "#710019",
            "code_center": 484,
            "header_center": 617,
            "score_box": (426, 488, 723, 579),
            "score_center": 575,
        },
    )
    for panel in panels:
        draw.rectangle(panel["header"], fill=panel["header_color"])
        _draw_centered(
            draw,
            panel["team"].upper(),
            420,
            _font(30, bold=True),
            "#FFFFFF",
            max_width=190,
            center_x=panel["header_center"],
        )
        _draw_centered(
            draw,
            _team_code(panel["team"]),
            425,
            _font(20, bold=True),
            "#0A2554",
            max_width=58,
            center_x=panel["code_center"],
        )
        draw.rectangle(panel["score_box"], fill="#FFFFFF")
        _draw_centered(
            draw,
            _image_score_text(panel["team"], result),
            518,
            _font(32, bold=True),
            "#071B45",
            max_width=285,
            center_x=panel["score_center"],
        )

    draw.rounded_rectangle(
        (108, 615, 660, 654),
        radius=10,
        fill="#071B45",
        outline="#F4B942",
        width=2,
    )
    _draw_centered(
        draw,
        result["result"].upper(),
        625,
        _font(18, bold=True),
        "#FFFFFF",
        max_width=530,
        center_x=384,
    )

    output_path = Path(
        output_path
        or Path("public") / f"india-match-{result['cricsheet_id']}.jpg"
    )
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


def _load_state():
    if not STATE_PATH.exists():
        return {"start_date": AUTOMATION_START_DATE, "published": {}}

    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise ValueError("Publication state must be a JSON object.")
    start_date = state.get("start_date", AUTOMATION_START_DATE)
    if not isinstance(start_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_date):
        raise ValueError("Publication state start_date must use YYYY-MM-DD.")
    published = state.get("published", {})
    if not isinstance(published, dict):
        raise ValueError("Publication state published field must be a JSON object.")
    return {"start_date": start_date, "published": published}


def _save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = STATE_PATH.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary_path.replace(STATE_PATH)


def _fixture_id(fixture):
    identity = "|".join(
        str(fixture[field])
        for field in ("date", "gender", "opponent", "format", "match")
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]


def _load_fixtures():
    fixtures = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    if not isinstance(fixtures, list):
        raise ValueError("The fixture calendar must be a JSON array.")

    seen_ids = set()
    for fixture in fixtures:
        if not isinstance(fixture, dict):
            raise ValueError("Every fixture calendar entry must be an object.")
        required = ("date", "gender", "opponent", "format", "match", "venue", "series", "source_url")
        if any(not isinstance(fixture.get(field), str) or not fixture[field].strip() for field in required):
            raise ValueError("Every fixture must include its date, teams, format, venue, series, and source.")
        try:
            date.fromisoformat(fixture["date"])
        except ValueError as error:
            raise ValueError(f"Fixture date must use YYYY-MM-DD: {fixture['date']}") from error
        if fixture["gender"] not in {"Men", "Women"}:
            raise ValueError(f"Unsupported fixture team: {fixture['gender']}")
        if fixture["format"] not in {"Test", "ODI", "T20I", "T20"}:
            raise ValueError(f"Unsupported fixture format: {fixture['format']}")
        if not fixture["source_url"].startswith(("https://", "http://")):
            raise ValueError("Fixture source URLs must use HTTP or HTTPS.")
        identifier = _fixture_id(fixture)
        if identifier in seen_ids:
            raise ValueError(f"Duplicate fixture in calendar: {fixture['date']} {fixture['match']}")
        seen_ids.add(identifier)
    return sorted(fixtures, key=lambda fixture: (fixture["date"], fixture["gender"], fixture["match"]))


def _load_prematch_state():
    if not PREMATCH_STATE_PATH.exists():
        return {"published": {}}
    state = json.loads(PREMATCH_STATE_PATH.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("published", {}), dict):
        raise ValueError("Pre-match publication state must contain a published object.")
    return {"published": state.get("published", {})}


def _save_prematch_state(state):
    PREMATCH_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = PREMATCH_STATE_PATH.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary_path.replace(PREMATCH_STATE_PATH)


def build_prematch_caption(fixture):
    team_name = "India Women" if fixture["gender"] == "Women" else "India"
    match_date = date.fromisoformat(fixture["date"]).strftime("%d %B %Y")
    hashtags = ["#TeamIndia", "#Cricket"]
    hashtags.append(
        {"Test": "#TestCricket", "ODI": "#ODI", "T20I": "#T20I", "T20": "#Cricket"}[
            fixture["format"]
        ]
    )
    if fixture["gender"] == "Women":
        hashtags.append("#WomenInBlue")
    return (
        f"UPCOMING MATCH | {team_name} vs {fixture['opponent']}\n"
        f"{fixture['match']} | {fixture['format']} | {fixture['series']}\n"
        f"{match_date} | {fixture['venue']}\n\n"
        f"{' '.join(hashtags)}"
    )


def render_prematch_post(fixture, template_path=TEMPLATE_PATH, output_path=None):
    canvas = Image.open(template_path).convert("RGB")
    if canvas.size != (768, 768):
        raise ValueError("The ZForce live-score template must be 768 x 768 pixels.")
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (103, 207, 665, 333),
        radius=18,
        fill="#071B45",
        outline="#F4B942",
        width=4,
    )
    _draw_centered(
        draw,
        "UPCOMING MATCH",
        238,
        _font(40, bold=True),
        "#FFFFFF",
        max_width=520,
        center_x=384,
    )

    team_name = "INDIA WOMEN" if fixture["gender"] == "Women" else "INDIA"
    panels = (
        {
            "team": team_name,
            "code": "IND",
            "header": (145, 402, 352, 470),
            "header_color": "#073B82",
            "code_center": 91,
            "header_center": 248,
        },
        {
            "team": fixture["opponent"].upper(),
            "code": _team_code(fixture["opponent"]),
            "header": (523, 402, 720, 470),
            "header_color": "#710019",
            "code_center": 484,
            "header_center": 617,
        },
    )
    for panel in panels:
        draw.rectangle(panel["header"], fill=panel["header_color"])
        _draw_centered(
            draw,
            panel["team"],
            420,
            _font(28, bold=True),
            "#FFFFFF",
            max_width=190,
            center_x=panel["header_center"],
        )
        _draw_centered(
            draw,
            panel["code"],
            425,
            _font(20, bold=True),
            "#0A2554",
            max_width=58,
            center_x=panel["code_center"],
        )

    for box in ((45, 488, 342, 579), (426, 488, 723, 579)):
        draw.rectangle(box, fill="#FFFFFF")
    match_date = date.fromisoformat(fixture["date"]).strftime("%d %b %Y").upper()
    _draw_centered(
        draw,
        match_date,
        518,
        _font(28, bold=True),
        "#071B45",
        max_width=280,
        center_x=193,
    )
    _draw_centered(
        draw,
        f"{fixture['match']} | {fixture['format']}",
        500,
        _font(20, bold=True),
        "#071B45",
        max_width=280,
        center_x=575,
    )
    _draw_centered(
        draw,
        fixture["venue"].upper(),
        537,
        _font(24, bold=True),
        "#071B45",
        max_width=280,
        center_x=575,
    )

    fixture_id = _fixture_id(fixture)
    output_path = Path(
        output_path or Path("public") / f"india-upcoming-{fixture_id}.jpg"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="JPEG", quality=92, optimize=True)


def prepare_prematches(today=None):
    today = today or datetime.now(INDIA_TIMEZONE).date()
    target_date = (today + timedelta(days=1)).isoformat()
    fixtures = _load_fixtures()
    state = _load_prematch_state()
    pending = [
        fixture
        for fixture in fixtures
        if fixture["date"] == target_date
        and _fixture_id(fixture) not in state["published"]
    ]

    for fixture in pending:
        fixture["fixture_id"] = _fixture_id(fixture)
        fixture["caption"] = build_prematch_caption(fixture)
        fixture["image_path"] = (
            Path("public") / f"india-upcoming-{fixture['fixture_id']}.jpg"
        ).as_posix()
        render_prematch_post(fixture, output_path=fixture["image_path"])

    PREMATCH_PREPARED_PATH.write_text(
        json.dumps(pending, indent=2),
        encoding="utf-8",
    )
    if pending:
        print(f"Prepared {len(pending)} India match announcement(s) for {target_date}.")
        for fixture in pending:
            print(fixture["caption"])
    else:
        print(f"No unpublished India fixtures are scheduled for {target_date}.")
    _write_action_output(bool(pending))


def prepare():
    state = _load_state()
    api_key = os.environ.get("CRICKETDATA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "Set CRICKETDATA_API_KEY in GitHub Actions secrets."
        )
    completed_matches = find_cricketdata_final_matches(
        api_key, state["start_date"]
    )
    published_signatures = _published_signatures(state)
    pending_matches = [
        match
        for match in completed_matches
        if match["match_key"] not in state["published"]
        and _result_signature(match) not in published_signatures
    ]

    for match in pending_matches:
        match["caption"] = build_caption(match)
        match["image_path"] = (
            Path("public") / f"india-match-{match['cricsheet_id']}.jpg"
        ).as_posix()
        render_post(match, output_path=match["image_path"])

    PREPARED_PATH.write_text(
        json.dumps(pending_matches, indent=2),
        encoding="utf-8",
    )
    if pending_matches:
        print(f"Prepared {len(pending_matches)} India international result(s).")
        for match in pending_matches:
            print(match["caption"])
    else:
        print("No unpublished India international results are available.")
    _write_action_output(bool(pending_matches))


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
    if not PREPARED_PATH.exists():
        raise FileNotFoundError("The prepared match list is missing.")
    prepared_matches = json.loads(PREPARED_PATH.read_text(encoding="utf-8"))
    if not isinstance(prepared_matches, list):
        raise ValueError("The prepared match list must be a JSON array.")
    if not prepared_matches:
        print("There are no prepared results to publish.")
        return

    state = _load_state()
    published_signatures = _published_signatures(state)
    api_base = f"https://graph.facebook.com/{api_version}"
    encoded_user_id = urllib.parse.quote(user_id, safe="")
    repository_root = Path.cwd().resolve()

    for result in prepared_matches:
        match_key = result.get("match_key")
        if not isinstance(match_key, str) or not match_key:
            raise ValueError("Prepared result is missing its Cricsheet match ID.")
        signature = _result_signature(result)
        if match_key in state["published"] or signature in published_signatures:
            print(f"Skipping already-published match {match_key}.")
            continue

        requested_image_path = Path(result.get("image_path", ""))
        if requested_image_path.is_absolute():
            raise ValueError("Prepared image paths must be relative to the repository.")
        try:
            image_path = requested_image_path.resolve(strict=True)
            image_relative_path = image_path.relative_to(repository_root).as_posix()
        except (OSError, ValueError) as error:
            raise FileNotFoundError("A prepared result image is missing from the repository.") from error
        if not image_path.is_file() or not image_relative_path.startswith("public/"):
            raise ValueError("Prepared result images must be files in the public directory.")

        image_url = (
            f"https://raw.githubusercontent.com/{repository}/"
            f"{urllib.parse.quote(branch, safe='')}/"
            f"{urllib.parse.quote(image_relative_path, safe='/')}"
        )
        _wait_for_public_image(image_url)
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

        state["published"][match_key] = {
            "cricsheet_id": result["cricsheet_id"],
            "instagram_media_id": media_id,
            "result_signature": signature,
            "source": "CricketData",
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
        published_signatures.add(signature)
        _save_state(state)
        print(f"Published match {match_key} as Instagram media {media_id}.")


def publish_prematches():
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
    if not PREMATCH_PREPARED_PATH.exists():
        raise FileNotFoundError("The prepared pre-match list is missing.")

    prepared = json.loads(PREMATCH_PREPARED_PATH.read_text(encoding="utf-8"))
    if not isinstance(prepared, list):
        raise ValueError("The prepared pre-match list must be a JSON array.")
    if not prepared:
        print("There are no prepared match announcements to publish.")
        return

    state = _load_prematch_state()
    api_base = f"https://graph.facebook.com/{api_version}"
    encoded_user_id = urllib.parse.quote(user_id, safe="")
    repository_root = Path.cwd().resolve()
    for fixture in prepared:
        fixture_id = fixture.get("fixture_id")
        if not isinstance(fixture_id, str) or not re.fullmatch(r"[a-f0-9]{20}", fixture_id):
            raise ValueError("Prepared fixture is missing a valid fixture ID.")
        if fixture_id in state["published"]:
            print(f"Skipping already-published fixture {fixture_id}.")
            continue

        requested_image_path = Path(fixture.get("image_path", ""))
        if requested_image_path.is_absolute():
            raise ValueError("Prepared announcement image paths must be relative to the repository.")
        try:
            image_path = requested_image_path.resolve(strict=True)
            image_relative_path = image_path.relative_to(repository_root).as_posix()
        except (OSError, ValueError) as error:
            raise FileNotFoundError("A prepared announcement image is missing from the repository.") from error
        if not image_path.is_file() or not image_relative_path.startswith("public/"):
            raise ValueError("Prepared announcement images must be files in the public directory.")

        image_url = (
            f"https://raw.githubusercontent.com/{repository}/"
            f"{urllib.parse.quote(branch, safe='')}/"
            f"{urllib.parse.quote(image_relative_path, safe='/')}"
        )
        _wait_for_public_image(image_url)
        container = _meta_post(
            api_base,
            f"{encoded_user_id}/media",
            {
                "image_url": image_url,
                "caption": fixture["caption"],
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

        state["published"][fixture_id] = {
            "date": fixture["date"],
            "gender": fixture["gender"],
            "opponent": fixture["opponent"],
            "format": fixture["format"],
            "match": fixture["match"],
            "instagram_media_id": media_id,
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
        _save_prematch_state(state)
        print(f"Published fixture {fixture_id} as Instagram media {media_id}.")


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
    parser.add_argument(
        "command",
        choices=(
            "prepare",
            "publish",
            "prepare-prematches",
            "publish-prematches",
            "test-publish",
        ),
    )
    args = parser.parse_args()

    if args.command == "prepare":
        prepare()
    elif args.command == "publish":
        publish()
    elif args.command == "prepare-prematches":
        prepare_prematches()
    elif args.command == "publish-prematches":
        publish_prematches()
    else:
        publish_test_post()


if __name__ == "__main__":
    main()
