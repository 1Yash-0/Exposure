import json
import gzip
import os
import re
import threading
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

def version(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError('version')
    return tuple(map(int, value.split('.')))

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

def validate_export_tokens(data):
    for field in ('feed', 'scanner', 'ops'):
        token = data[field]
        if not isinstance(token, str) or not token:
            raise ValueError('import role token')
        if data['tokens'].get(token) != [field, None]:
            raise ValueError('import role mapping')
    for team_id, token in data['teams'].items():
        if not valid_id(team_id) or not isinstance(token, str):
            raise ValueError('import team')
        if data['tokens'].get(token) != ['team', team_id]:
            raise ValueError('import team token')
    for token, owner in data['tokens'].items():
        if token not in data['used_tokens'] or not isinstance(owner, list) or len(owner) != 2:
            raise ValueError('import token')
        if owner[0] not in ('team', 'feed', 'scanner', 'ops'):
            raise ValueError('import role')
        if owner[0] == 'team' and owner[1] not in data['teams']:
            raise ValueError('import token owner')

def validate_export_deployments(data):
    for deployment_id, deployment in data['deployments'].items():
        if not valid_id(deployment_id) or not isinstance(deployment, dict):
            raise ValueError('import deployment')
        if set(deployment) != {'team_id', 'criticality', 'windows'}:
            raise ValueError('import deployment shape')
        if deployment['team_id'] not in data['teams']:
            raise ValueError('import deployment team')
        if not integer(deployment['criticality'], 1, 5):
            raise ValueError('import criticality')
        windows = deployment['windows']
        if not isinstance(windows, list) or not windows:
            raise ValueError('import windows')
        if any((not integer(day, 0, 6) for day in windows)) or len(set(windows)) != len(windows):
            raise ValueError('import windows values')

def validate_export_releases(data):
    for release_key, day in data['releases'].items():
        if not isinstance(release_key, str) or '@' not in release_key:
            raise ValueError('import release')
        package, release_version = release_key.rsplit('@', 1)
        if not NAME.fullmatch(package):
            raise ValueError('import release package')
        version(release_version)
        if not integer(day, 0, 10 ** 18):
            raise ValueError('import release day')

def validate_export_advisories(data):
    for advisory_id, advisory in data['advisories'].items():
        validate_import_advisory(advisory_id, advisory)

def validate_export_scans(data):
    for deployment_id, scan in data['scans'].items():
        if deployment_id not in data['deployments'] or not isinstance(scan, dict):
            raise ValueError('import scan')
        if set(scan) != {'day', 'packages'} or not integer(scan['day'], 0, 10 ** 18):
            raise ValueError('import scan shape')
        if not isinstance(scan['packages'], dict):
            raise ValueError('import scan packages')
        for package, release_version in scan['packages'].items():
            if not isinstance(package, str) or not isinstance(release_version, str):
                raise ValueError('import scan value')
            if package + '@' + release_version not in data['releases']:
                raise ValueError('import scan release')

def validate_export_changes(data):
    for deployment_id, changes in data['changes'].items():
        if deployment_id not in data['deployments'] or not isinstance(changes, list):
            raise ValueError('import changes')
        for change in changes:
            if not isinstance(change, dict) or 'day' not in change:
                raise ValueError('import change shape')
            if set(change) - {'day', 'criticality', 'windows'}:
                raise ValueError('import change fields')
            if not {'criticality', 'windows'} & set(change):
                raise ValueError('import empty change')
            if not integer(change['day'], 0, 10 ** 18):
                raise ValueError('import change day')
            if 'criticality' in change and (not integer(change['criticality'], 1, 5)):
                raise ValueError('import change criticality')
            if 'windows' in change:
                windows = change['windows']
                if not isinstance(windows, list) or not windows:
                    raise ValueError('import change windows')
                if any((not integer(day, 0, 6) for day in windows)):
                    raise ValueError('import change window value')
                if len(set(windows)) != len(windows):
                    raise ValueError('import duplicate change window')

def validate_export(data):
    required = set(initial())
    if not isinstance(data, dict) or set(data) != required:
        raise ValueError('import shape')
    if data == initial():
        return
    map_fields = (
        'teams', 'deployments', 'tokens', 'releases', 'advisories', 'scans',
        'changes', 'plans', 'exposures', 'retries',
    )
    if any((not isinstance(data[field], dict) for field in map_fields)):
        raise ValueError('import maps')
    if not isinstance(data['used_tokens'], list):
        raise ValueError('import token history')
    if not integer(data['highest'], 0, 10 ** 18):
        raise ValueError('import highest day')
    if len(set(data['used_tokens'])) != len(data['used_tokens']):
        raise ValueError('import duplicate token history')
    validate_export_tokens(data)
    validate_export_deployments(data)
    validate_export_releases(data)
    validate_export_advisories(data)
    validate_export_scans(data)
    validate_export_changes(data)
    validate_import_exposures(data)
    validate_import_plans(data)
    validate_import_retries(data['retries'])

def validate_import_advisory(advisory_id, advisory):
    fields = {'advisory_id', 'package', 'ranges', 'severity', 'likelihood', 'published_day', 'exploited_day'}
    if not valid_id(advisory_id) or not isinstance(advisory, dict) or set(advisory) != fields:
        raise ValueError('import advisory shape')
    if advisory['advisory_id'] != advisory_id or not isinstance(advisory['package'], str):
        raise ValueError('import advisory id')
    if not NAME.fullmatch(advisory['package']):
        raise ValueError('import advisory package')
    if not integer(advisory['severity'], 0, 100) or not integer(advisory['likelihood'], 0, 1000):
        raise ValueError('import advisory scores')
    if not integer(advisory['published_day'], 0, 10 ** 18):
        raise ValueError('import published day')
    exploited_day = advisory['exploited_day']
    if exploited_day is not None and (not integer(exploited_day, 0, 10 ** 18)):
        raise ValueError('import exploited day')
    ranges = advisory['ranges']
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 10:
        raise ValueError('import ranges')
    for item in ranges:
        if not isinstance(item, dict) or set(item) != {'introduced', 'fixed'}:
            raise ValueError('import range')
        for endpoint in item.values():
            if endpoint is not None:
                version(endpoint)
        lower = item['introduced']
        upper = item['fixed']
        if lower is not None and upper is not None and (version(lower) >= version(upper)):
            raise ValueError('import range order')

def validate_import_exposures(data):
    fields = {'deployment_id', 'advisory_id', 'package', 'version', 'opened_day', 'fix_by', 'closed_day'}
    for key, exposure in data['exposures'].items():
        if not isinstance(exposure, dict) or set(exposure) != fields:
            raise ValueError('import exposure shape')
        deployment_id = exposure['deployment_id']
        advisory_id = exposure['advisory_id']
        if key != deployment_id + '/' + advisory_id:
            raise ValueError('import exposure key')
        if deployment_id not in data['deployments'] or advisory_id not in data['advisories']:
            raise ValueError('import exposure reference')
        if exposure['package'] != data['advisories'][advisory_id]['package']:
            raise ValueError('import exposure package')
        version(exposure['version'])
        if not integer(exposure['opened_day'], 0, 10 ** 18):
            raise ValueError('import exposure open day')
        if not integer(exposure['fix_by'], exposure['opened_day'], 10 ** 18):
            raise ValueError('import exposure fix day')
        advisory = data['advisories'][advisory_id]
        severity = advisory['severity']
        if severity >= 90:
            delay = 7
        elif severity >= 70:
            delay = 30
        elif severity >= 40:
            delay = 90
        else:
            delay = 180
        if exposure['fix_by'] != exposure['opened_day'] + delay:
            raise ValueError('import fix-by mismatch')
        if not ranges_match(exposure['version'], advisory['ranges']):
            raise ValueError('import exposure range')
        closed = exposure['closed_day']
        if closed is not None and (not integer(closed, exposure['opened_day'], 10 ** 18)):
            raise ValueError('import exposure close day')

def validate_import_plans(data):
    for day_key, plan in data['plans'].items():
        if not isinstance(day_key, str) or not day_key.isdigit() or (not isinstance(plan, dict)):
            raise ValueError('import plan key')
        if set(plan) != {'day', 'slots', 'upgrades'} or str(plan['day']) != day_key:
            raise ValueError('import plan shape')
        if not integer(plan['day'], 0, 10 ** 18) or not integer(plan['slots'], 0, 1000):
            raise ValueError('import plan values')
        upgrades = plan['upgrades']
        if not isinstance(upgrades, list) or len(upgrades) > plan['slots']:
            raise ValueError('import upgrades')
        used = set()
        for upgrade in upgrades:
            if not isinstance(upgrade, dict) or set(upgrade) != {'deployment_id', 'package', 'version'}:
                raise ValueError('import upgrade shape')
            pair = (upgrade['deployment_id'], upgrade['package'])
            if pair in used or pair[0] not in data['deployments']:
                raise ValueError('import upgrade duplicate')
            used.add(pair)
            if not isinstance(pair[1], str) or not isinstance(upgrade['version'], str):
                raise ValueError('import upgrade value')
            if pair[1] + '@' + upgrade['version'] not in data['releases']:
                raise ValueError('import upgrade release')

def validate_import_retries(retries):
    for slot, retry in retries.items():
        if not isinstance(slot, str) or not isinstance(retry, dict):
            raise ValueError('import retry')
        if set(retry) != {'path', 'body', 'status', 'response'}:
            raise ValueError('import retry shape')
        if not isinstance(retry['path'], str) or not integer(retry['status'], 100, 599):
            raise ValueError('import retry value')
        if retry['response'] is not None and (not isinstance(retry['response'], dict)):
            raise ValueError('import retry response')

def ranges_match(v, ranges):
    current = version(v)
    for item in ranges:
        if item['introduced'] is not None and current < version(item['introduced']):
            continue
        if item['fixed'] is not None and current >= version(item['fixed']):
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
            if package_filter is not None and advisory['package'] not in package_filter:
                continue
            key = did + '/' + aid
            current = running_packages.get(advisory['package'])
            exposed = current is not None and ranges_match(current, advisory['ranges'])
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
        'packages': [{'package': key, 'version': packages[key]} for key in sorted(packages)],
        'last_scan_day': scan['day'] if scan else None,
    }
