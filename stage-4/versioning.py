import re
from functools import lru_cache

ECOSYSTEMS = ("plain", "wren", "heron", "crane")
NUMBER = r"(?:0|[1-9][0-9]{0,8})"


@lru_cache(maxsize=50000)
def parse(value, ecosystem):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("version")
    if ecosystem in ("plain", "wren"):
        if ecosystem == "plain":
            number = r"(?:0|[1-9][0-9]{0,8})"
            if not re.fullmatch(number + r"\." + number + r"\." + number, value):
                raise ValueError("version")
            return tuple(map(int, value.split(".")))
        return _wren(value)
    if ecosystem == "heron":
        return _heron(value)
    if ecosystem == "crane":
        return _crane(value)
    raise ValueError("ecosystem")


def _wren(value):
    core = r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"
    identifiers = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
    pattern = core + r"(?:-(" + identifiers + r"))?(?:\+(" + identifiers + r"))?"
    match = re.fullmatch(pattern, value)
    if not match:
        raise ValueError("version")
    major, minor, patch, prerelease, _build = match.groups()
    identifiers = None
    if prerelease is not None:
        pieces = prerelease.split(".")
        for item in pieces:
            if item.isdigit() and (len(item) > 9 or (len(item) > 1 and item[0] == "0")):
                raise ValueError("version")
        identifiers = tuple((1, int(item)) if item.isdigit() else (0, item) for item in pieces)
    return int(major), int(minor), int(patch), identifiers


def _heron(value):
    number = r"(?:0|[1-9][0-9]{0,8})"
    release = number + r"(?:\." + number + r"){0,4}"
    suffix = r"(?:(a|b|rc)(" + number + r")|\.(post|dev)(" + number + r"))?"
    match = re.fullmatch(r"(?:(" + number + r")!)?(" + release + r")" + suffix, value)
    if not match:
        raise ValueError("version")
    epoch, release, alpha, alpha_num, dot_kind, dot_num = match.groups()
    if any(len(part) > 9 for part in release.split(".")):
        raise ValueError("version")
    release_nums = tuple(map(int, release.split(".")))
    kind = alpha or dot_kind
    number = alpha_num or dot_num
    rank = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, "post": 5}[kind]
    return int(epoch or 0), release_nums, rank, int(number or 0)


def _crane(value):
    match = re.fullmatch(r"(?:(0|[1-9][0-9]{0,8}):)?([0-9][0-9A-Za-z.+~]*?)(?:-([0-9A-Za-z.+~]+))?", value)
    if not match:
        raise ValueError("version")
    epoch, upstream, revision = match.groups()
    for part in (upstream, revision or "0"):
        if any(len(run) > 9 for run in re.findall(r"[0-9]+", part)):
            raise ValueError("version")
    return int(epoch or 0), _debian_part(upstream), _debian_part(revision or "0")


def _debian_part(value):
    output = []
    index = 0
    while index < len(value):
        start = index
        while index < len(value) and not value[index].isdigit():
            index += 1
        non_digits = value[start:index]
        start = index
        while index < len(value) and value[index].isdigit():
            index += 1
        digits = value[start:index]
        if non_digits or digits:
            weights = tuple(_char_order(char) for char in non_digits) + ((0, ""),)
            output.append((weights, int(digits or "0")))
    output.append((((0, ""),), 0))
    return tuple(output)


def _char_order(char):
    if char == "~":
        return (-1, "")
    if char == ".":
        return (300, "")
    if char == "+":
        return (301, "")
    return (ord(char), "")


@lru_cache(maxsize=50000)
def compare_key(value, ecosystem):
    parsed = parse(value, ecosystem)
    if ecosystem == "wren":
        core = parsed[:3]
        pre = parsed[3]
        return core, (1, ()) if pre is None else (0, pre)
    if ecosystem == "heron":
        epoch, release, rank, number = parsed
        return epoch, release + (0,) * (5 - len(release)), rank, number
    return parsed


def same(left, right, ecosystem):
    return compare_key(left, ecosystem) == compare_key(right, ecosystem)


def newer(left, right, ecosystem):
    return compare_key(left, ecosystem) > compare_key(right, ecosystem)


def older(left, right, ecosystem):
    return compare_key(left, ecosystem) < compare_key(right, ecosystem)

