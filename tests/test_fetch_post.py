"""Run with: python -m unittest discover tests   (no Apify token or network needed)"""
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import fetch_post as fp

SRT = "1\n00:00:00,000 --> 00:00:02,000\nTwo cups oats\n\n2\n00:00:02,000 --> 00:00:04,000\nTwo cups oats\nthen <i>stir</i>\n"


class Links(unittest.TestCase):
    def test_supported(self):
        yt = ("youtube", "dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        for link in ("https://youtu.be/dQw4w9WgXcQ?si=x", "https://m.youtube.com/watch?v=dQw4w9WgXcQ&t=3",
                     "youtube.com/shorts/dQw4w9WgXcQ"):
            self.assertEqual(fp.parse_link(link), yt)
        reel = ("instagram", "AbC-1_x", "https://www.instagram.com/reel/AbC-1_x/")
        for link in ("https://www.instagram.com/reel/AbC-1_x/?igsh=1", "https://instagram.com/reels/AbC-1_x",
                     "https://www.instagram.com/somecook/reel/AbC-1_x/"):
            self.assertEqual(fp.parse_link(link), reel)
        self.assertEqual(fp.parse_link("https://www.instagram.com/p/AbC/")[2], "https://www.instagram.com/p/AbC/")

    def test_rejected(self):
        for link in ("https://www.instagram.com/somecook/",
                     "https://youtube.com/@cook", "https://example.com/reel/abc/", "https://youtu.be/../../x"):
            with self.assertRaises(fp.FetchError):
                fp.parse_link(link)


    def test_share_links_are_resolved(self):
        for final, expected in (("https://www.instagram.com/reel/AbC/?x=1", "AbC"),
                                ("https://www.instagram.com/share/abc", None)):
            answer = mock.MagicMock()
            answer.__enter__.return_value.geturl.return_value = final
            with mock.patch("urllib.request.urlopen", return_value=answer) as urlopen:
                if expected:
                    self.assertEqual(fp.parse_link("https://www.instagram.com/share/abc")[1], expected)
                else:
                    with self.assertRaises(fp.FetchError):
                        fp.parse_link("https://www.instagram.com/share/abc")
            self.assertFalse(urlopen.call_args[0][0].has_header("Authorization"))


class Fetching(unittest.TestCase):
    def run_main(self, answers, *args):
        """Run main() with canned HTTP answers; returns (exit code, source.md or None, requests)."""
        sent = []

        def urlopen(request, timeout):
            sent.append(request)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

        with tempfile.TemporaryDirectory() as tmp, mock.patch("urllib.request.urlopen", urlopen), \
                mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()) as err:
            code = fp.main([*args, "--out", tmp])
            self.stderr = err.getvalue()
            found = list(Path(tmp).glob("*/source.md"))
            self.videos = [p.read_bytes() for p in Path(tmp).glob("*/video.mp4")]
            return code, found[0].read_text() if found else None, sent

    def test_youtube_prefers_english_subtitles(self):
        code, text, sent = self.run_main(
            [[{"title": "Oats", "text": "desc", "subtitles": [
                {"language": "de", "srt": "1\nHafer"}, {"language": "en", "type": "auto_generated", "srt": SRT}]}]],
            "https://youtu.be/dQw4w9WgXcQ")
        self.assertEqual(code, 0)
        self.assertIn("Two cups oats\nthen stir", text)
        self.assertNotIn("Hafer", text)
        self.assertIn("maxTotalChargeUsd=0.5", sent[0].full_url)

    def test_youtube_transcript_fallback(self):
        _, text, _ = self.run_main(
            [[{"title": "Oats", "transcriptionUrl": "https://api.apify.com/v2/key-value-stores/a/records/b"}],
             b"spoken words"], "https://youtu.be/dQw4w9WgXcQ")
        self.assertIn("spoken words", text)

    def test_reel_with_video(self):
        code, text, sent = self.run_main(
            [[{"caption": "my recipe", "transcript": "hello", "downloadedVideo": "https://api.apify.com/v2/x"}], b"mp4"],
            "https://www.instagram.com/reel/AbC/", "--video")
        self.assertEqual((code, self.videos), (0, [b"mp4"]))
        self.assertIn("my recipe", text)
        self.assertTrue(json.loads(sent[0].data)["includeDownloadedVideo"])

    def test_photo_post_uses_caption_only(self):
        _, text, sent = self.run_main([[{"type": "Sidecar", "caption": "carousel"}]], "https://www.instagram.com/p/AbC/")
        self.assertIn("carousel", text)
        self.assertEqual(len(sent), 1)

    def test_video_post_gets_transcript(self):
        _, text, sent = self.run_main([[{"type": "Video"}], [{"caption": "c", "transcript": "spoken"}]],
                                      "https://www.instagram.com/p/AbC/")
        self.assertIn("spoken", text)
        self.assertEqual(json.loads(sent[1].data)["username"], ["https://www.instagram.com/reel/AbC/"])

    def test_token_only_goes_to_apify(self):
        code, _, sent = self.run_main([[{"downloadedVideo": "https://evil.example/v.mp4"}]],
                                      "https://www.instagram.com/reel/AbC/", "--video")
        self.assertEqual((code, len(sent)), (1, 1))

    def test_errors_are_readable(self):
        denied = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b'{"error":{"message":"bad token"}}'))
        for answer, words in ((denied, "bad token"), ([], "returned nothing"),
                              ([{"error": "no_items", "errorDescription": "Private"}], "Private")):
            code, text, _ = self.run_main([answer], "https://www.instagram.com/reel/AbC/")
            self.assertEqual((code, text), (1, None))
            self.assertIn(words, self.stderr)


if __name__ == "__main__":
    unittest.main()
