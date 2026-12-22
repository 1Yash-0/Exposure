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
        'advisory_history': {},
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
    package_filter = packages
    if deployment_ids is None:
        deployments = STATE['deployments'].items()
    else:
        deployments = ((did, STATE['deployments'][did]) for did in deployment_ids)
    for did, deployment in deployments:
        running_packages = STATE['scans'].get(did, {}).get('packages', {})
        if advisory_ids is None:
            advisories = STATE['advisories'].items()
        else:
            advisories = ((aid, STATE['advisories'][aid]) for aid in advisory_ids)
        for aid, advisory in advisories:
            eco = advisory.get('ecosystem', 'plain')
            if package_filter is not None and package_key(advisory['package'], eco) not in package_filter:
                continue
            key = did + '/' + aid
            pkey = package_key(advisory['package'], eco)
            current = running_packages.get(pkey)
            exposed = current is not None and ranges_match(current, advisory['ranges'], eco)
            active = STATE['exposures'].get(key)
            if exposed and (active is None or active.get('closed_day') is not None):
                severity = advisory['severity']
                if severity >= 90:
                    delay = 7
                elif severity >= 70:
                    delay = 30
                elif severity >= 40:
                    delay = 90
                else:
                    delay = 180
                STATE['exposures'][key] = {
                    'deployment_id': did,
                    'advisory_id': aid,
                    'package': advisory['package'],
                    'ecosystem': eco,
                    'version': current,
                    'opened_day': day,
                    'fix_by': day + delay,
                    'severity_at_open': severity,
                    'closed_day': None,
                }
            elif not exposed and active is not None and (active.get('closed_day') is None):
                active['closed_day'] = day
            elif exposed and active is not None and (active.get('closed_day') is None):
                active['version'] = current

def exposure_view(record):
    advisory = STATE['advisories'][record['advisory_id']]
    read_day = STATE.get('view_day', STATE['highest'])
    packages = STATE['scans'].get(record['deployment_id'], {}).get('packages', {})
    scan_history = STATE.get('scan_history', {}).get(record['deployment_id'], [])
    prior_scans = [scan for scan in scan_history if scan['day'] <= read_day]
    if prior_scans:
        latest_scan = max(enumerate(prior_scans),
                          key=lambda pair: (pair[1]['day'], pair[0]))[1]
        packages = latest_scan['packages']
    package_id = package_key(record['package'], record.get('ecosystem', 'plain'))
    exposure_version = packages.get(package_id, record['version'])
    accepted = [item['until'] for item in STATE.get('acceptances', [])
                if item['deployment_id'] == record['deployment_id'] and
                item['advisory_id'] == record['advisory_id'] and
                item['from'] <= read_day <= item['until']]
    accepted_until = max(accepted) if accepted else None
    severity = record.get('severity_at_open', advisory['severity'])
    for amendment in STATE.get('advisory_history', {}).get(record['advisory_id'], []):
        if amendment['day'] <= read_day:
            severity = amendment.get('severity', severity)
    delay = 7 if severity >= 90 else 30 if severity >= 70 else 90 if severity >= 40 else 180
    opened = record['opened_day']
    fix_by = opened + delay
    return {
        'deployment_id': record['deployment_id'],
        'advisory_id': record['advisory_id'],
        'package': record['package'],
        'ecosystem': record.get('ecosystem', 'plain'),
        'version': exposure_version,
        'opened_day': record['opened_day'],
        'fix_by': fix_by,
        'exploited': advisory['exploited_day'] is not None and advisory['exploited_day'] <= read_day,
        'overdue': read_day > fix_by and accepted_until is None,
        'accepted_until': accepted_until,
        'via': top_level_via(record['deployment_id'], record['package'],
                             record.get('ecosystem', 'plain'), packages),
    }


def top_level_via(deployment_id, target_package, target_eco, packages=None):
    packages = packages if packages is not None else STATE['scans'].get(
        deployment_id, {}).get('packages', {})
    parents = {key: [] for key in packages}
    children = {key: [] for key in packages}
    for source_key, source_version in packages.items():
        eco, source_package = source_key.split('|', 1)
        release_record = find_release(source_key, source_version, eco)
        if release_record is None:
            continue
        raw_release = release_record
        release_record = raw_release if isinstance(raw_release, dict) else {'requires': []}
        for requirement in release_record.get('requires', []):
            target = package_key(requirement['package'], eco)
            if target in packages:
                parents[target].append(source_key)
                children[source_key].append(target)
    top = [key for key in packages if not parents[key]]
    wanted = package_key(target_package, target_eco)
    found = []
    for root in top:
        seen = set()
        stack = [root]
        while stack:
            current = stack.pop()
            if current == wanted:
                found.append(root.split('|', 1)[1])
                break
            if current in seen:
                continue
            seen.add(current)
            stack.extend(children.get(current, []))
    return sorted(set(found))

def deployment_view(did):
    item = STATE['deployments'][did]
    scan = STATE['scans'].get(did)
    read_day = STATE.get('view_day', STATE['highest'])
    history = STATE.get('scan_history', {}).get(did, [])
    earlier = [item for item in history if item['day'] <= read_day]
    if earlier:
        scan = max(enumerate(earlier), key=lambda pair: (pair[1]['day'], pair[0]))[1]
    elif history:
        scan = None
    packages = scan['packages'] if scan else {}
    changes = STATE.get('changes', {}).get(did, [])
    criticality = item['criticality']
    windows = item['windows']
    for change in reversed(changes):
        if change['day'] > read_day:
            continue
        if 'criticality' in change:
            criticality = change['criticality']
            break
    for change in reversed(changes):
        if change['day'] > read_day:
            continue
        if 'windows' in change:
            windows = change['windows']
            break
    return {
        'deployment_id': did,
        'team_id': item['team_id'],
        'criticality': criticality,
        'windows': windows,
        'packages': [{'ecosystem': key.split('|', 1)[0], 'package': key.split('|', 1)[1],
                      'version': packages[key]} for key in sorted(packages)],
        'last_scan_day': scan['day'] if scan else None,
    }

from state_validation import validate_export
