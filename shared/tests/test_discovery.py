from __future__ import annotations

import json
import time
import unittest

from airshare.config import PROTOCOL_VERSION
from airshare.discovery import DiscoveryService, PeerRegistry


def packet(**overrides):
    data = {
        "v": PROTOCOL_VERSION,
        "type": "announce",
        "id": "peer-one",
        "name": "客厅电脑",
        "platform": "Windows",
        "version": "0.1.0",
        "http": 47824,
        "ts": int(time.time()),
    }
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


class DiscoveryPacketTests(unittest.TestCase):
    def setUp(self):
        self.registry = PeerRegistry()
        self.discovery = DiscoveryService(
            device_id="self-device",
            http_port=47824,
            info_provider=lambda: {"name": "本机", "platform": "macOS", "version": "0.1.0"},
            port=47823,
            registry=self.registry,
        )

    def test_valid_announcement_is_registered(self):
        self.assertTrue(self.discovery.handle_packet(packet(), "192.168.1.8"))
        peers = self.registry.snapshot()
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0].name, "客厅电脑")
        self.assertEqual(peers[0].address, "192.168.1.8")
        self.assertEqual(peers[0].port, 47824)
        self.assertTrue(peers[0].is_online())

    def test_self_and_bad_packets_are_ignored(self):
        self.assertFalse(self.discovery.handle_packet(packet(id="self-device"), "192.168.1.8"))
        self.assertFalse(self.discovery.handle_packet(b"not json", "192.168.1.8"))
        self.assertFalse(self.discovery.handle_packet(packet(v=999), "192.168.1.8"))
        self.assertFalse(self.discovery.handle_packet(packet(http=0), "192.168.1.8"))
        self.assertEqual(self.registry.snapshot(), [])

    def test_goodbye_removes_a_peer(self):
        self.discovery.handle_packet(packet(), "192.168.1.8")
        self.discovery.handle_packet(packet(type="bye"), "192.168.1.8")
        self.assertEqual(self.registry.snapshot(), [])

    def test_manual_peer_is_not_expired(self):
        peer = self.registry.add_manual(
            device_id="saved",
            name="书房电脑",
            platform="Linux",
            version="0.1.0",
            address="10.0.0.8",
            port=47824,
        )
        peer.last_seen = 0
        self.assertTrue(peer.is_online())
        self.assertEqual(len(self.registry.snapshot()), 1)

    def test_visibility_controls_announcements(self):
        visible = {"value": False}
        discovery = DiscoveryService(
            device_id="self-device",
            http_port=47824,
            info_provider=lambda: {"name": "本机", "platform": "macOS", "version": "0.1.0"},
            port=47823,
            registry=PeerRegistry(),
            visible_provider=lambda: visible["value"],
        )
        sent = []
        goodbye = []
        discovery._send_announcement = lambda: sent.append(True)
        discovery._send_goodbye = lambda: goodbye.append(True)
        discovery.announce_now()
        self.assertEqual(sent, [])
        visible["value"] = True
        discovery.announce_now()
        self.assertEqual(sent, [True])
        discovery.go_offline_now()
        self.assertEqual(goodbye, [True])

    def test_duplicate_announcement_updates_single_peer(self):
        self.discovery.handle_packet(packet(), "192.168.1.8")
        self.discovery.handle_packet(packet(name="改名了"), "192.168.1.8")
        peers = self.registry.snapshot()
        self.assertEqual(len(peers), 1)
        self.assertEqual(peers[0].name, "改名了")


if __name__ == "__main__":
    unittest.main()
