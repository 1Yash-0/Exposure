import json
import gzip
import os
import re
import threading
from versioning import ECOSYSTEMS, compare_key
PORT = os.environ.get('PORT', '8000')
PATH = os.environ.get('DATA_PATH') or os.path.join(os.path.dirname(__file__), 'state-' + PORT + '.json.gz')
LOCK = threading.RLock()
VERSION = re.compile('^(0|[1-9][0-9]{0,8})\\.(0|[1-9][0-9]{0,8})\\.(0|[1-9][0-9]{0,8})$')
NAME = re.compile('^[a-z0-9][a-z0-9-]{0,63}$')
IDENT = re.compile('^[A-Za-z0-9_.:-]{1,64}$')

def initial():
    return {
        'teams': {}, 'deployments': {}, 'tokens': {}, 'used_tokens': [],
        'feed': None, 'scanner': None, 'ops': None,
        'releases': {}, 'advisories': {}, 'scans': {}, 'changes': {},
        'plans': {}, 'exposures': {}, 'highest': 0, 'retries': {},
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
    if value is None:
        return 'plain'
    if not isinstance(value, str) or value not in ECOSYSTEMS:
        raise ValueError('ecosystem')
    return value


def package_key(package, eco='plain'):
    return eco + '|' + package


def release_key(package, release_version, eco='plain'):
    return package_key(package, eco) + '@' + release_version


def has_release(package, release_version, eco='plain'):
    prefix = package_key(package, eco) + '@'
    target = version(release_version, eco)
    return any(key.startswith(prefix) and version(key[len(prefix):], eco) == target
               for key in STATE['releases'])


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
    current = version(v, eco)
    for item in ranges:
        if item['introduced'] is not None and current < version(item['introduced'], eco):
            continue
        if item['fixed'] is not None and current >= version(item['fixed'], eco):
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
                    'closed_day': None,
                }
            elif not exposed and active is not None and (active.get('closed_day') is None):
                active['closed_day'] = day
            elif exposed and active is not None and (active.get('closed_day') is None):
                active['version'] = current

def exposure_view(record):
    advisory = STATE['advisories'][record['advisory_id']]
    return {
        'deployment_id': record['deployment_id'],
        'advisory_id': record['advisory_id'],
        'package': record['package'],
        'ecosystem': record.get('ecosystem', 'plain'),
        'version': record['version'],
        'opened_day': record['opened_day'],
        'fix_by': record['fix_by'],
        'exploited': advisory['exploited_day'] is not None,
        'overdue': STATE['highest'] > record['fix_by'],
    }

def deployment_view(did):
    item = STATE['deployments'][did]
    scan = STATE['scans'].get(did)
    packages = scan['packages'] if scan else {}
    return {
        'deployment_id': did,
        'team_id': item['team_id'],
        'criticality': item['criticality'],
        'windows': item['windows'],
        'packages': [{'ecosystem': key.split('|', 1)[0], 'package': key.split('|', 1)[1],
                      'version': packages[key]} for key in sorted(packages)],
        'last_scan_day': scan['day'] if scan else None,
    }

from state_validation import validate_export
