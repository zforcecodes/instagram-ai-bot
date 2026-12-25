import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from scripts.match_post import (
    _image_score_text,
    _is_india_international,
    build_caption,
    find_final_matches,
    prepare,
    publish_test_post,
    render_post,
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
        self.assertIn("Cricsheet.org", caption)
        self.assertIn("https://cricsheet.org/licensing/", caption)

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
            with (
                patch("scripts.match_post.STATE_PATH", state_path),
                patch("scripts.match_post.PREPARED_PATH", prepared_path),
                patch("scripts.match_post.ARCHIVE_URLS", ("male", "female")),
                patch(
                    "scripts.match_post._download_archive",
                    return_value=archive,
                ),
                patch("scripts.match_post.render_post") as render,
            ):
                prepare()

            prepared = json.loads(prepared_path.read_text(encoding="utf-8"))

        self.assertEqual([match["match_key"] for match in prepared], ["new"])
        self.assertEqual(render.call_count, 1)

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
