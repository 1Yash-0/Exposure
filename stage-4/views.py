from domain import STATE, find_release, package_key


def top_level_via(deployment_id, target_package, target_eco, packages=None):
    packages = packages if packages is not None else STATE['scans'].get(
        deployment_id, {}).get('packages', {})
    parents = {key: [] for key in packages}
    children = {key: [] for key in packages}
    for source_key, source_version in packages.items():
        eco, _source_package = source_key.split('|', 1)
        release = find_release(source_key, source_version, eco)
        if release is None:
            continue
        for requirement in release.get('requires', []):
            target = package_key(requirement['package'], eco)
            if target in packages:
                parents[target].append(source_key)
                children[source_key].append(target)
    found = []
    wanted = package_key(target_package, target_eco)
    for root in (key for key in packages if not parents[key]):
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


def deployment_view(deployment_id):
    item = STATE['deployments'][deployment_id]
    scan = STATE['scans'].get(deployment_id)
    read_day = STATE.get('view_day')
    if read_day is None:
        read_day = STATE['highest']
    snapshots = [entry['state'] for entry in STATE.get('history', [])
                 if entry.get('day', 0) <= read_day and deployment_id in
                 entry.get('state', {}).get('deployments', {})]
    if snapshots:
        item = snapshots[-1]['deployments'][deployment_id]
        scan = snapshots[-1].get('scans', {}).get(deployment_id)
    history = STATE.get('scan_history', {}).get(deployment_id, [])
    earlier = [event for event in history if event['day'] <= read_day]
    if earlier:
        scan = max(enumerate(earlier), key=lambda pair: (pair[1]['day'], pair[0]))[1]
    elif history:
        scan = None
    packages = scan['packages'] if scan else {}
    changes = STATE.get('changes', {}).get(deployment_id, [])
    criticality = item['criticality']
    windows = item['windows']
    for change in reversed(changes):
        if change['day'] <= read_day and 'criticality' in change:
            criticality = change['criticality']
            break
    for change in reversed(changes):
        if change['day'] <= read_day and 'windows' in change:
            windows = change['windows']
            break
    return {
        'deployment_id': deployment_id,
        'team_id': item['team_id'],
        'criticality': criticality,
        'windows': windows,
        'packages': [{'ecosystem': key.split('|', 1)[0], 'package': key.split('|', 1)[1],
                      'version': packages[key]} for key in sorted(packages)],
        'last_scan_day': scan['day'] if scan else None,
    }
