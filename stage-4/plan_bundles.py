from functools import lru_cache

from domain import (
    STATE, find_release, package_key, package_releases, release_key, ranges_match, version,
)


def frozen(deployment_id, day):
    return any(item['from'] <= day <= item['until']
               for item in STATE.get('freezes', {}).get(deployment_id, []))


def exposure_weight(raw, advisory, deployment, day):
    if acceptance_until(raw['deployment_id'], raw['advisory_id'], day) is not None:
        return 0
    exploited = advisory['exploited_day'] is not None and advisory['exploited_day'] <= day
    overdue = day > raw['fix_by']
    multiplier = (10 if exploited else 1) * (5 if overdue else 1)
    return deployment['criticality'] * advisory['severity'] * multiplier


def acceptance_until(deployment_id, advisory_id, day):
    accepted = [item['until'] for item in STATE.get('acceptances', [])
                if item['deployment_id'] == deployment_id and
                item['advisory_id'] == advisory_id and
                item['from'] <= day <= item['until']]
    return max(accepted) if accepted else None


def complete_closures(upgrades, day, slots, candidates):
    """Apply the fewest-upgrade legal bundle when the ordinary walk leaves a slot open."""
    result = list(upgrades)
    while plan_slot_count(result) < slots:
        exposures = [raw for raw in STATE['exposures'].values()
                     if raw.get('closed_day') is None and
                     day % 7 in STATE['deployments'][raw['deployment_id']]['windows'] and
                     acceptance_until(raw['deployment_id'], raw['advisory_id'], day) is None and
                     not frozen(raw['deployment_id'], day)]
        exposures.sort(key=lambda raw: (
            -exposure_weight(raw, STATE['advisories'][raw['advisory_id']],
                             STATE['deployments'][raw['deployment_id']], day),
            raw['deployment_id'], raw['advisory_id']))
        chosen_bundle = None
        for raw in exposures:
            did = raw['deployment_id']
            eco = raw.get('ecosystem', 'plain')
            pkey = package_key(raw['package'], eco)
            current = STATE['scans'].get(did, {}).get('packages', {}).get(pkey)
            if current is None:
                continue
            if any(item['deployment_id'] == did and package_key(
                    item['package'], item.get('ecosystem', 'plain')) == pkey for item in result):
                continue
            entry = next((candidate for candidate in candidates.get((did, pkey), [])
                          if candidate[0] is raw), None)
            if entry is None:
                continue
            targets = [target for target in entry[3]
                       if version(target, eco) > version(current, eco)]
            targets.sort(key=lambda item: version(item, eco))
            for target in targets:
                bundle = minimum_bundle(did, pkey, target, result, slots, day)
                if not bundle:
                    continue
                proposed = result + bundle
                if has_pair_conflict(proposed) or plan_slot_count(proposed) > slots:
                    continue
                chosen_bundle = bundle
                break
            if chosen_bundle is not None:
                break
        if chosen_bundle is None:
            return result
        result.extend(chosen_bundle)
    return result


def minimum_bundle(deployment_id, root_key, root_version, existing, slots, day):
    installed = STATE['scans'].get(deployment_id, {}).get('packages', {})
    base = {package_key(item['package'], item.get('ecosystem', 'plain')): item['version']
            for item in existing if item['deployment_id'] == deployment_id}
    if root_key in base or root_key not in installed:
        return None
    assignment = dict(base)
    assignment[root_key] = root_version
    fixed_pairs = {(item['deployment_id'], package_key(
        item['package'], item.get('ecosystem', 'plain'))) for item in existing}
    yanked = set(STATE.get('yanks', []))
    context = (deployment_id, existing, slots, installed, base, fixed_pairs, yanked, day)
    return _search_bundle(assignment, context, set())


def _search_bundle(selected, context, visited):
    deployment_id, existing, slots, installed, base, fixed_pairs, yanked, day = context
    signature = tuple(sorted(selected.items()))
    if signature in visited:
        return None
    visited.add(signature)
    packages = dict(installed)
    packages.update(selected)
    extra = [{'deployment_id': deployment_id, 'ecosystem': key.split('|', 1)[0],
              'package': key.split('|', 1)[1], 'version': value}
             for key, value in selected.items() if key not in base]
    if plan_slot_count(existing + extra) > slots:
        return None
    problems = _bundle_problems(packages, set(selected))
    if not problems:
        return extra
    choices = [(_bundle_options(problem, selected, packages, installed,
                                deployment_id, fixed_pairs, yanked, day), problem)
               for problem in problems]
    options, _problem = min(choices, key=lambda choice: len(choice[0]))
    for key, target in options:
        next_selected = dict(selected)
        next_selected[key] = target
        found = _search_bundle(next_selected, context, visited)
        if found is not None:
            return found
    return None


def _bundle_problems(packages, moved):
    problems = []
    for source_key, source_version in sorted(packages.items()):
        eco = source_key.split('|', 1)[0]
        record = find_release(source_key, source_version, eco)
        if not isinstance(record, dict):
            continue
        for requirement in record.get('requires', []):
            required_key = package_key(requirement['package'], eco)
            if source_key not in moved and required_key not in moved:
                continue
            required_version = packages.get(required_key)
            if required_version is None or not ranges_match(
                    required_version, [requirement['range']], eco):
                problems.append((source_key, source_version, required_key,
                                 requirement['range']))
    return problems


def _bundle_options(problem, selected, packages, installed, deployment_id,
                    fixed_pairs, yanked, day):
    source_key, source_version, required_key, bounds = problem
    dependency_options = []
    dependent_options = []
    if required_key in installed and required_key not in selected:
        eco = required_key.split('|', 1)[0]
        current = installed[required_key]
        dependency_options = [(required_key, target) for target, record in
                              package_releases(required_key, eco)
                              if version(target, eco) > version(current, eco)
                              and record['day'] <= day
                              and ranges_match(target, [bounds], eco)
                              and release_key(required_key.split('|', 1)[1], target, eco)
                              not in yanked and (deployment_id, required_key) not in fixed_pairs]
    if source_key not in selected and (deployment_id, source_key) not in fixed_pairs:
        eco = source_key.split('|', 1)[0]
        for target, record in package_releases(source_key, eco):
            if version(target, eco) <= version(source_version, eco):
                continue
            if record['day'] > day:
                continue
            if release_key(source_key.split('|', 1)[1], target, eco) in yanked:
                continue
            if required_key in selected and isinstance(record, dict):
                constraints = [item['range'] for item in record.get('requires', [])
                               if package_key(item['package'], eco) == required_key]
                if constraints and not all(ranges_match(
                        packages[required_key], [item], eco) for item in constraints):
                    continue
            dependent_options.append((source_key, target))
    ordering = lambda item: version(item[1], item[0].split('|', 1)[0])
    return sorted(dependency_options, key=ordering) + sorted(dependent_options, key=ordering)


def has_pair_conflict(upgrades):
    seen = set()
    for item in upgrades:
        pair = (item['deployment_id'], package_key(item['package'], item.get('ecosystem', 'plain')))
        if pair in seen:
            return True
        seen.add(pair)
    return False


def enforce_requirements(upgrades, slots, day):
    """Complete a dependency-safe bundle or discard its incompatible upgrade."""
    kept = list(upgrades)
    seen_plans = set()
    while True:
        signature = tuple(sorted((item['deployment_id'], package_key(
            item['package'], item.get('ecosystem', 'plain')), item['version'])
            for item in kept))
        if signature in seen_plans:
            return []
        seen_plans.add(signature)
        bad = None
        by_deployment = {}
        for upgrade in kept:
            did = upgrade['deployment_id']
            eco = upgrade.get('ecosystem', 'plain')
            by_deployment.setdefault(did, {})[package_key(upgrade['package'], eco)] = \
                upgrade['version']
        for did, changes in by_deployment.items():
            packages = dict(STATE['scans'].get(did, {}).get('packages', {}))
            packages.update(changes)
            for source_key, source_version in packages.items():
                eco, _package = source_key.split('|', 1)
                record = find_release(source_key, source_version, eco) or {}
                for requirement in record.get('requires', []) if isinstance(record, dict) else []:
                    required_key = package_key(requirement['package'], eco)
                    required_version = packages.get(required_key)
                    if required_version is None or not ranges_match(
                            required_version, [requirement['range']], eco):
                        dependent = find_compatible_dependent_upgrade(
                            did, source_key, source_version, required_key, required_version, day) \
                            if required_version is not None else None
                        if dependent is not None and not any(
                                item['deployment_id'] == did and package_key(
                                    item['package'], item.get('ecosystem', 'plain')) == source_key
                                for item in kept):
                            proposal = kept + [dependent]
                            if plan_slot_count(proposal) <= slots:
                                kept.append(dependent)
                                bad = 'retry'
                                break
                        bad = next((upgrade for upgrade in kept if upgrade['deployment_id'] == did
                                    and package_key(upgrade['package'], upgrade.get(
                                        'ecosystem', 'plain')) == required_key), None)
                        if bad is None:
                            bad = next((upgrade for upgrade in kept if upgrade['deployment_id'] == did
                                        and package_key(upgrade['package'], upgrade.get(
                                            'ecosystem', 'plain')) == source_key), None)
                        break
                if bad is not None:
                    break
            if bad is not None:
                break
        if bad is None:
            return kept
        if bad == 'retry':
            continue
        kept.remove(bad)


@lru_cache(maxsize=50000)
def find_compatible_dependent_upgrade(deployment_id, dependent_key, current_version,
                                      required_key, required_version, day):
    eco, package = dependent_key.split('|', 1)
    current_order = version(current_version, eco)
    candidates = []
    for target, record in package_releases(dependent_key, eco):
        if version(target, eco) <= current_order:
            continue
        if record['day'] > day:
            continue
        if not isinstance(record, dict):
            continue
        matching = [item for item in record.get('requires', [])
                    if package_key(item['package'], eco) == required_key]
        if matching and not all(ranges_match(required_version, [item['range']], eco)
                                for item in matching):
            continue
        candidates.append(target)
    if not candidates:
        return None
    target = min(candidates, key=lambda value: version(value, eco))
    return {'deployment_id': deployment_id, 'ecosystem': eco, 'package': package,
            'version': target}


def plan_slot_count(upgrades):
    slots = set()
    for upgrade in upgrades:
        eco = upgrade.get('ecosystem', 'plain')
        key = package_key(upgrade['package'], eco)
        slot = (upgrade['deployment_id'], key) if eco == 'plain' else (key, upgrade['version'])
        slots.add(slot)
    return len(slots)


