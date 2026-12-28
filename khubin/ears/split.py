"""Takes a part out of an ONNX network, so that it can run on its own.

The decoder comes as one network of two halves: a slow one that only depends on the text so far, and a quick one that
joins it with the sound. The search asks about the same text again and again with other sound; running only the quick
half then saves most of the time, and most of all on a busy computer. An ONNX file is a protobuf message: a list of
fields, each with a number, which can be sorted into two without any library.
"""
from __future__ import annotations

from typing import Iterator

# Numbers of the fields that matter here, from onnx.proto
_GRAPH = 7                                                          # in a model
_NODE, _GRAPH_NAME, _WEIGHTS, _INPUT, _OUTPUT = 1, 2, 5, 11, 12     # in a graph
_NODE_INPUT, _NODE_OUTPUT = 1, 2                                    # in a node
_WEIGHTS_NAME = 8
_FLOAT = 1


def _number(data: memoryview, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return value, at


def _fields(data: memoryview) -> Iterator[tuple[int, memoryview, memoryview]]:
    """(number, content, the whole field) of every field; the content only of those that have a length."""
    at = 0
    while at < len(data):
        start = at
        key, at = _number(data, at)
        kind, content = key & 7, data[:0]
        if kind == 0:
            _, at = _number(data, at)
        elif kind == 2:
            size, at = _number(data, at)
            content = data[at:at + size]
            at += size
        elif kind in (1, 5):
            at += 8 if kind == 1 else 4
        else:
            raise ValueError("not an ONNX file")
        yield key >> 3, content, data[start:at]


def _bytes(number: int, content: bytes) -> bytes:
    """A field with a length."""
    def packed(n: int) -> bytes:
        out = bytearray()
        while n > 127:
            out.append(n & 127 | 128)
            n >>= 7
        return bytes(out) + bytes([n])

    return packed(number << 3 | 2) + packed(len(content)) + content


def _tensor(name: str, shape: tuple[str | int, ...]) -> bytes:
    """The description of an input or output of floats. shape: a name for each size that may vary."""
    dims = b"".join(_bytes(1, _bytes(2, d.encode()) if isinstance(d, str) else b"\x08" + _varint(d)) for d in shape)
    return _bytes(1, name.encode()) + _bytes(2, _bytes(1, bytes([0x08, _FLOAT]) + _bytes(2, dims)))


def _varint(n: int) -> bytes:
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    return bytes(out) + bytes([n])


def part(model: bytes, inputs: dict[str, tuple[str | int, ...]], outputs: dict[str, tuple[str | int, ...]]) -> bytes:
    """The piece of `model` between these places. Places in the middle of it need their shape; the model's own inputs
    and outputs are described in the file, their shape stays empty here."""
    top = list(_fields(memoryview(model)))
    graph = list(_fields(next(content for number, content, _ in top if number == _GRAPH)))
    names = lambda content, which: [bytes(c).decode() for n, c, _ in _fields(content) if n == which]
    described = {names(content, 1)[0]: whole for number, content, whole in graph if number in (_INPUT, _OUTPUT)}
    nodes = [(names(content, _NODE_INPUT), names(content, _NODE_OUTPUT), whole) for number, content, whole in graph if number == _NODE]

    needed, kept = set(outputs), []
    for takes, gives, whole in reversed(nodes):             # a node stands behind everything it depends on
        if needed.intersection(gives) and not set(gives) <= set(inputs):
            needed.update(t for t in takes if t not in inputs)
            kept.append(whole)
    weights = [whole for number, content, whole in graph if number == _WEIGHTS and names(content, _WEIGHTS_NAME)[0] in needed]

    def ends(places: dict[str, tuple[str | int, ...]], number: int) -> list[bytes]:
        return [_bytes(number, _tensor(name, shape)) if shape else bytes(described[name]) for name, shape in places.items()]

    new = b"".join([*map(bytes, reversed(kept)), _bytes(_GRAPH_NAME, b"part"), *map(bytes, weights), *ends(inputs, _INPUT), *ends(outputs, _OUTPUT)])
    return b"".join(_bytes(_GRAPH, new) if number == _GRAPH else bytes(whole) for number, _, whole in top)
