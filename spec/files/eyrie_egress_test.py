import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from files.scripts import eyrie_egress as relay


class EgressTest(unittest.IsolatedAsyncioTestCase):
    header = b'CONNECT 10.96.0.2:443 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n'
    peers = [('172.22.4.10', (None, b'first')), ('172.22.4.11', (None, b'second'))]

    def test_exact_authority(self):
        routes = relay.policy([('10.96.0.2', 443)])
        self.assertEqual(routes, {self.header: ('10.96.0.2', 443)})
        for address, port in [('localhost', 443), ('127.0.0.1', 443), ('169.254.1.1', 443),
                              ('10.96.0.2', True), ('10.96.0.2', relay.PORT)]:
            with self.assertRaises(ValueError):
                relay.policy([(address, port)])

    @staticmethod
    def stream(pin, reply):
        reader = asyncio.StreamReader()
        reader.feed_data(reply)
        reader.feed_eof()
        writer = Mock(drain=AsyncMock())
        writer.get_extra_info.return_value.getpeercert.return_value = pin
        return reader, writer

    async def test_failover_before_connect_only(self):
        for failure in [TimeoutError(), ConnectionRefusedError(), self.stream(b'first', relay.UNAVAILABLE)]:
            second = self.stream(b'second', relay.OK)
            with patch.object(asyncio, 'open_connection', side_effect=[failure, second]) as connect:
                self.assertEqual(await relay.dial(self.peers, self.header), second)
                self.assertEqual(connect.await_count, 2)
                second[1].write.assert_called_once_with(self.header)
                second[1].close.assert_not_called()

    async def test_no_retry_on_denial_or_pin_mismatch(self):
        for pin, reply in [(b'first', relay.DENIED), (b'other', relay.OK)]:
            first = self.stream(pin, reply)
            with patch.object(asyncio, 'open_connection', return_value=first) as connect:
                self.assertIsNone(await relay.dial(self.peers, self.header))
                self.assertEqual(connect.await_count, 1)
                first[1].close.assert_called_once()
                if pin == b'other':
                    first[1].write.assert_not_called()

    async def test_no_direct_fallback(self):
        with patch.object(asyncio, 'open_connection', side_effect=ConnectionRefusedError) as connect:
            with self.assertRaises(ConnectionError):
                await relay.dial(self.peers, self.header)
            self.assertEqual([call.args[0] for call in connect.await_args_list], [p[0] for p in self.peers])
    def test_managed_policy(self):
        config = relay.managed(self.inventory(), 'kestrel')
        routes = relay.policy(config['destinations'])
        self.assertIn(self.header, routes)
        self.assertIn(relay.request(b'172.22.4.10:10250'), routes)
        self.assertNotIn(relay.request(b'172.22.4.10:443'), routes)
        for name in ['eagle', 'kite']:
            worker = relay.managed(self.inventory(), name)
            self.assertEqual(worker['destinations'], config['destinations'])
            self.assertIn(worker['local'], config['workers'])
        with self.assertRaises(ValueError):
            relay.managed(self.inventory(), 'falcon')

    @staticmethod
    def inventory():
        return {'control': '172.22.4.3', 'services': {'ns/service': '10.96.0.2'},
                'nodes': {'eagle': '172.22.4.10', 'kite': '172.22.4.11'}}

    def test_reject_cross_network_and_alias(self):
        for field, key, address in [('services', 'ns/service', '172.22.4.10'),
                                    ('nodes', 'eagle', '10.96.0.2'),
                                    ('nodes', 'owl', '172.22.4.11')]:
            inventory = self.inventory()
            inventory[field][key] = address
            with self.assertRaises(ValueError):
                relay.managed(inventory, 'eagle')
