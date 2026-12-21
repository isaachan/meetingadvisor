import io
import json
import unittest

from advisor.vc_presence import MAX_BODY, VC_SCOPE, ObservationUnavailable, VcPresence


class Auth:
    def __init__(self, scopes=(VC_SCOPE,)):
        self.scopes = scopes
        self.refreshed = False

    def get_token(self, owner, *, rejected_token=None):
        self.refreshed |= rejected_token is not None
        return {'scopes': self.scopes, 'access_token': 'new' if self.refreshed else 'old'}


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class VcPresenceTests(unittest.TestCase):
    def test_token_rejection_refreshes_before_retrying(self):
        auth = Auth()
        def opened(req, **kwargs):
            result = ({'code': 99991661} if req.get_header('Authorization') == 'Bearer old'
                      else {'code': 0, 'data': {'meetings': []}})
            return Response(json.dumps(result).encode())
        self.assertEqual(VcPresence(auth, opener=opened).active('owner'), [])
        self.assertTrue(auth.refreshed)

    def test_scope_and_response_size_have_distinct_reasons(self):
        for scopes, raw, reason in (((), b'', 'missing_scope'),
                                    ((VC_SCOPE,), b'x' * (MAX_BODY + 1), 'meeting_too_large')):
            with self.subTest(reason=reason):
                vc = VcPresence(Auth(scopes), opener=lambda *a, **k: Response(raw))
                with self.assertRaises(ObservationUnavailable) as raised:
                    vc.active('owner')
                self.assertEqual(raised.exception.diagnostic['reason'], reason)

    def test_discovery_accepts_account_presence_observer_keeps_known_issue(self):
        meeting = {'participants': [{'id': 'owner', 'status': 2},
                                    {'id': 'owner', 'status': 4}]}
        self.assertTrue(VcPresence.present_any(meeting, {'owner'}))
        self.assertEqual(VcPresence._presence_evidence(meeting, {'owner'})['owner_presence'],
                         'unknown')

    def test_live_binding_falls_back_to_participant_host_without_start_time(self):
        binding = VcPresence.instant_binding(
            {'meeting_no': '123456789', 'status': 2,
             'participants': [{'id': 'owner', 'status': 2, 'is_host': True}]},
            {'owner'}, 'vc-id', '123456789')
        self.assertTrue(binding['organizer_ok'])
        self.assertEqual((binding['event_id'], binding['start']), ('vc-id', 0))
