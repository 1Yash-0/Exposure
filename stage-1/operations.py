from domain import (
    NAME, POLICY, STATE, deployment_view, exposure_view, integer, ranges_match,
    refresh_exposures, valid_id, version,
)


def upgrade_plan(day, slots, policy):
    candidates = {}
    releases_by_package = {}
    for release_key in STATE['releases']:
        package, release_version = release_key.rsplit('@', 1)
        releases_by_package.setdefault(package, []).append(release_version)
    for release_versions in releases_by_package.values():
        release_versions.sort(key=version)
    for raw in STATE['exposures'].values():
        if raw.get('closed_day') is not None:
            continue
        deployment_id = raw['deployment_id']
        package = raw['package']
        deployment = STATE['deployments'][deployment_id]
        if day % 7 not in deployment['windows']:
            continue
        current = STATE['scans'].get(deployment_id, {}).get('packages', {}).get(package)
        if current is None:
            continue
        advisory = STATE['advisories'][raw['advisory_id']]
        weight = exposure_weight(raw, advisory, deployment, day)
        releases = released_fixes(
            current, advisory['ranges'], releases_by_package.get(package, []))
        if not releases:
            continue
        pair = (deployment_id, package)
        group = candidates.setdefault(pair, [])
        group.append((raw, advisory, weight, releases))
    if policy == 'baseline':
        return baseline_upgrades(candidates, slots)
    if policy == 'coverage':
        return portfolio_upgrades(candidates, slots, 'count')
    return portfolio_upgrades(candidates, slots, 'risk')


def exposure_weight(raw, advisory, deployment, day):
    exploited = advisory['exploited_day'] is not None and advisory['exploited_day'] <= day
    overdue = day > raw['fix_by']
    factor = (10 if exploited else 1) * (5 if overdue else 1)
    return deployment['criticality'] * advisory['severity'] * factor


def released_fixes(current, ranges, package_releases):
    current_version = version(current)
    return [candidate for candidate in package_releases
            if version(candidate) > current_version and not ranges_match(candidate, ranges)]


def baseline_upgrades(groups, slots):
    ranked = []
    for (deployment_id, package), exposures in groups.items():
        for raw, advisory, weight, fixes in exposures:
            ranked.append((-weight, deployment_id, raw['advisory_id'], package, fixes[0]))
    ranked.sort()
    chosen = []
    used = set()
    for _, deployment_id, _, package, release_version in ranked:
        pair = (deployment_id, package)
        if pair in used or len(chosen) >= slots:
            continue
        used.add(pair)
        chosen.append({'deployment_id': deployment_id, 'package': package,
                       'version': release_version})
    return chosen


def portfolio_upgrades(groups, slots, metric):
    ranked = []
    for (deployment_id, package), exposures in groups.items():
        releases = sorted({version_name for _, _, _, fixes in exposures for version_name in fixes},
                          key=version)
        options = []
        for release_version in releases:
            closed = [entry for entry in exposures if release_version in entry[3]]
            risk = sum(entry[2] for entry in closed)
            options.append((len(closed), risk, release_version))
        if metric == 'count':
            selected = min(options, key=lambda item: (-item[0], -item[1], version(item[2])))
            score = selected[0]
        else:
            selected = min(options, key=lambda item: (-item[1], -item[0], version(item[2])))
            score = selected[1]
        ranked.append((-score, deployment_id, package, selected[2]))
    ranked.sort()
    return [{'deployment_id': deployment_id, 'package': package, 'version': release_version}
            for _, deployment_id, package, release_version in ranked[:slots]]

class OperationMixin:

    def _operation_part_0(self, path, query, caller, body):
        if path == '/releases':
            if not isinstance(body, dict) or set(body) != {'package', 'version', 'day'}:
                raise ValueError()
            if not isinstance(body['package'], str) or not NAME.fullmatch(body['package']):
                raise ValueError()
            version(body['version'])
            if not integer(body['day'], 0, 10 ** 18):
                raise ValueError()
            key = body['package'] + '@' + body['version']
            if key in STATE['releases']:
                return (409, {'error': {'code': 'already_released', 'message': 'already released'}})
            STATE['releases'][key] = body['day']
            return (201, {'release': body})
        return None

    def _operation_part_1(self, path, query, caller, body):
        if path == '/advisories':
            required = {'advisory_id', 'package', 'ranges', 'severity', 'likelihood', 'day'}
            if not isinstance(body, dict) or set(body) != required:
                raise ValueError()
            aid, package = (body['advisory_id'], body['package'])
            if not valid_id(aid) or not isinstance(package, str) or (not NAME.fullmatch(package)):
                raise ValueError()
            rs = body['ranges']
            if not isinstance(rs, list) or not 1 <= len(rs) <= 10:
                raise ValueError()
            for r in rs:
                if not isinstance(r, dict) or set(r) != {'introduced', 'fixed'}:
                    raise ValueError()
                for x in r.values():
                    if x is not None:
                        version(x)
                if r['introduced'] is not None and r['fixed'] is not None:
                    if version(r['introduced']) >= version(r['fixed']):
                        raise ValueError()
            if not integer(body['severity'], 0, 100) or not integer(body['likelihood'], 0,
                1000) or (not integer(body['day'], 0, 10 ** 18)):
                raise ValueError()
            if aid in STATE['advisories']:
                return (409, {'error': {'code': 'already_exists', 'message': 'already exists'}})
            item = {'advisory_id': aid, 'package': package, 'ranges': rs,
                'severity': body['severity'], 'likelihood': body['likelihood'],
                    'published_day': body['day'], 'exploited_day': None}
            STATE['advisories'][aid] = item
            refresh_exposures(body['day'], advisory_ids=[aid])
            return (201, {'advisory': item})
        return None

    def _operation_part_2(self, path, query, caller, body):
        if path.startswith('/advisories/') and path.endswith('/exploited'):
            aid = path.split('/')[2]
            if aid not in STATE['advisories']:
                raise KeyError()
            if not isinstance(body, dict) or set(body) != {'day'} or (not integer(body['day'],
                0, 10 ** 18)):
                raise ValueError()
            item = STATE['advisories'][aid]
            if item['exploited_day'] is not None:
                return (409, {'error': {'code': 'already_exploited',
                    'message': 'already exploited'}})
            item['exploited_day'] = body['day']
            return (200, {'advisory': item})
        return None

    def _operation_part_3(self, path, query, caller, body):
        if path.startswith('/deployments/') and path.endswith('/scans'):
            did = path.split('/')[2]
            if did not in STATE['deployments']:
                raise KeyError()
            if not isinstance(body, dict) or set(body) != {'day',
                'packages'} or (not integer(body['day'], 0,
                    10 ** 18)) or (not isinstance(body['packages'], list)):
                raise ValueError()
            packages = {}
            for entry in body['packages']:
                if not isinstance(entry, dict) or set(entry) != {'package', 'version'}:
                    raise ValueError()
                if not isinstance(entry['package'], str) or not NAME.fullmatch(entry['package']):
                    raise ValueError()
                version(entry['version'])
                if entry['package'] in packages:
                    raise ValueError()
                release_key = entry['package'] + '@' + entry['version']
                if release_key not in STATE['releases']:
                    return (409, {'error': {'code': 'unknown_release',
                        'message': 'unknown release'}})
                packages[entry['package']] = entry['version']
            old_packages = STATE['scans'].get(did, {}).get('packages', {})
            changed_packages = set(old_packages) | set(packages)
            STATE['scans'][did] = {'day': body['day'], 'packages': packages}
            refresh_exposures(body['day'], deployment_ids=[did], packages=changed_packages)
            return (200, {'deployment': deployment_view(did)})
        return None

    def _operation_part_4(self, path, query, caller, body):
        if path.startswith('/deployments/') and path.endswith('/changes'):
            did = path.split('/')[2]
            if did not in STATE['deployments']:
                raise KeyError()
            if not isinstance(body, dict) or 'day' not in body or (not integer(body['day'], 0,
                10 ** 18)) or set(body) - {'day', 'criticality',
                    'windows'} or (not {'criticality', 'windows'} & set(body)):
                raise ValueError()
            item = STATE['deployments'][did]
            if 'criticality' in body:
                if not integer(body['criticality'], 1, 5):
                    raise ValueError()
                item['criticality'] = body['criticality']
            if 'windows' in body:
                windows = body['windows']
                if not isinstance(windows, list) or not windows or any((not integer(x, 0,
                    6) for x in windows)) or (len(set(windows)) != len(windows)):
                    raise ValueError()
                item['windows'] = windows
            STATE['changes'].setdefault(did, []).append(dict(body))
            return (200, {'deployment': deployment_view(did)})
        return None

    def _operation_part_5(self, path, query, caller, body):
        if path == '/tokens':
            if not isinstance(body, dict) or set(body) not in ({'role', 'token', 'day'},
                {'team_id', 'token', 'day'}):
                raise ValueError()
            if not isinstance(body['token'],
                str) or not body['token'] or (not integer(body['day'], 0, 10 ** 18)):
                raise ValueError()
            token = body['token']
            if token in STATE['used_tokens']:
                return (409, {'error': {'code': 'token_taken', 'message': 'token taken'}})
            if 'role' in body:
                role = body['role']
                if role not in ('feed', 'scanner'):
                    raise ValueError()
                old = STATE[role]
                STATE[role] = token
                STATE['tokens'].pop(old, None)
                STATE['tokens'][token] = (role, None)
                result = {'role': role, 'day': body['day']}
            else:
                tid = body['team_id']
                if tid not in STATE['teams']:
                    raise KeyError()
                old = STATE['teams'][tid]
                STATE['teams'][tid] = token
                STATE['tokens'].pop(old, None)
                STATE['tokens'][token] = ('team', tid)
                result = {'team_id': tid, 'day': body['day']}
            STATE['used_tokens'].append(token)
            return (200, {'token': result})
        return None

    def _operation_part_6(self, path, query, caller, body):
        if path.startswith('/deployments/') and self.command == 'GET':
            did = path.split('/')[2]
            if did not in STATE['deployments']:
                raise KeyError()
            if caller[0] == 'team' and STATE['deployments'][did]['team_id'] != caller[1]:
                raise KeyError()
            return (200, {'deployment': deployment_view(did)})
        return None

    def _operation_part_7(self, path, query, caller, body):
        if path.startswith('/advisories/') and self.command == 'GET':
            aid = path.split('/')[2]
            if aid not in STATE['advisories']:
                raise KeyError()
            return (200, {'advisory': STATE['advisories'][aid]})
        return None

    def _operation_part_8(self, path, query, caller, body):
        if path == '/exposures':
            if set(query) - {'deployment_id', 'limit',
                'after'} or any((len(v) != 1 for v in query.values())):
                raise ValueError()
            limit_text = query.get('limit', ['100'])[0]
            if not limit_text.isascii() or not limit_text.isdecimal():
                raise ValueError()
            if len(limit_text) > 1 and limit_text.startswith('0'):
                raise ValueError()
            limit = int(limit_text)
            if not 1 <= limit <= 500:
                raise ValueError()
            did = query.get('deployment_id', [None])[0]
            if did is not None:
                if did not in STATE['deployments']:
                    raise KeyError()
                if caller[0] == 'team' and STATE['deployments'][did]['team_id'] != caller[1]:
                    raise KeyError()
            after = query.get('after', [''])[0]
            if after and (after.count('/') != 1 or not all((valid_id(x) for x in after.split('/')))):
                raise ValueError()
            values = []
            for exposure in STATE['exposures'].values():
                if exposure.get('closed_day') is not None:
                    continue
                exposure_did = exposure['deployment_id']
                if did is not None and exposure_did != did:
                    continue
                if caller[0] == 'team' and STATE['deployments'][exposure_did]['team_id'] != caller[1]:
                    continue
                values.append(exposure_view(exposure))
            values.sort(key=lambda x: (x['deployment_id'], x['advisory_id']))
            if after:
                a, b = after.split('/')
                values = [x for x in values if (x['deployment_id'], x['advisory_id']) > (a, b)]
            page = values[:limit]
            return (200, {'exposures': page, 'has_more': len(values) > limit})
        return None

    def _operation_part_9(self, path, query, caller, body):
        if path == '/summary':
            values = [exposure_view(x) for x in STATE['exposures'].values() if x.get('closed_day') is None]
            risk = 0
            for x in values:
                adv = STATE['advisories'][x['advisory_id']]
                criticality = STATE['deployments'][x['deployment_id']]['criticality']
                exploited = adv['exploited_day'] is not None and adv['exploited_day'] <= STATE['highest']
                overdue = STATE['highest'] > x['fix_by']
                multiplier = (10 if exploited else 1) * (5 if overdue else 1)
                risk += criticality * adv['severity'] * multiplier
            return (200, {'day': STATE['highest'], 'open_exposures': len(values),
                'overdue': sum((x['overdue'] for x in values)),
                    'exploited_open': sum((x['exploited'] for x in values)), 'risk': risk})
        return None

    def _operation_part_10(self, path, query, caller, body):
        if path == '/plans':
            if not isinstance(body, dict) or set(body) != {'day', 'slots'}:
                raise ValueError()
            if not integer(body['day'], 0, 10 ** 18):
                raise ValueError()
            if not integer(body['slots'], 0, 1000):
                raise ValueError()
            day, slots = (body['day'], body['slots'])
            if str(day) in STATE['plans']:
                return (409, {'error': {'code': 'already_planned', 'message': 'already planned'}})
            if POLICY not in ('baseline', 'risk', 'coverage'):
                raise ValueError()
            upgrades = upgrade_plan(day, slots, POLICY)
            result = {'day': day, 'slots': slots, 'upgrades': upgrades}
            STATE['plans'][str(day)] = result
            return (201, {'plan': result})
        return None

    def operation(self, path, query, caller, body):
        result = self._operation_part_0(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_1(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_2(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_3(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_4(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_5(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_6(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_7(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_8(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_9(path, query, caller, body)
        if result is not None:
            return result
        result = self._operation_part_10(path, query, caller, body)
        if result is not None:
            return result
        return (404, {'error': {'code': 'not_found', 'message': 'not found'}})
