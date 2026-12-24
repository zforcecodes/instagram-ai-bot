import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from scripts.match_post import (
    MATCH_KEY,
    _is_target_match,
    build_caption,
    find_final_match,
    publish_test_post,
    render_post,
)


def make_match(outcome=True):
    match = {
        "info": {
            "dates": ["2026-12-24"],
            "event": {"name": "Sri Lanka tour of India", "match_number": 2},
            "gender": "male",
            "match_type": "IT20",
            "outcome": (
                {"winner": "India", "by": {"runs": 12}} if outcome else None
            ),
            "teams": ["India", "Sri Lanka"],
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
    return match


class MatchPostTests(unittest.TestCase):
    def test_matches_only_the_requested_completed_fixture(self):
        self.assertTrue(_is_target_match(make_match()))
        wrong_date = make_match()
        wrong_date["info"]["dates"] = ["2026-12-25"]
        self.assertFalse(_is_target_match(wrong_date))

    def test_extracts_final_scores_and_caption_credit(self):
        match = make_match()
        archive = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
        archive.close()
        try:
            with zipfile.ZipFile(archive.name, "w") as zipped:
                zipped.writestr("fixture.json", json.dumps(match))
            result = find_final_match(Path(archive.name).read_bytes())
        finally:
            Path(archive.name).unlink()

        self.assertEqual(result["match_key"], MATCH_KEY)
        self.assertEqual(result["scores"]["India"], {"runs": 5, "wickets": 1})
        self.assertEqual(result["scores"]["Sri Lanka"], {"runs": 5, "wickets": 0})
        caption = build_caption(result)
        self.assertIn("India won by 12 runs", caption)
        self.assertIn("Cricsheet.org", caption)
        self.assertIn("https://cricsheet.org/licensing/", caption)

    def test_ignores_unfinished_fixtures(self):
        match = make_match(outcome=False)
        archive = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
        archive.close()
        try:
            with zipfile.ZipFile(archive.name, "w") as zipped:
                zipped.writestr("fixture.json", json.dumps(match))
            self.assertIsNone(find_final_match(Path(archive.name).read_bytes()))
        finally:
            Path(archive.name).unlink()

    def test_renders_instagram_square_with_supplied_logo(self):
        match = make_match()
        archive = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
        archive.close()
        try:
            with zipfile.ZipFile(archive.name, "w") as zipped:
                zipped.writestr("fixture.json", json.dumps(match))
            result = find_final_match(Path(archive.name).read_bytes())
        finally:
            Path(archive.name).unlink()

        with tempfile.TemporaryDirectory() as directory:
            logo_path = Path(directory) / "logo.jpeg"
            image_path = Path(directory) / "result.jpg"
            Image.new("RGB", (200, 200), "white").save(logo_path)
            render_post(result, logo_path, image_path)
            with Image.open(image_path) as image:
                self.assertEqual(image.size, (1080, 1080))
                self.assertEqual(image.format, "JPEG")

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
        self.assertEqual(meta_post.call_args_list[0].args[:2], (
            "https://graph.facebook.com/v23.0",
            "17841452844516901/media",
        ))
        self.assertEqual(
            meta_post.call_args_list[0].args[2]["caption"],
            "TEST POST - Please ignore.",
        )
        self.assertEqual(meta_post.call_args_list[1].args[1], "17841452844516901/media_publish")


if __name__ == "__main__":
    unittest.main()
