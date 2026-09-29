import asyncio
import json
import os
import unittest
from unittest.mock import patch
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from parser import parse_order_info
from order_utils import normalize_contract_key, parse_premium_val, same_cross_source_order
from discord_listener import DiscordGatewayClient
from twitter_monitor import TwitterFlowgodMonitor


class ParsingTests(unittest.TestCase):
    def test_commas_and_invalid_amounts(self):
        self.assertEqual(parse_premium_val('$1,061,554'), 1061554)
        for value in (None, 'None', '$1,23', '-5', 'garbage', []):
            self.assertEqual(parse_premium_val(value), 0)

    def test_null_ai_rejected(self):
        self.assertIsNone(parse_order_info(ai_data={'ticker': None, 'premium': None}))

    def test_short_call_stays_call(self):
        result = parse_order_info('$NVDA $500K short call', ai_data={'ticker':'NVDA', 'premium':'$500K', 'direction':'CALL', 'strike':'150', 'expiration':'2026-10-16'})
        self.assertEqual(result['direction'], 'CALL')
        self.assertTrue(result['expiration'].endswith('150C'))

    def test_unknown_not_invented(self):
        self.assertEqual(parse_order_info('$NVDA $500K')['direction'], 'UNKNOWN')
        self.assertEqual(parse_order_info('$NVDA $500K put seller')['direction'], 'PUT')

    def test_contract_year_and_format(self):
        self.assertNotEqual(normalize_contract_key('10/16/26 250C'), normalize_contract_key('10/16/27 250C'))
        self.assertEqual(normalize_contract_key('10/16/26 250C (10DTE)'), normalize_contract_key('2026-10-16 250.0C'))
        self.assertEqual(normalize_contract_key('CALL'), '')

    def test_duplicate_constraints(self):
        a = dict(expiration='10/16/26 250C', premium='$500K', source_badge='DC', timestamp=1000)
        self.assertFalse(same_cross_source_order(a, dict(a, timestamp=1100)))
        self.assertTrue(same_cross_source_order(a, dict(a, source_badge='X', timestamp=1100)))
        self.assertFalse(same_cross_source_order(a, dict(a, source_badge='X', timestamp=1300)))
        self.assertFalse(same_cross_source_order(a, dict(a, source_badge='X', premium='$490K')))


class TwitterTests(unittest.TestCase):
    def test_disabled_ocr_never_downloads_or_calls_api(self):
        received=[]
        client=TwitterFlowgodMonitor('fake', received.append, enable_image_ocr=False, check_interval_sec=0, force_monitor=True)
        client.is_running=True
        def emit(payload):
            received.append(payload)
            client.stop()
        client.on_tweet_callback=emit
        with patch.object(client,'fetch_recent_tweets', return_value=[{'id':'1','text':'$NVDA $500K call','media_urls':['fake']}]), patch('twitter_monitor.fetch_and_parse_image') as ocr, patch.object(client.analyzer,'analyze_image_url') as ai:
            client._poll_loop()
        ocr.assert_not_called()
        ai.assert_not_called()
        self.assertEqual(len(received),1)


class ShutdownTests(unittest.TestCase):
    def test_gateway_stop_finishes_thread(self):
        import threading
        started = threading.Event()
        cancelled = threading.Event()
        client = DiscordGatewayClient('fake', '123', lambda _: None)
        async def blocked_connection():
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()
        with patch.object(client, '_connect_gateway', side_effect=blocked_connection):
            client.start()
            self.assertTrue(started.wait(1))
            client.stop()
            client._thread.join(1)
        self.assertFalse(client._thread.is_alive())
        self.assertTrue(cancelled.is_set())
        self.assertTrue(client._loop.is_closed())


class FakeSocket:
    def __init__(self, messages):
        self.messages=list(messages)
        self.sent=[]
        self.closed=[]
    async def recv(self):
        if self.messages:
            return json.dumps(self.messages.pop(0))
        await asyncio.Future()
    async def send(self,payload):
        self.sent.append(json.loads(payload))
    async def close(self, **kwargs):
        self.closed.append(kwargs)
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_identify_then_resume_and_requested_heartbeat(self):
        hello={'op':10,'d':{'heartbeat_interval':45000}}
        first=FakeSocket([hello, {'op':0,'t':'READY','s':7,'d':{'session_id':'session','resume_gateway_url':'wss://gateway.discord.gg'}}, {'op':7}])
        second=FakeSocket([hello, {'op':1}, {'op':11}, {'op':0,'t':'RESUMED','s':8,'d':{}}])
        statuses=[]
        client=DiscordGatewayClient('fake','123',lambda _:None,statuses.append)
        client.is_running=True
        with patch('discord_listener.websockets.connect',side_effect=[first,second]):
            task=asyncio.create_task(client._connect_gateway())
            for _ in range(20):
                await asyncio.sleep(0)
                if any('恢复' in s for s in statuses): break
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(first.sent[0]['op'],2)
        self.assertEqual(second.sent[0],{'op':6,'d':{'token':'fake','session_id':'session','seq':7}})
        self.assertIn({'op':1,'d':7},second.sent)

    async def test_missing_ack_closes_socket(self):
        ws=FakeSocket([{'op':10,'d':{'heartbeat_interval':1}}])
        client=DiscordGatewayClient('fake','123',lambda _:None)
        client.is_running=True
        with patch('discord_listener.websockets.connect',return_value=ws), patch('discord_listener.random.random',return_value=0):
            task=asyncio.create_task(client._connect_gateway())
            await asyncio.sleep(.02)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(ws.closed,[{'code':4000}])


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])

    def test_cards_keep_independent_orders(self):
        from ui_window import AggregatedOrderCard
        card=AggregatedOrderCard('NVDA','CALL')
        order=dict(expiration='10/16/26 250C',premium='$500K',source_badge='DC',timestamp=1000,time_str='09-09 10:00:00')
        card.add_order(order)
        card.add_order(dict(order,timestamp=2000,time_str='09-09 11:00:00'))
        self.assertEqual(len(card.orders),2)
        card.add_order(dict(order,source_badge='X',timestamp=2050))
        self.assertEqual(len(card.orders),2)
        self.assertEqual(card.orders[0]['source_badge'],'DC+X')
        card.deleteLater()

    def test_message_time_converted_to_eastern_time(self):
        from ui_window import FloatingWindow
        defaults = {'token':'','channel_id':'','opacity':.9,'enable_image_ocr':False}
        with patch('ui_window.load_config', return_value=defaults), patch('ui_window.save_config'), patch.object(FloatingWindow, 'start_monitoring'), patch.object(FloatingWindow, 'load_session_messages'):
            window = FloatingWindow()
        captured_orders = []
        with patch.object(window, 'push_aggregated_order', side_effect=lambda parsed, time_str, author, source_badge, timestamp: captured_orders.append((time_str, timestamp))):
            # 2026-09-23T14:30:00Z is 10:30:00 EDT (UTC-4)
            msg = {
                'id': 'test_dc_1',
                'timestamp': '2026-09-23T14:30:00.000000Z',
                'content': '',
                'embeds': [{'title': 'NVDA 150 C 2026-10-16', 'description': '$500K AVG$4.50 23DTE'}],
                '_history_load': True,
                '_generation': window._generation
            }
            window.finish_dc_message(msg)
            self.assertEqual(len(captured_orders), 1)
            time_str, _ = captured_orders[0]
            self.assertEqual(time_str, '09-23 10:30:00')

            # Twitter message test (2026-09-23T14:30:00Z -> 10:30:00 EDT)
            captured_orders.clear()
            tw_data = {
                'tweet_id': 'tw_1',
                'created_at': '2026-09-23T14:30:00Z',
                'text': '$NVDA $500K CALL',
                'author': '@FL0WG0D'
            }
            window.handle_incoming_twitter(tw_data)
            self.assertEqual(len(captured_orders), 1)
            tw_time_str, _ = captured_orders[0]
            self.assertEqual(tw_time_str, '09-23 10:30:00')
        window.close()

    def test_off_hours_no_network_and_market_transition(self):
        from ui_window import FloatingWindow
        from unittest.mock import Mock
        config = {'token':'fake','channel_id':'123','only_market_hours':True}
        with patch('ui_window.load_config',return_value=config), patch('ui_window.save_config'), patch('ui_window.is_market_monitoring_time',return_value=(False,'closed')), patch('ui_window.DiscordGatewayClient') as gateway, patch('ui_window.TwitterFlowgodMonitor') as twitter:
            window = FloatingWindow()
            window._history_workers.submit = Mock()
            window.load_session_messages()
            window.check_market_status()
            gateway.assert_not_called()
            twitter.assert_not_called()
            window._history_workers.submit.assert_not_called()
            with patch('ui_window.is_market_monitoring_time',return_value=(True,'open')):
                window.check_market_status()
                window.check_market_status()
                gateway.assert_called_once()
                window._history_workers.submit.assert_called_once()
            window.check_market_status()
            gateway.return_value.stop.assert_called_once()
            self.assertIsNone(window.dc_client)
            window.close()

    def test_hover_without_enter_event_and_stale_timeout(self):
        from ui_window import FloatingWindow
        from PyQt6.QtCore import QPoint
        with patch('ui_window.load_config', return_value={'width':345,'height':580}), patch('ui_window.save_config'), patch.object(FloatingWindow,'start_monitoring'):
            window = FloatingWindow()
            window.show()
            self.app.processEvents()
            window.collapse_panel()
            with patch('ui_window.QCursor.pos', return_value=window.frameGeometry().center()):
                window.check_cursor_hover()
                self.assertTrue(window._expand_timer.isActive())
                window._expand_if_hovered()
                self.assertFalse(window._compact)
            with patch('ui_window.QCursor.pos', return_value=QPoint(-9999,-9999)):
                window.check_cursor_hover()
                self.assertTrue(window._collapse_timer.isActive())
            with patch('ui_window.QCursor.pos', return_value=window.frameGeometry().center()):
                window._collapse_if_outside()
                self.assertFalse(window._compact)
                window.check_cursor_hover()
                self.assertFalse(window._collapse_timer.isActive())
            window.close()

    def test_image_work_leaves_ui_thread(self):
        import threading
        from ui_window import FloatingWindow
        defaults={'token':'','channel_id':'','opacity':.9,'enable_image_ocr':True}
        with patch('ui_window.load_config',return_value=defaults), patch('ui_window.save_config'), patch.object(FloatingWindow,'start_monitoring'), patch.object(FloatingWindow,'load_session_messages'):
            window=FloatingWindow()
        started=threading.Event(); release=threading.Event(); workers=[]
        def ocr(*args,**kwargs):
            workers.append(threading.get_ident());started.set();release.wait(2)
            return {'ticker':'NVDA','premium':'$500K','direction':'CALL'}
        with patch('ocr_engine.fetch_and_parse_image',side_effect=ocr), patch('ui_window.is_market_monitoring_time', return_value=(True, 'active')):
            window.add_dc_card({'id':'test','attachments':[{'url':'fake'}]})
            self.assertTrue(started.wait(1))
            self.assertNotEqual(workers[0],threading.get_ident())
            release.set()
            window._workers.shutdown(wait=True)
            self.app.processEvents()
        self.assertIn(('NVDA','CALL'),window.cards_map)
        window.close()

    def test_toast_popup_lifecycle_and_click_expand(self):
        from ui_window import FloatingWindow, ToastPopup
        defaults = {'token': '', 'channel_id': '', 'opacity': 0.9, 'enable_image_ocr': False}
        with patch('ui_window.load_config', return_value=defaults), patch('ui_window.save_config'), patch.object(FloatingWindow, 'start_monitoring'), patch.object(FloatingWindow, 'load_session_messages'):
            window = FloatingWindow()
            window.collapse_panel()
            self.assertTrue(window._compact)

            parsed = {'ticker': 'NVDA', 'direction': 'CALL', 'premium': '$1.2M', 'expiration': '26-10-18', 'details': '$145 CALL'}
            window.show_toast_popup(parsed, '09-26 13:50:00', 'DC')
            self.assertIsNotNone(window._active_toast)
            self.assertTrue(window._active_toast.isVisible())

            # Clicking toast expands panel and closes toast
            from PyQt6.QtGui import QMouseEvent
            from PyQt6.QtCore import Qt, QPointF
            event = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            window._active_toast.mousePressEvent(event)
            self.assertFalse(window._compact)
            window.close()

    def test_twitter_integration_and_toast(self):
        from ui_window import FloatingWindow
        defaults = {'token': '', 'channel_id': '', 'opacity': 0.9, 'enable_image_ocr': False, 'enable_twitter': True, 'only_market_hours': False}
        with patch('ui_window.load_config', return_value=defaults), patch('ui_window.save_config'), patch('ui_window.is_market_monitoring_time', return_value=(True, 'active')), patch('ui_window.TwitterFlowgodMonitor') as mock_tw, patch.object(FloatingWindow, 'load_session_messages'):
            window = FloatingWindow()
            mock_tw.assert_called_once()
            window.collapse_panel()
            self.assertTrue(window._compact)

            # Historical twitter load should not trigger toast
            hist_msg = {'tweet_id': '101', 'text': '$NVDA $1.5M CALL', 'author': '@FL0WG0D', '_history_load': True}
            window.handle_incoming_twitter(hist_msg)
            self.assertIsNone(window._active_toast)
            self.assertEqual(window._unread, 0)

            # Live twitter message triggers Killua toast
            live_msg = {'tweet_id': '102', 'text': '$TSLA $2.0M CALL', 'author': '@FL0WG0D', '_history_load': False}
            window.handle_incoming_twitter(live_msg)
            self.assertIsNotNone(window._active_toast)
            self.assertEqual(window._unread, 1)
            window.close()

    def test_killua_theme_switch_and_card_rendering(self):
        from ui_window import FloatingWindow, KilluaBackgroundCard
        from PyQt6.QtGui import QPainter, QImage
        defaults = {'token': '', 'channel_id': '', 'opacity': 0.9, 'theme': 'dark', 'fixed_expanded': False}
        with patch('ui_window.load_config', return_value=defaults), patch('ui_window.save_config'), patch.object(FloatingWindow, 'start_monitoring'), patch.object(FloatingWindow, 'load_session_messages'):
            window = FloatingWindow()
            self.assertEqual(window.theme, 'dark')
            self.assertEqual(window.theme_btn.text(), '☀️')
            self.assertIsInstance(window.card, KilluaBackgroundCard)

            # Insert an order card
            parsed = {'ticker': 'NVDA', 'direction': 'CALL', 'premium': '$2.5M', 'expiration': '26-10-18 150C', 'details': 'CALL'}
            window.push_aggregated_order(parsed, '09-26 14:00:00', 'Tester', 'DC')
            card = window.cards_map.get(('NVDA', 'CALL'))
            self.assertIsNotNone(card)
            self.assertEqual(card.theme, 'dark')

            # Render Killua background card to QImage to verify paintEvent
            img = QImage(345, 580, QImage.Format.Format_ARGB32)
            painter = QPainter(img)
            window.card.render(painter)
            painter.end()

            # Switch to light mode
            window.toggle_theme()
            self.assertEqual(window.theme, 'light')
            self.assertEqual(window.theme_btn.text(), '🌙')
            self.assertEqual(window.card.theme, 'light')
            self.assertEqual(card.theme, 'light')

            # Render light mode to verify no errors
            painter2 = QPainter(img)
            window.card.render(painter2)
            painter2.end()
            window.close()

    def test_fixed_expanded_mode_persistence(self):
        from ui_window import FloatingWindow
        defaults = {'token': '', 'channel_id': '', 'opacity': 0.9, 'theme': 'dark', 'fixed_expanded': True}
        with patch('ui_window.load_config', return_value=defaults), patch('ui_window.save_config'), patch.object(FloatingWindow, 'start_monitoring'), patch.object(FloatingWindow, 'load_session_messages'):
            window = FloatingWindow()
            self.assertTrue(window._pinned)
            self.assertTrue(window.pin_btn.isChecked())
            self.assertEqual(window.pin_btn.text(), '📌')
            self.assertFalse(window._compact)

            # collapse_panel should be a no-op when pinned
            window.collapse_panel()
            self.assertFalse(window._compact)

            # Unpin
            window.set_pinned(False)
            self.assertFalse(window._pinned)
            self.assertEqual(window.pin_btn.text(), '◇')
            window.collapse_panel()
            self.assertTrue(window._compact)
            window.close()


if __name__=='__main__': unittest.main()

