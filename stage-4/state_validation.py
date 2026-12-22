from domain import (
    ECOSYSTEMS, NAME, ecosystem, initial, integer, release_key, ranges_match,
    valid_id, version,
)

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
        if '|' in package:
            eco, package = package.split('|', 1)
        else:
            eco = 'plain'
        if eco not in ECOSYSTEMS or not NAME.fullmatch(package):
            raise ValueError('import release package')
        version(release_version, eco)
        release_day = day.get('day') if isinstance(day, dict) else day
        if not integer(release_day, 0, 10 ** 18):
            raise ValueError('import release day')
        if isinstance(day, dict):
            requires = day.get('requires')
            if not isinstance(requires, list) or len(requires) > 10:
                raise ValueError('import requirements')

def validate_export_advisories(data):
    for advisory_id, advisory in data['advisories'].items():
        validate_import_advisory(advisory_id, advisory)

def validate_export_scans(data):
    for deployment_id, scan in data['scans'].items():
        if deployment_id not in data['deployments'] or not isinstance(scan, dict):
            raise ValueError('import scan')
        if set(scan) not in ({'day', 'packages'}, {'day', 'packages', 'sequence'}) or \
                not integer(scan['day'], 0, 10 ** 18):
            raise ValueError('import scan shape')
        if not isinstance(scan['packages'], dict):
            raise ValueError('import scan packages')
        for package, release_version in scan['packages'].items():
            if not isinstance(package, str) or not isinstance(release_version, str):
                raise ValueError('import scan value')
            pkey = package if '|' in package else 'plain|' + package
            eco = pkey.split('|', 1)[0]
            version(release_version, eco)
            if not any(key.startswith(pkey + '@') and
                       version(key.split('@', 1)[1], eco) == version(release_version, eco)
                       for key in data['releases']):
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
    required = set(initial()) | {'yanks', 'freezes'}
    if not isinstance(data, dict) or set(data) != required:
        raise ValueError('import shape')
    empty = initial()
    empty.update({'yanks': [], 'freezes': {}})
    if data == empty:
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
    if not isinstance(data['yanks'], list) or not isinstance(data['freezes'], dict):
        raise ValueError('import stage 2 state')
    if len(set(data['yanks'])) != len(data['yanks']):
        raise ValueError('import duplicate yanks')
    if any(not isinstance(item, str) or item not in data['releases'] for item in data['yanks']):
        raise ValueError('import yank reference')
    for deployment_id, freezes in data['freezes'].items():
        if deployment_id not in data['deployments'] or not isinstance(freezes, list):
            raise ValueError('import freezes')
        for freeze in freezes:
            fields = {'deployment_id', 'from', 'until', 'day'}
            if not isinstance(freeze, dict) or set(freeze) != fields:
                raise ValueError('import freeze shape')
            if freeze['deployment_id'] != deployment_id or \
                    not integer(freeze['day'], 0, 10 ** 18) or \
                    not integer(freeze['from'], freeze['day'], 10 ** 18) or \
                    not integer(freeze['until'], freeze['from'], 10 ** 18):
                raise ValueError('import freeze values')

def validate_import_advisory(advisory_id, advisory):
    fields = {'advisory_id', 'package', 'ranges', 'severity', 'likelihood', 'published_day', 'exploited_day'}
    fields.update({'amended_day', 'withdrawn_day'})
    if isinstance(advisory, dict) and 'ecosystem' in advisory:
        fields.add('ecosystem')
    if not valid_id(advisory_id) or not isinstance(advisory, dict) or set(advisory) != fields:
        raise ValueError('import advisory shape')
    eco = ecosystem(advisory.get('ecosystem', 'plain'))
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
                version(endpoint, eco)
        lower = item['introduced']
        upper = item['fixed']
        if lower is not None and upper is not None and (version(lower, eco) >= version(upper, eco)):
            raise ValueError('import range order')

def validate_import_exposures(data):
    fields = {'deployment_id', 'advisory_id', 'package', 'version', 'opened_day', 'fix_by', 'closed_day'}
    for key, exposure in data['exposures'].items():
        optional = {'ecosystem', 'severity_at_open', 'version_history'} \
            if isinstance(exposure, dict) else set()
        expected = fields | (optional & set(exposure))
        if not isinstance(exposure, dict) or set(exposure) != expected:
            raise ValueError('import exposure shape')
        deployment_id = exposure['deployment_id']
        advisory_id = exposure['advisory_id']
        if key != deployment_id + '/' + advisory_id:
            raise ValueError('import exposure key')
        if deployment_id not in data['deployments'] or advisory_id not in data['advisories']:
            raise ValueError('import exposure reference')
        if exposure['package'] != data['advisories'][advisory_id]['package']:
            raise ValueError('import exposure package')
        eco = ecosystem(exposure.get('ecosystem', 'plain'))
        if eco != ecosystem(data['advisories'][advisory_id].get('ecosystem', 'plain')):
            raise ValueError('import exposure ecosystem')
        version(exposure['version'], eco)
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
        if not ranges_match(exposure['version'], advisory['ranges'], eco):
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
            expected = {'deployment_id', 'package', 'version'}
            if isinstance(upgrade, dict) and 'ecosystem' in upgrade:
                expected.add('ecosystem')
            if not isinstance(upgrade, dict) or set(upgrade) != expected:
                raise ValueError('import upgrade shape')
            pair = (upgrade['deployment_id'], upgrade['package'])
            if pair in used or pair[0] not in data['deployments']:
                raise ValueError('import upgrade duplicate')
            used.add(pair)
            if not isinstance(pair[1], str) or not isinstance(upgrade['version'], str):
                raise ValueError('import upgrade value')
            eco = ecosystem(upgrade.get('ecosystem', 'plain'))
            if release_key(pair[1], upgrade['version'], eco) not in data['releases']:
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

