import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from scripts.match_post import (
    _image_score_text,
    _fixture_id,
    _is_india_international,
    build_caption,
    build_prematch_caption,
    find_cricketdata_final_matches,
    find_final_matches,
    prepare,
    prepare_prematches,
    publish_prematches,
    publish_test_post,
    render_post,
    render_prematch_post,
)


def make_match(
    outcome=True,
    match_type="T20",
    gender="male",
    team_type="international",
    teams=None,
    date="2026-12-24",
):
    teams = teams or ["India", "Sri Lanka"]
    match_outcome = (
        {"winner": teams[0], "by": {"runs": 12}}
        if outcome is True
        else None if outcome is False else outcome
    )
    return {
        "info": {
            "dates": [date],
            "event": {"name": "Sri Lanka tour of India", "match_number": 2},
            "gender": gender,
            "match_type": match_type,
            "team_type": team_type,
            "outcome": match_outcome,
            "teams": teams,
            "venue": "Barabati Stadium, Cuttack",
        },
        "innings": [
            {
                "team": "India",
                "overs": [
                    {
                        "over": 0,
                        "deliveries": [
                            {"runs": {"total": 4}},
                            {
                                "runs": {"total": 1},
                                "wickets": [{"kind": "caught"}],
                            },
                        ],
                    }
                ],
            },
            {
                "team": "Sri Lanka",
                "overs": [
                    {
                        "over": 0,
                        "deliveries": [
                            {"runs": {"total": 2}},
                            {"runs": {"total": 3}},
                        ],
                    }
                ],
            },
        ],
    }


def make_archive(*matches):
    contents = io.BytesIO()
    with zipfile.ZipFile(contents, "w") as archive:
        for name, match in matches:
            archive.writestr(name, json.dumps(match))
    return contents.getvalue()


class MatchPostTests(unittest.TestCase):
    def test_selects_men_and_women_international_formats_only(self):
        for match_type in ("Test", "ODI", "T20"):
            self.assertTrue(
                _is_india_international(make_match(match_type=match_type))
            )
        self.assertTrue(_is_india_international(make_match(gender="female")))

        domestic = make_match()
        domestic["info"]["team_type"] = "club"
        self.assertFalse(_is_india_international(domestic))
        self.assertFalse(
            _is_india_international(make_match(match_type="MDM"))
        )
        self.assertFalse(
            _is_india_international(make_match(match_type="IT20"))
        )
        self.assertFalse(
            _is_india_international(
                make_match(teams=["Sri Lanka", "Australia"])
            )
        )

    def test_extracts_scores_caption_and_credits_for_completed_match(self):
        archive = make_archive(("1539444.json", make_match()))
        results = find_final_matches([archive])

        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result["match_key"], "1539444")
        self.assertEqual(result["match_type"], "T20I")
        self.assertEqual(
            result["scores"]["India"],
            [{"runs": 5, "wickets": 1, "overs": "0.2"}],
        )
        self.assertEqual(
            result["scores"]["Sri Lanka"],
            [{"runs": 5, "wickets": 0, "overs": "0.2"}],
        )
        caption = build_caption(result)
        self.assertIn("India won by 12 runs", caption)
        self.assertIn("CricketData.org", caption)

    def test_test_match_preserves_multiple_innings_and_draw(self):
        match = make_match(match_type="Test", outcome={"result": "draw"})
        match["innings"].append(
            {
                "team": "India",
                "overs": [
                    {
                        "over": 0,
                        "deliveries": [
                            {"runs": {"total": 4}},
                            {"runs": {"total": 4}},
                            {"runs": {"total": 4}},
                            {"runs": {"total": 4}},
                            {"runs": {"total": 4}},
                            {"runs": {"total": 4}},
                        ],
                    }
                ],
            }
        )
        result = find_final_matches([make_archive(("test.json", match))])[0]

        self.assertEqual(result["result"], "Match drawn")
        self.assertEqual(
            [score["runs"] for score in result["scores"]["India"]],
            [5, 24],
        )
        self.assertEqual(_image_score_text("India", result), "5/1 & 24/0")
        self.assertIn("India 5/1 & 24/0", build_caption(result))

    def test_ignores_unfinished_and_pre_start_date_matches(self):
        unfinished = make_match(outcome=False)
        before_start = make_match(date="2026-12-19")
        archive = make_archive(
            ("unfinished.json", unfinished),
            ("older.json", before_start),
        )
        self.assertEqual(find_final_matches([archive]), [])

    def test_prepare_skips_previously_published_match_ids(self):
        archive = make_archive(
            ("already.json", make_match()),
            ("new.json", make_match(date="2026-12-25")),
        )
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "published.json"
            prepared_path = Path(directory) / "prepared.json"
            state_path.write_text(
                json.dumps(
                    {
                        "start_date": "2026-12-24",
                        "published": {
                            "cricbuzz-151657": {
                                "instagram_media_id": "123",
                                "result_signature": (
                                    "2026-12-24|male|T20I|india|sri lanka"
                                ),
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            completed = find_final_matches([archive], start_date="2026-12-24")
            with (
                patch("scripts.match_post.STATE_PATH", state_path),
                patch("scripts.match_post.PREPARED_PATH", prepared_path),
                patch(
                    "scripts.match_post.find_cricketdata_final_matches",
                    return_value=completed,
                ),
                patch("scripts.match_post.render_post") as render,
                patch.dict(
                    os.environ,
                    {"CRICKETDATA_API_KEY": "test-key"},
                ),
            ):
                prepare()

            prepared = json.loads(prepared_path.read_text(encoding="utf-8"))

        self.assertEqual([match["match_key"] for match in prepared], ["new"])
        self.assertEqual(render.call_count, 1)

    def test_cricketdata_finds_completed_senior_india_matches(self):
        completed = {
            "id": "india-sri-lanka",
            "name": "India vs Sri Lanka, 3rd T20I",
            "matchType": "t20",
            "status": "India won by 17 runs",
            "venue": "Pune",
            "date": "2026-12-27",
            "teams": ["India", "Sri Lanka"],
            "score": [
                {"r": 259, "w": 6, "o": 20, "inning": "india Inning 1"},
                {
                    "r": 242,
                    "w": 10,
                    "o": 19.4,
                    "inning": "India,Sri Lanka Inning 1",
                },
            ],
            "matchEnded": True,
        }
        with patch(
            "scripts.match_post._cricketdata_request",
            side_effect=[[completed], []],
        ):
            results = find_cricketdata_final_matches(
                "test-key", start_date="2026-12-24"
            )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["result"], "India won by 17 runs")
        self.assertEqual(results[0]["scores"]["India"][0]["runs"], 259)
        self.assertEqual(results[0]["scores"]["Sri Lanka"][0]["runs"], 242)

    def test_cricketdata_excludes_under_19_and_unfinished_matches(self):
        unfinished = {
            "id": "unfinished",
            "name": "India vs Sri Lanka",
            "matchType": "t20",
            "date": "2026-12-27",
            "teams": ["India", "Sri Lanka"],
            "matchEnded": False,
        }
        under_19 = {
            "id": "u19",
            "name": "India Women U19 vs Sri Lanka Women U19",
            "matchType": "t20",
            "date": "2026-12-27",
            "teams": ["India Women U19", "Sri Lanka Women U19"],
            "matchEnded": True,
        }
        with patch(
            "scripts.match_post._cricketdata_request",
            side_effect=[[unfinished, under_19], []],
        ):
            results = find_cricketdata_final_matches(
                "test-key", start_date="2026-12-24"
            )
        self.assertEqual(results, [])

    def test_renders_result_on_supplied_square_template(self):
        result = find_final_matches([make_archive(("result.json", make_match()))])[0]
        template_path = Path("assets/zforce-live-score-template.png")
        original_template = template_path.read_bytes()

        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "result.jpg"
            render_post(result, output_path=image_path)
            with Image.open(image_path) as image:
                self.assertEqual(image.size, (768, 768))
                self.assertEqual(image.format, "JPEG")

        self.assertEqual(template_path.read_bytes(), original_template)

    def test_prepares_tomorrows_fixture_once_from_calendar(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared_path = Path(directory) / "prepared.json"
            state_path = Path(directory) / "state.json"
            image_path = Path(directory) / "india-upcoming.jpg"
            with (
                patch("scripts.match_post.FIXTURE_PATH", Path("data/india-fixtures-2026-2027.json")),
                patch("scripts.match_post.PREMATCH_PREPARED_PATH", prepared_path),
                patch("scripts.match_post.PREMATCH_STATE_PATH", state_path),
                patch("scripts.match_post.render_prematch_post") as render,
                patch("scripts.match_post._write_action_output") as action_output,
            ):
                prepare_prematches(date.fromisoformat("2026-12-25"))
                prepared = json.loads(prepared_path.read_text(encoding="utf-8"))

            self.assertEqual(len(prepared), 1)
            self.assertEqual(prepared[0]["date"], "2026-12-26")
            self.assertEqual(prepared[0]["opponent"], "South Africa")
            self.assertEqual(prepared[0]["gender"], "Women")
            self.assertIn("India Women vs South Africa", prepared[0]["caption"])
            self.assertIn("Benoni", prepared[0]["caption"])
            render.assert_called_once()
            action_output.assert_called_once_with(True)

    def test_does_not_prepare_a_fixture_on_its_match_date(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared_path = Path(directory) / "prepared.json"
            state_path = Path(directory) / "state.json"
            with (
                patch("scripts.match_post.FIXTURE_PATH", Path("data/india-fixtures-2026-2027.json")),
                patch("scripts.match_post.PREMATCH_PREPARED_PATH", prepared_path),
                patch("scripts.match_post.PREMATCH_STATE_PATH", state_path),
                patch("scripts.match_post.render_prematch_post") as render,
                patch("scripts.match_post._write_action_output") as action_output,
            ):
                prepare_prematches(date.fromisoformat("2026-12-26"))
                prepared = json.loads(prepared_path.read_text(encoding="utf-8"))

            self.assertEqual(
                [fixture["date"] for fixture in prepared],
                ["2026-12-27"],
            )
            render.assert_called_once()
            action_output.assert_called_once_with(True)

    def test_skips_fixture_already_in_publication_state(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared_path = Path(directory) / "prepared.json"
            state_path = Path(directory) / "state.json"
            with patch("scripts.match_post.FIXTURE_PATH", Path("data/india-fixtures-2026-2027.json")):
                fixture_id = _fixture_id(
                    next(
                        fixture
                        for fixture in json.loads(
                            Path("data/india-fixtures-2026-2027.json").read_text(
                                encoding="utf-8"
                            )
                        )
                        if fixture["date"] == "2026-12-26"
                    )
                )
            state_path.write_text(
                json.dumps({"published": {fixture_id: {"instagram_media_id": "123"}}}),
                encoding="utf-8",
            )
            with (
                patch("scripts.match_post.FIXTURE_PATH", Path("data/india-fixtures-2026-2027.json")),
                patch("scripts.match_post.PREMATCH_PREPARED_PATH", prepared_path),
                patch("scripts.match_post.PREMATCH_STATE_PATH", state_path),
                patch("scripts.match_post.render_prematch_post") as render,
                patch("scripts.match_post._write_action_output") as action_output,
            ):
                prepare_prematches(date.fromisoformat("2026-12-25"))
                prepared = json.loads(prepared_path.read_text(encoding="utf-8"))

            self.assertEqual(prepared, [])
            render.assert_not_called()
            action_output.assert_called_once_with(False)

    def test_renders_upcoming_match_on_supplied_template(self):
        fixture = {
            "date": "2026-12-26",
            "gender": "Women",
            "opponent": "South Africa",
            "format": "T20I",
            "match": "1 T20I",
            "venue": "Benoni",
            "series": "India Women tour of South Africa",
            "source_url": "https://example.test/fixtures",
        }
        template_path = Path("assets/zforce-live-score-template.png")
        original_template = template_path.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "announcement.jpg"
            render_prematch_post(fixture, output_path=image_path)
            with Image.open(image_path) as image:
                self.assertEqual(image.size, (768, 768))
                self.assertEqual(image.format, "JPEG")
        self.assertEqual(template_path.read_bytes(), original_template)
        self.assertIn("26 December 2026", build_prematch_caption(fixture))

    @patch("scripts.match_post._wait_for_public_image")
    @patch("scripts.match_post._meta_post")
    def test_publishes_a_match_announcement_once(self, meta_post, wait_for_image):
        meta_post.side_effect = [{"id": "container-id"}, {"id": "media-id"}]
        with tempfile.TemporaryDirectory() as directory:
            prepared_path = Path(directory) / "prepared.json"
            state_path = Path(directory) / "state.json"
            fixture = {
                "fixture_id": "a" * 20,
                "date": "2026-12-26",
                "gender": "Women",
                "opponent": "South Africa",
                "format": "T20I",
                "match": "1 T20I",
                "caption": "UPCOMING MATCH | India Women vs South Africa",
                "image_path": "public/india-match-151657.jpg",
            }
            prepared_path.write_text(json.dumps([fixture]), encoding="utf-8")
            state_path.write_text(json.dumps({"published": {}}), encoding="utf-8")
            with (
                patch("scripts.match_post.PREMATCH_PREPARED_PATH", prepared_path),
                patch("scripts.match_post.PREMATCH_STATE_PATH", state_path),
                patch.dict(
                    os.environ,
                    {
                        "INSTAGRAM_USER_ID": "17841452844516901",
                        "INSTAGRAM_ACCESS_TOKEN": "test-token",
                        "GITHUB_REPOSITORY": "zforcecodes/instagram-ai-bot",
                        "GITHUB_REF_NAME": "main",
                        "META_GRAPH_API_VERSION": "v23.0",
                    },
                ),
            ):
                publish_prematches()
                publish_prematches()
            state = json.loads(state_path.read_text(encoding="utf-8"))

        self.assertEqual(
            state["published"]["a" * 20]["instagram_media_id"],
            "media-id",
        )
        self.assertEqual(meta_post.call_count, 2)
        self.assertEqual(wait_for_image.call_count, 1)

    @patch("scripts.match_post._wait_for_public_image")
    @patch("scripts.match_post._meta_post")
    def test_publishes_a_clearly_labeled_test_post(
        self, meta_post, wait_for_image
    ):
        meta_post.side_effect = [{"id": "container-id"}, {"id": "media-id"}]
        with patch.dict(
            os.environ,
            {
                "INSTAGRAM_USER_ID": "17841452844516901",
                "INSTAGRAM_ACCESS_TOKEN": "test-token",
                "GITHUB_REPOSITORY": "zforcecodes/instagram-ai-bot",
                "GITHUB_REF_NAME": "main",
                "META_GRAPH_API_VERSION": "v23.0",
                "INSTAGRAM_TEST_IMAGE_PATH": "assets/zforce-logo.jpeg",
                "INSTAGRAM_TEST_CAPTION": "TEST POST - Please ignore.",
            },
        ):
            publish_test_post()

        image_url = (
            "https://raw.githubusercontent.com/zforcecodes/instagram-ai-bot/"
            "main/assets/zforce-logo.jpeg"
        )
        wait_for_image.assert_called_once_with(image_url)
        self.assertEqual(
            meta_post.call_args_list[0].args[:2],
            (
                "https://graph.facebook.com/v23.0",
                "17841452844516901/media",
            ),
        )
        self.assertEqual(
            meta_post.call_args_list[0].args[2]["caption"],
            "TEST POST - Please ignore.",
        )
        self.assertEqual(
            meta_post.call_args_list[1].args[1],
            "17841452844516901/media_publish",
        )


if __name__ == "__main__":
    unittest.main()
