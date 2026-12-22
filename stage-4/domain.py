import json
import gzip
import os
import re
import threading
from functools import lru_cache
from versioning import ECOSYSTEMS, compare_key
PORT = os.environ.get('PORT', '8000')
PATH = os.environ.get('DATA_PATH') or os.path.join(os.path.dirname(__file__), 'state-' + PORT + '.json.gz')
LOCK = threading.RLock()
VERSION = re.compile('^(0|[1-9][0-9]{0,8})\\.(0|[1-9][0-9]{0,8})\\.(0|[1-9][0-9]{0,8})$')
NAME = re.compile('^[a-z0-9][a-z0-9-]{0,63}$')
IDENT = re.compile('^[A-Za-z0-9_.:-]{1,64}$')
RELEASE_INDEX_SIGNATURE = None
RELEASE_INDEX = {}

def initial():
    return {
        'teams': {}, 'deployments': {}, 'tokens': {}, 'used_tokens': [],
        'feed': None, 'scanner': None, 'ops': None,
        'releases': {}, 'advisories': {}, 'scans': {}, 'changes': {},
        'plans': {}, 'exposures': {}, 'highest': 0, 'retries': {},
        'history': [], 'as_of_floor': 0, 'acceptances': [], 'scan_history': {},
        'advisory_history': {}, 'exposure_intervals': {},
        'advisory_exploits': {}, 'sequence': 0, 'accepted_requests': [],
        'known_cutoff': None,
    }

def load():
    try:
        with open(PATH, 'rb') as stream:
            content = stream.read()
        if content.startswith(b'\x1f\x8b'):
            content = gzip.decompress(content)
        return json.loads(content)
    except (OSError, ValueError):
        return initial()
STATE = load()
STATE.setdefault('yanks', [])
STATE.setdefault('freezes', {})
STATE.setdefault('acceptances', [])
STATE.setdefault('scan_history', {})
STATE.setdefault('advisory_history', {})
STATE.setdefault('exposure_intervals', {})
STATE.setdefault('sequence', 0)
STATE.setdefault('accepted_requests', [])
STATE.setdefault('advisory_exploits', {})
STATE.setdefault('known_cutoff', None)
POLICY = os.environ.get('POLICY', 'risk')

def save():
    temp = PATH + '.tmp'
    content = json.dumps(STATE, separators=(',', ':')).encode('utf-8')
    compressed = gzip.compress(content, compresslevel=1)
    with open(temp, 'wb') as stream:
        stream.write(compressed)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, PATH)

def ecosystem(value):
    if not isinstance(value, str) or value not in ECOSYSTEMS:
        raise ValueError('ecosystem')
    return value


def package_key(package, eco='plain'):
    return eco + '|' + package


def release_key(package, release_version, eco='plain'):
    return package_key(package, eco) + '@' + release_version


def find_release(pkey, wanted_version, eco):
    _ensure_release_index()
    target = version(wanted_version, eco)
    return next((record for ordering, _text, record in RELEASE_INDEX.get(pkey, [])
                 if ordering == target), None)


def _ensure_release_index():
    global RELEASE_INDEX_SIGNATURE, RELEASE_INDEX
    releases = STATE['releases']
    signature = (id(releases), len(releases))
    if RELEASE_INDEX_SIGNATURE != signature:
        index = {}
        for release_id, record in releases.items():
            key, text = release_id.rsplit('@', 1)
            index.setdefault(key, []).append((version(text, key.split('|', 1)[0]), text, record))
        RELEASE_INDEX = index
        RELEASE_INDEX_SIGNATURE = signature


def package_releases(pkey, eco):
    _ensure_release_index()
    return [(text, record) for _ordering, text, record in RELEASE_INDEX.get(pkey, [])]


def register_release(release_id, record):
    global RELEASE_INDEX_SIGNATURE
    pkey, text = release_id.rsplit('@', 1)
    eco = pkey.split('|', 1)[0]
    signature = (id(STATE['releases']), len(STATE['releases']))
    if RELEASE_INDEX_SIGNATURE == (signature[0], signature[1] - 1):
        RELEASE_INDEX.setdefault(pkey, []).append((version(text, eco), text, record))
        RELEASE_INDEX_SIGNATURE = signature
    elif RELEASE_INDEX_SIGNATURE != signature:
        _ensure_release_index()


def has_release(package, release_version, eco='plain'):
    return find_release(package_key(package, eco), release_version, eco) is not None


def version(value, eco='plain'):
    return compare_key(value, eco)

def integer(value, low, high):
    return type(value) is int and low <= value <= high

def json_value_equal(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all((json_value_equal(left[key], right[key]) for key in left))
    if isinstance(left, list):
        return len(left) == len(right) and all((json_value_equal(a, b) for a, b in zip(left, right)))
    return left == right

def valid_id(value):
    return isinstance(value, str) and bool(IDENT.fullmatch(value))

def validate_reset(body):
    required = {'teams', 'deployments', 'feed_token', 'scanner_token', 'ops_token'}
    if not isinstance(body, dict) or set(body) != required:
        raise ValueError('body')
    teams = body['teams']
    deployments = body['deployments']
    if not isinstance(teams, list) or not isinstance(deployments, list):
        raise ValueError('lists')
    tokens = [body[k] for k in ('feed_token', 'scanner_token', 'ops_token')]
    ids = []
    for team in teams:
        if not isinstance(team, dict) or set(team) != {'team_id', 'token'}:
            raise ValueError('team')
        if not valid_id(team['team_id']) or not isinstance(team['token'], str) or (not team['token']):
            raise ValueError('team values')
        ids.append(team['team_id'])
        tokens.append(team['token'])
    invalid_token = any(not isinstance(token, str) or not token for token in tokens)
    if len(set(ids)) != len(ids) or invalid_token or len(set(tokens)) != len(tokens):
        raise ValueError('unique')
    dids = []
    for deployment in deployments:
        fields = {'deployment_id', 'team_id', 'criticality', 'windows'}
        if not isinstance(deployment, dict) or set(deployment) != fields:
            raise ValueError('deployment')
        if not valid_id(deployment['deployment_id']) or deployment['team_id'] not in ids:
            raise ValueError('deployment values')
        windows = deployment['windows']
        if not integer(deployment['criticality'], 1, 5) or not isinstance(windows, list) or (not windows):
            raise ValueError('deployment values')
        if any((not integer(x, 0, 6) for x in windows)) or len(set(windows)) != len(windows):
            raise ValueError('windows')
        dids.append(deployment['deployment_id'])
    if len(set(dids)) != len(dids):
        raise ValueError('deployment ids')

def ranges_match(v, ranges, eco='plain'):
    bounds = tuple((item['introduced'], item['fixed']) for item in ranges)
    return _ranges_match_cached(v, bounds, eco)


def next_sequence():
    return STATE.get('sequence', 0) + 1


@lru_cache(maxsize=50000)
def _ranges_match_cached(v, bounds, eco):
    current = version(v, eco)
    for introduced, fixed in bounds:
        if introduced is not None and current < version(introduced, eco):
            continue
        if fixed is not None and current >= version(fixed, eco):
            continue
        return True
    return False

def refresh_exposures(day, deployment_ids=None, advisory_ids=None, packages=None):
    if deployment_ids is None:
        selected_deployments = list(STATE['deployments'])
    else:
        selected_deployments = list(deployment_ids)
    if advisory_ids is None:
        selected_advisories = list(STATE['advisories'])
    else:
        selected_advisories = list(advisory_ids)
    package_filter = packages
    for did in selected_deployments:
        for aid in selected_advisories:
            advisory = STATE['advisories'][aid]
            eco = advisory.get('ecosystem', 'plain')
            pkey = package_key(advisory['package'], eco)
            if package_filter is not None and pkey not in package_filter:
                continue
            key = did + '/' + aid
            intervals = build_exposure_intervals(did, aid)
            STATE.setdefault('exposure_intervals', {})[key] = intervals
            if intervals:
                STATE['exposures'][key] = intervals[-1]
            else:
                STATE['exposures'].pop(key, None)


def build_exposure_intervals(deployment_id, advisory_id, known_cutoff=None):
    advisory = STATE['advisories'][advisory_id]
    ecosystem_name = advisory.get('ecosystem', 'plain')
    package_id = package_key(advisory['package'], ecosystem_name)
    scan_events = STATE.get('scan_history', {}).get(deployment_id, [])
    if not scan_events:
        current = STATE['scans'].get(deployment_id)
        scan_events = [dict(current, sequence=0)] if current else []
    advisory_events = STATE.get('advisory_history', {}).get(advisory_id, [])
    if not advisory_events or not any(event.get('kind') == 'published'
                                      for event in advisory_events):
        advisory_events = [{
            'kind': 'published', 'day': advisory['published_day'], 'sequence': 0,
            'ranges': advisory['ranges'], 'severity': advisory['severity'],
        }, *advisory_events]
    events = []
    for scan in scan_events:
        sequence = scan.get('sequence', 0)
        if known_cutoff is None or sequence <= known_cutoff:
            events.append((scan['day'], sequence, 'scan', scan))
    for event in advisory_events:
        sequence = event.get('sequence', 0)
        if known_cutoff is None or sequence <= known_cutoff:
            events.append((event['day'], sequence, event['kind'], event))
    events.sort(key=lambda event: (event[0], event[1]))
    running_packages = {}
    current_ranges = None
    current_severity = advisory['severity']
    active = False
    open_record = None
    intervals = []
    for event_day, _sequence, event_kind, event in events:
        if event_kind == 'scan':
            running_packages = event['packages']
        elif event_kind == 'withdrawn':
            active = False
        elif event_kind == 'amended':
            active = True
            current_ranges = event.get('ranges', current_ranges)
            current_severity = event.get('severity', current_severity)
        elif event_kind == 'published':
            active = True
            current_ranges = event['ranges']
            current_severity = event['severity']
        current_version = running_packages.get(package_id)
        covered = active and current_version is not None and \
            ranges_match(current_version, current_ranges, ecosystem_name)
        if covered and open_record is None:
            open_record = {
                'deployment_id': deployment_id,
                'advisory_id': advisory_id,
                'package': advisory['package'],
                'ecosystem': ecosystem_name,
                'version': current_version,
                'opened_day': event_day,
                'fix_by': event_day + delay_for(current_severity),
                'severity_at_open': current_severity,
                'closed_day': None,
                'version_history': [],
            }
            intervals.append(open_record)
        elif not covered and open_record is not None:
            open_record['closed_day'] = event_day
            open_record = None
        if covered and open_record is not None:
            open_record['version'] = current_version
            entry = {'day': event_day, 'sequence': _sequence, 'version': current_version}
            if not open_record['version_history'] or \
                    open_record['version_history'][-1]['version'] != current_version:
                open_record['version_history'].append(entry)
    return intervals


def exposures_at(read_day, known_cutoff=None):
    rows = []
    for deployment_id in STATE['deployments']:
        for advisory_id in STATE['advisories']:
            key = deployment_id + '/' + advisory_id
            intervals = STATE.get('exposure_intervals', {}).get(key, [])
            if known_cutoff is not None:
                intervals = build_exposure_intervals(
                    deployment_id, advisory_id, known_cutoff)
            for record in intervals:
                closed_day = record.get('closed_day')
                if (record['opened_day'] <= read_day and
                        (closed_day is None or closed_day > read_day)):
                    rows.append(record)
    return rows


def severity_at(advisory_id, read_day, known_cutoff=None):
    advisory = STATE['advisories'][advisory_id]
    events = STATE.get('advisory_history', {}).get(advisory_id, [])
    publication = next((event for event in events if event.get('kind') == 'published'), None)
    severity = publication['severity'] if publication else advisory['severity']
    for event in events:
        if event.get('kind') == 'published' or event.get('kind') == 'withdrawn':
            continue
        if event['day'] > read_day:
            continue
        if known_cutoff is not None and event.get('sequence', 0) > known_cutoff:
            continue
        if 'severity' in event:
            severity = event['severity']
    return severity


def delay_for(severity):
    if severity >= 90:
        return 7
    if severity >= 70:
        return 30
    if severity >= 40:
        return 90
    return 180


def exposure_view(record):
    from views import top_level_via

    advisory = STATE['advisories'][record['advisory_id']]
    read_day = STATE.get('view_day')
    if read_day is None:
        read_day = STATE['highest']
    packages = STATE['scans'].get(record['deployment_id'], {}).get('packages', {})
    scan_history = STATE.get('scan_history', {}).get(record['deployment_id'], [])
    cutoff = STATE.get('known_cutoff')
    prior_scans = [scan for scan in scan_history if scan['day'] <= read_day and
                   (cutoff is None or scan.get('sequence', 0) <= cutoff)]
    if prior_scans:
        latest_scan = max(enumerate(prior_scans),
                          key=lambda pair: (pair[1]['day'], pair[0]))[1]
        packages = latest_scan['packages']
    package_id = package_key(record['package'], record.get('ecosystem', 'plain'))
    versions = [change for change in record.get('version_history', [])
                if change['day'] <= read_day]
    exposure_version = versions[-1]['version'] if versions else record['version']
    cutoff = STATE.get('known_cutoff')
    accepted = [item['until'] for item in STATE.get('acceptances', [])
                if item['deployment_id'] == record['deployment_id'] and
                item['advisory_id'] == record['advisory_id'] and
                item['from'] <= read_day <= item['until'] and
                (cutoff is None or item.get('sequence', 0) <= cutoff)]
    accepted_until = max(accepted) if accepted else None
    severity = severity_at(record['advisory_id'], read_day, cutoff)
    delay = 7 if severity >= 90 else 30 if severity >= 70 else 90 if severity >= 40 else 180
    opened = record['opened_day']
    fix_by = opened + delay
    exploit = STATE.get('advisory_exploits', {}).get(record['advisory_id'])
    exploited_day = advisory['exploited_day']
    if exploit is not None:
        if cutoff is None or exploit['sequence'] <= cutoff:
            exploited_day = exploit['day']
        else:
            exploited_day = None
    return {
        'deployment_id': record['deployment_id'],
        'advisory_id': record['advisory_id'],
        'package': record['package'],
        'ecosystem': record.get('ecosystem', 'plain'),
        'version': exposure_version,
        'opened_day': record['opened_day'],
        'fix_by': fix_by,
        'exploited': exploited_day is not None and exploited_day <= read_day,
        'overdue': read_day > fix_by and accepted_until is None,
        'accepted_until': accepted_until,
        'via': top_level_via(record['deployment_id'], record['package'],
                             record.get('ecosystem', 'plain'), packages),
    }
from state_validation import validate_export
