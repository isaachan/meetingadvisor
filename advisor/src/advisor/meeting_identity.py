"""Conservative VC binding evidence across account-local calendar references."""


def occurrence_anchor(session):
    parts = session['meeting_instance_key'].split('|')
    try:
        start = int(parts[-1])
        if len(parts) != 3 or not start:
            return None
        return parts[1].rsplit('/', 1)[-1], start
    except (ValueError, IndexError):
        return None


def binding_conflicts(connection, session, meeting_id):
    peers = connection.execute(
        "SELECT * FROM sessions WHERE meeting_no=? AND session_id!=? "
        "AND phase IN ('running','paused','draining')",
        (session['meeting_no'], session['session_id'])).fetchall()
    anchor = occurrence_anchor(session)
    for peer in peers:
        peer = dict(peer)
        peer_anchor = occurrence_anchor(peer)
        same = (session['meeting_instance_key'] == peer['meeting_instance_key']
                or (anchor is not None and anchor == peer_anchor))
        same_scope = (not session['is_supervisor_session'] and not peer['is_supervisor_session']
                      or session['is_supervisor_session'] and peer['is_supervisor_session']
                      and session['owner_open_id'] == peer['owner_open_id'])
        if peer['vc_meeting_id'] is not None:
            if peer['vc_meeting_id'] == meeting_id:
                if same_scope:
                    return True
            elif same:
                return True
        elif same:
            if same_scope:
                return True
        elif anchor and peer_anchor and anchor[1] == peer_anchor[1] and not same_scope:
            # Account-local event ids can differ as well as calendar ids. A
            # shared slot is compatible with independently proven owner/VC
            # evidence; normal-normal and same-owner supervisor conflicts remain.
            continue
        elif anchor is None or peer_anchor is None or abs(anchor[1] - peer_anchor[1]) <= 3600:
            # Different plausible overlapping occurrences cannot be collapsed by
            # meeting number alone. A distant occurrence does not block binding.
            return True
    return False
