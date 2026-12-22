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


def released_fixes(current, ranges, releases, eco, package):
    yanked = set(STATE.get('yanks', []))
    return [target for target in releases
            if version(target, eco) > version(current, eco)
            and not ranges_match(target, ranges, eco)
            and release_key(package, target, eco) not in yanked]


def collect_candidates(day):
    releases_by_package = {}
    for key in STATE['releases']:
        pkey, target = key.rsplit('@', 1)
        releases_by_package.setdefault(pkey, []).append(target)
    candidates = {}
    for raw in STATE['exposures'].values():
        if raw.get('closed_day') is not None:
            continue
        if acceptance_until(raw['deployment_id'], raw['advisory_id'], day) is not None:
            continue
        did = raw['deployment_id']
        eco = raw.get('ecosystem', 'plain')
        package = raw['package']
        pkey = package_key(package, eco)
        deployment = STATE['deployments'][did]
        if day % 7 not in deployment['windows'] or frozen(did, day):
            continue
        current = STATE['scans'].get(did, {}).get('packages', {}).get(pkey)
        if current is None:
            continue
        advisory = STATE['advisories'][raw['advisory_id']]
        fixes = released_fixes(current, advisory['ranges'],
                               releases_by_package.get(pkey, []), eco, package)
        if fixes:
            item = (raw, advisory, exposure_weight(raw, advisory, deployment, day), fixes)
            candidates.setdefault((did, pkey), []).append(item)
    return candidates


def option_score(candidates, did, pkey, target, shared_scores):
    selected = [entry for entry in candidates[(did, pkey)] if target in entry[3]]
    risk = sum(entry[2] for entry in selected)
    count = len(selected)
    eco = pkey.split('|', 1)[0]
    if eco != 'plain':
        risk, count = shared_scores.get((pkey, target), (risk, count))
    return risk, count


def choose_options(candidates, selected_pairs, used_slots, slots, policy):
    options = []
    shared_scores = {}
    for (_did, pkey), entries in candidates.items():
        if pkey.split('|', 1)[0] == 'plain':
            continue
        for _raw, _advisory, risk, fixes in entries:
            for target in set(fixes):
                previous = shared_scores.get((pkey, target), (0, 0))
                shared_scores[(pkey, target)] = (previous[0] + risk, previous[1] + 1)
    for (did, pkey), entries in candidates.items():
        if (did, pkey) in selected_pairs:
            continue
        eco = pkey.split('|', 1)[0]
        releases = sorted({target for _, _, _, fixes in entries for target in fixes},
                          key=lambda item: version(item, eco))
        for target in releases:
            if not preserves_requirements(did, pkey, target):
                continue
            slot = (did, pkey) if eco == 'plain' else (pkey, target)
            cost = 0 if slot in used_slots else 1
            if len(used_slots) + cost > slots:
                continue
            risk, count = option_score(candidates, did, pkey, target, shared_scores)
            primary = count if policy == 'coverage' else risk
            options.append(((primary, risk, count), did, pkey, target, slot))
    return options


@lru_cache(maxsize=50000)
def preserves_requirements(deployment_id, changed_key, target_version):
    """An isolated upgrade cannot strand a currently installed dependent."""
    packages = STATE['scans'].get(deployment_id, {}).get('packages', {})
    for source_key, source_version in packages.items():
        if source_key == changed_key:
            continue
        eco, _name = source_key.split('|', 1)
        record = find_release(source_key, source_version, eco)
        if record is None:
            continue
        for requirement in record.get('requires', []) if isinstance(record, dict) else []:
            required_key = package_key(requirement['package'], eco)
            if required_key == changed_key and not ranges_match(
                    target_version, [requirement['range']], eco):
                if find_compatible_dependent_upgrade(
                        deployment_id, source_key, source_version, changed_key,
                        target_version) is None:
                    return False
    return True


def apply_option(candidates, chosen, selected_pairs):
    _score, did, pkey, target, slot = chosen
    eco, package = pkey.split('|', 1)
    result = []
    for (candidate_did, candidate_key), entries in candidates.items():
        if (candidate_did, candidate_key) in selected_pairs:
            continue
        if eco == 'plain' and (candidate_did, candidate_key) != (did, pkey):
            continue
        if eco != 'plain' and candidate_key != pkey:
            continue
        if any(target in entry[3] for entry in entries):
            selected_pairs.add((candidate_did, candidate_key))
            result.append({'deployment_id': candidate_did, 'ecosystem': eco,
                           'package': package, 'version': target})
    return slot, result


def upgrade_plan(day, slots, policy):
    preserves_requirements.cache_clear()
    find_compatible_dependent_upgrade.cache_clear()
    candidates = collect_candidates(day)
    if policy == 'baseline':
        selected = enforce_requirements(baseline_plan(candidates, slots), slots)
        return complete_closures(selected, day, slots, candidates)
    chosen_upgrades = []
    selected_pairs = set()
    used_slots = set()
    while len(used_slots) < slots:
        options = choose_options(candidates, selected_pairs, used_slots, slots, policy)
        if not options:
            break
        chosen = max(options, key=lambda option: option[0])
        slot, upgrades = apply_option(candidates, chosen, selected_pairs)
        chosen_upgrades.extend(upgrades)
        used_slots.add(slot)
    selected = enforce_requirements(chosen_upgrades, slots)
    return complete_closures(selected, day, slots, candidates)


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
                bundle = minimum_bundle(did, pkey, target, result, slots)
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


def minimum_bundle(deployment_id, root_key, root_version, existing, slots):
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
    context = (deployment_id, existing, slots, installed, base, fixed_pairs, yanked)
    return _search_bundle(assignment, context, set())


def _search_bundle(selected, context, visited):
    deployment_id, existing, slots, installed, base, fixed_pairs, yanked = context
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
                                deployment_id, fixed_pairs, yanked), problem)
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
                    fixed_pairs, yanked):
    source_key, source_version, required_key, bounds = problem
    dependency_options = []
    dependent_options = []
    if required_key in installed and required_key not in selected:
        eco = required_key.split('|', 1)[0]
        current = installed[required_key]
        dependency_options = [(required_key, target) for target, _ in
                              package_releases(required_key, eco)
                              if version(target, eco) > version(current, eco)
                              and ranges_match(target, [bounds], eco)
                              and release_key(required_key.split('|', 1)[1], target, eco)
                              not in yanked and (deployment_id, required_key) not in fixed_pairs]
    if source_key not in selected and (deployment_id, source_key) not in fixed_pairs:
        eco = source_key.split('|', 1)[0]
        for target, record in package_releases(source_key, eco):
            if version(target, eco) <= version(source_version, eco):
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


def enforce_requirements(upgrades, slots):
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
                            did, source_key, source_version, required_key, required_version) \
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
                                      required_key, required_version):
    eco, package = dependent_key.split('|', 1)
    current_order = version(current_version, eco)
    candidates = []
    for target, record in package_releases(dependent_key, eco):
        if version(target, eco) <= current_order:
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


def baseline_plan(candidates, slots):
    ranked = []
    for (did, pkey), entries in candidates.items():
        eco = pkey.split('|', 1)[0]
        for raw, _advisory, weight, fixes in entries:
            safe_fixes = [target for target in fixes if preserves_requirements(did, pkey, target)]
            if not safe_fixes:
                continue
            oldest = min(safe_fixes, key=lambda item: version(item, eco))
            ranked.append((-weight, did, raw['advisory_id'], pkey, oldest))
    ranked.sort()
    selected = set()
    slots_used = set()
    result = []
    for _weight, did, _advisory_id, pkey, target in ranked:
        if len(slots_used) >= slots:
            break
        eco, package = pkey.split('|', 1)
        slot = (did, pkey) if eco == 'plain' else (pkey, target)
        if (did, pkey) in selected:
            continue
        if eco == 'plain':
            result.append({'deployment_id': did, 'ecosystem': eco,
                           'package': package, 'version': target})
            selected.add((did, pkey))
            slots_used.add(slot)
            continue
        for (other_did, other_key), entries in candidates.items():
            if other_key != pkey or (other_did, other_key) in selected:
                continue
            if any(target in entry[3] for entry in entries):
                result.append({'deployment_id': other_did, 'ecosystem': eco,
                               'package': package, 'version': target})
                selected.add((other_did, other_key))
        slots_used.add(slot)
    return result
