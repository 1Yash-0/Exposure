from functools import lru_cache

from plan_bundles import (
    acceptance_until, complete_closures, enforce_requirements, exposure_weight,
    find_compatible_dependent_upgrade, frozen, plan_slot_count,
)


from domain import (
    STATE, find_release, package_key, package_releases, release_key, ranges_match, version,
)


def released_fixes(current, ranges, releases, eco, package, day):
    yanked = set(STATE.get('yanks', []))
    return [target for target in releases
            if STATE['releases'][release_key(package, target, eco)]['day'] <= day
            if version(target, eco) > version(current, eco)
            and not ranges_match(target, ranges, eco)
            and release_key(package, target, eco) not in yanked]


def collect_candidates(day):
    releases_by_package = {}
    for key, release in STATE['releases'].items():
        if release['day'] > day:
            continue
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
                               releases_by_package.get(pkey, []), eco, package, day)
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


def choose_options(candidates, selected_pairs, used_slots, slots, policy, day):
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
            if not preserves_requirements(did, pkey, target, day):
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
def preserves_requirements(deployment_id, changed_key, target_version, day):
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
                        target_version, day) is None:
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
        selected = enforce_requirements(baseline_plan(candidates, slots, day), slots, day)
        return complete_closures(selected, day, slots, candidates)
    chosen_upgrades = []
    selected_pairs = set()
    used_slots = set()
    while len(used_slots) < slots:
        options = choose_options(candidates, selected_pairs, used_slots, slots, policy, day)
        if not options:
            break
        chosen = max(options, key=lambda option: option[0])
        slot, upgrades = apply_option(candidates, chosen, selected_pairs)
        chosen_upgrades.extend(upgrades)
        used_slots.add(slot)
    selected = enforce_requirements(chosen_upgrades, slots, day)
    return complete_closures(selected, day, slots, candidates)


def baseline_plan(candidates, slots, day):
    ranked = []
    for (did, pkey), entries in candidates.items():
        eco = pkey.split('|', 1)[0]
        for raw, _advisory, weight, fixes in entries:
            safe_fixes = [target for target in fixes
                          if preserves_requirements(did, pkey, target, day)]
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
