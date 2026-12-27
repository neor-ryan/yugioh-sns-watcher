import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import drafter  # noqa: E402
import main  # noqa: E402
import notifier  # noqa: E402
import youtube  # noqa: E402
from drafter import Draft, DraftResult  # noqa: E402
from sources import Item  # noqa: E402

SETTINGS = main.load_settings()


class StaffDispatchTest(unittest.TestCase):
    def setUp(self):
        self.item = Item(
            "x",
            "1234567890",
            "新規カード公開",
            "本文テスト",
            "https://x.com/YuGiOh_OCG_INFO/status/1234567890",
        )
        self.result = DraftResult(
            importance=80,
            summary="新規カードが公開されました",
            category="新規カード",
            drafts=[Draft("たたき台", "新規カード公開！\nhttps://x.com/YuGiOh_OCG_INFO/status/1234567890")],
            points=["「テストカード」収録", "10/31発売"],
        )
        self.video = youtube.Video(
            id="abc123",
            title="【#遊戯王】テスト動画【#ガチネタ】#999",
            published="2025-01-01T00:00:00Z",
            duration=1200,
            views=1000,
        )
        self.highlight = youtube.Highlight(120, "both", 0.05, [])
        self.scene_url = "https://youtu.be/abc123?t=115"
        self.promo_result = drafter.PromoResult(
            scene="逆転のドロー",
            drafts=[Draft("標準", "過去動画テスト\nhttps://youtu.be/abc123?t=115")],
        )

    def test_unset_env_skips_http(self):
        cases = [
            {},
            {"STAFF_DISPATCH_REPO": "example/private-repo"},
            {"STAFF_REPO_TOKEN": "dummy-token"},
            {"STAFF_DISPATCH_REPO": "   ", "STAFF_REPO_TOKEN": "dummy-token"},
        ]
        for env in cases:
            with self.subTest(env=env):
                with patch.dict(os.environ, env, clear=True):
                    with patch.object(notifier.requests, "post") as mock_post:
                        self.assertFalse(notifier.dispatch_staff_inbox({"kind": "news"}))
                        mock_post.assert_not_called()

    def test_dispatch_sends_expected_request(self):
        resp = MagicMock(status_code=204, text="")
        env = {
            "STAFF_DISPATCH_REPO": "example/private-repo",
            "STAFF_REPO_TOKEN": "dummy-token",
        }
        payload = {"kind": "news", "summary": "テスト"}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(notifier.requests, "post", return_value=resp) as mock_post:
                self.assertTrue(notifier.dispatch_staff_inbox(payload))
                mock_post.assert_called_once_with(
                    "https://api.github.com/repos/example/private-repo/dispatches",
                    headers={
                        "Authorization": "Bearer dummy-token",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                    },
                    json={"event_type": "sns-draft", "client_payload": payload},
                    timeout=10,
                )

    def test_notify_item_sends_discord_and_dispatches(self):
        discord_resp = MagicMock(status_code=204, text="")
        dispatch_resp = MagicMock(status_code=204, text="")
        env = {
            "DISCORD_WEBHOOK_URL": "https://discord.example/webhook",
            "STAFF_DISPATCH_REPO": "example/private-repo",
            "STAFF_REPO_TOKEN": "dummy-token",
        }
        with patch.dict(os.environ, env, clear=True):
            with patch.object(notifier.requests, "post", side_effect=[discord_resp, dispatch_resp]) as mock_post:
                notifier.notify_item(self.item, self.result, SETTINGS)
                self.assertEqual(mock_post.call_count, 2)
                self.assertEqual(mock_post.call_args_list[0].args[0], "https://discord.example/webhook")
                dispatch_call = mock_post.call_args_list[1]
                self.assertEqual(
                    dispatch_call.args[0],
                    "https://api.github.com/repos/example/private-repo/dispatches",
                )
                body = dispatch_call.kwargs["json"]
                self.assertEqual(body["event_type"], "sns-draft")
                cp = body["client_payload"]
                self.assertEqual(cp["kind"], "news")
                self.assertEqual(cp["id"], "news_1234567890")
                self.assertEqual(cp["category"], "新規カード")
                self.assertEqual(cp["importance"], "80")
                self.assertEqual(cp["summary"], "新規カードが公開されました")
                self.assertEqual(cp["source_url"], self.item.url)
                self.assertEqual(cp["points"], ["「テストカード」収録", "10/31発売"])
                self.assertEqual(cp["draft_text"], self.result.drafts[0].text)

    def test_notify_item_sanitizes_url_id(self):
        site_item = Item(
            "site",
            "https://www.yugioh-card.com/japan/event/limitregulation/?list=202610",
            "制限改訂",
            "本文",
            "https://www.yugioh-card.com/japan/event/limitregulation/?list=202610",
        )
        env = {
            "DISCORD_WEBHOOK_URL": "https://discord.example/webhook",
            "STAFF_DISPATCH_REPO": "example/private-repo",
            "STAFF_REPO_TOKEN": "dummy-token",
        }
        with patch.dict(os.environ, env, clear=True):
            with patch.object(notifier, "send") as mock_send:
                with patch.object(notifier, "dispatch_staff_inbox", return_value=True) as mock_dispatch:
                    notifier.notify_item(site_item, self.result, SETTINGS)
                    mock_send.assert_called()
                    cp = mock_dispatch.call_args.args[0]
                    self.assertTrue(cp["id"].startswith("news_"))
                    self.assertNotIn("/", cp["id"])
                    self.assertNotIn(":", cp["id"])
                    self.assertNotIn("?", cp["id"])
                    self.assertLessEqual(len(cp["id"]), 32)

    def test_notify_promo_sends_discord_and_dispatches(self):
        discord_resp = MagicMock(status_code=204, text="")
        dispatch_resp = MagicMock(status_code=204, text="")
        env = {
            "DISCORD_WEBHOOK_URL": "https://discord.example/webhook",
            "STAFF_DISPATCH_REPO": "example/private-repo",
            "STAFF_REPO_TOKEN": "dummy-token",
        }
        with patch.dict(os.environ, env, clear=True):
            with patch.object(notifier.requests, "post", side_effect=[discord_resp, dispatch_resp]) as mock_post:
                notifier.notify_promo(self.video, self.highlight, self.scene_url, self.promo_result, SETTINGS)
                self.assertEqual(mock_post.call_count, 2)
                self.assertEqual(mock_post.call_args_list[0].args[0], "https://discord.example/webhook")
                dispatch_call = mock_post.call_args_list[1]
                self.assertEqual(
                    dispatch_call.args[0],
                    "https://api.github.com/repos/example/private-repo/dispatches",
                )
                body = dispatch_call.kwargs["json"]
                self.assertEqual(body["event_type"], "sns-draft")
                cp = body["client_payload"]
                self.assertEqual(cp["kind"], "promo")
                self.assertEqual(cp["id"], "promo_abc123")
                self.assertEqual(cp["category"], "過去動画宣伝")
                self.assertEqual(cp["importance"], "中")
                self.assertEqual(cp["summary"], self.video.title)
                self.assertEqual(cp["source_url"], self.scene_url)
                self.assertEqual(cp["points"], ["見どころ: 逆転のドロー"])
                self.assertEqual(cp["draft_text"], self.promo_result.drafts[0].text)

    def test_dispatch_failure_does_not_break_notifications(self):
        env = {
            "DISCORD_WEBHOOK_URL": "https://discord.example/webhook",
            "STAFF_DISPATCH_REPO": "example/private-repo",
            "STAFF_REPO_TOKEN": "dummy-token",
        }
        discord_ok = MagicMock(status_code=204, text="")
        failures = [
            MagicMock(status_code=500, text="server error"),
            requests.RequestException("network down"),
        ]
        for failure in failures:
            with self.subTest(failure=failure):
                with patch.dict(os.environ, env, clear=True):
                    with patch.object(notifier.requests, "post", side_effect=[discord_ok, failure]) as mock_post:
                        notifier.notify_item(self.item, self.result, SETTINGS)
                        self.assertEqual(mock_post.call_count, 2)
                    with patch.object(notifier.requests, "post", side_effect=[discord_ok, failure]) as mock_post:
                        notifier.notify_promo(self.video, self.highlight, self.scene_url, self.promo_result, SETTINGS)
                        self.assertEqual(mock_post.call_count, 2)

    def test_no_private_repo_or_secrets_hardcoded(self):
        forbidden_repo = "".join(["gachineta", "-", "staff"])
        forbidden_tokens = [
            forbidden_repo,
            "".join(["ghp", "_"]),
            "".join(["github_pat", "_"]),
            "".join(["https://discord.com/api/", "webhooks/"]),
        ]
        targets = [
            ROOT / "src" / "notifier.py",
            ROOT / ".github" / "workflows" / "sweep.yml",
            ROOT / ".github" / "workflows" / "window.yml",
            Path(__file__).resolve(),
        ]
        for path in targets:
            text = path.read_text(encoding="utf-8")
            for token in forbidden_tokens:
                self.assertNotIn(token, text, f"Forbidden token found in {path.name}")


if __name__ == "__main__":
    unittest.main()
