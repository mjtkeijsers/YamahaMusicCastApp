"""Network boundary tests; no physical Yamaha device is contacted."""

import json
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.request import Request

from home_audio.transport import NoRedirect, call, discover, local_ip
from server import Error


class TransportTests(unittest.TestCase):
    def test_local_ip_only_accepts_private_ipv4(self) -> None:
        for ip in ("10.0.0.1", "172.16.0.1", "172.31.255.254", "192.168.1.1"):
            self.assertEqual(local_ip(ip), ip)
        for ip in ("172.32.0.1", "169.254.1.1", "127.0.0.1", "::1", "example.com"):
            with self.subTest(ip=ip), self.assertRaises(Error):
                local_ip(ip)

    def test_get_request_encodes_parameters_and_checks_response(self) -> None:
        with patch("home_audio.transport.OPENER.open") as opener:
            opener.return_value.__enter__.return_value = BytesIO(
                b'{"response_code":0,"volume":25}'
            )
            response = call("192.168.1.2", "main/setVolume", {"volume": 25})
            self.assertEqual(response["volume"], 25)
            req = opener.call_args.args[0]
            self.assertEqual(
                req.full_url,
                "http://192.168.1.2/YamahaExtendedControl/v1/main/setVolume?volume=25",
            )
            self.assertIsNone(req.data)
            self.assertEqual(opener.call_args.kwargs["timeout"], 3)

    def test_volume_query_preserves_integer_and_fractional_steps(self) -> None:
        for volume, expected in ((35.0, "35"), (-6.0, "-6"), (23.5, "23.5")):
            with (
                self.subTest(volume=volume),
                patch("home_audio.transport.OPENER.open") as opener,
            ):
                opener.return_value.__enter__.return_value = BytesIO(
                    b'{"response_code":0}'
                )
                call("192.168.1.2", "main/setVolume", {"volume": volume})
                self.assertEqual(
                    opener.call_args.args[0].full_url.split("?")[1],
                    f"volume={expected}",
                )

    def test_post_serializes_group_payload(self) -> None:
        body = {"group_id": "ABC", "client_list": ["192.168.1.3"]}
        with patch("home_audio.transport.OPENER.open") as opener:
            opener.return_value.__enter__.return_value = BytesIO(b'{"response_code":0}')
            call("192.168.1.2", "dist/setServerInfo", body=body)
            req = opener.call_args.args[0]
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(json.loads(req.data), body)

    def test_yamaha_error_invalid_json_and_timeout_are_not_success(self) -> None:
        for data in (b'{"response_code":4}', b"[]", b"not-json"):
            with (
                self.subTest(data=data),
                patch("home_audio.transport.OPENER.open") as opener,
            ):
                opener.return_value.__enter__.return_value = BytesIO(data)
                with self.assertRaisesRegex(Error, "192.168.1.2"):
                    call("192.168.1.2", "main/getStatus")
        with patch(
            "home_audio.transport.OPENER.open", side_effect=TimeoutError("timeout")
        ):
            with self.assertRaisesRegex(Error, "timeout"):
                call("192.168.1.2", "main/getStatus")

    def test_redirect_is_refused_to_prevent_hopping_to_public_host(self) -> None:
        request = Request("http://192.168.1.2/YamahaExtendedControl/v1/main/getStatus")
        # A redirect must never return a new request to a public address.
        self.assertIsNone(
            NoRedirect().redirect_request(
                request, None, 302, "Found", {}, "http://example.com/"
            )
        )

    def test_ssdp_deduplicates_and_ignores_public_replies(self) -> None:
        fake = MagicMock()
        fake.__enter__.return_value = fake
        fake.recvfrom.side_effect = [
            (b"answer", ("192.168.1.2", 1900)),
            (b"answer", ("192.168.1.2", 1900)),
            (b"answer", ("8.8.8.8", 1900)),
            TimeoutError(),
        ]
        with (
            patch("home_audio.transport.socket.socket", return_value=fake),
            patch(
                "home_audio.transport.time.monotonic",
                side_effect=[0, 0, 1, 2, 2.5, 3.1],
            ),
        ):
            self.assertEqual(discover(), ["192.168.1.2"])
        self.assertEqual(fake.sendto.call_count, 2)
        self.assertEqual(fake.sendto.call_args.args[1], ("239.255.255.250", 1900))
