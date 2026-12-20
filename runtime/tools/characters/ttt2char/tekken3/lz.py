"""The LZ scheme of Tekken 3's 2D items (the select-screen portraits and other pictures of TEKKEN3.BNS), decoded.

A stream is a run of groups. Each group starts with a flag byte f; f == 0 ends the stream. The items of a group are
taken from f's lowest bit up, f shifted right after each, while f >= 2 (the highest set bit is a stop mark: 0xFF
carries 7 items, 0x80 seven references, 0x01 none):
    bit 1   a literal: one byte copied to the output
    bit 0   a reference: big-endian u16 w; distance = w & 0x7FF (0 means 2048), length = w >> 11 (0 means 32);
            `length` bytes are copied one by one from `distance` bytes back in the output (so a reference may
            overlap the bytes it writes)
A reference that reaches back before the output's start copies zeros (the program reads whatever lies before its
buffer; in the game's items those are zeros).

Written for this project from the format (no third-party code).
"""


class LzError(ValueError):
    """The stream is cut short or its output grows past the limit asked for."""


def decode(src, start=0, limit=None):
    """Decode the stream at src[start:] -> (output bytes, index just after the end flag). limit: the most output
    bytes allowed (None: no limit); LzError when it is passed or the input ends before the end flag."""
    out = bytearray()
    i, n = start, len(src)
    while True:
        if i >= n:
            raise LzError('the stream ends without its end mark')
        f = src[i]
        i += 1
        if f == 0:
            return bytes(out), i
        while f >= 2:
            if f & 1:
                if i >= n:
                    raise LzError('the stream ends inside a literal')
                out.append(src[i])
                i += 1
            else:
                if i + 2 > n:
                    raise LzError('the stream ends inside a reference')
                w = src[i] << 8 | src[i + 1]
                i += 2
                distance = w & 0x7FF or 0x800
                length = w >> 11 or 32
                p = len(out) - distance
                if p >= 0 and p + length <= len(out):
                    out += out[p:p + length]
                else:
                    for _ in range(length):
                        out.append(out[p] if p >= 0 else 0)
                        p += 1
            f >>= 1
            if limit is not None and len(out) > limit:
                raise LzError('the output grows past %d bytes' % limit)


def encode_literals(data):
    """A stream of `data` as literals only (7 per group): for tests and made-up items."""
    out = bytearray()
    for k in range(0, len(data), 7):
        chunk = data[k:k + 7]
        out.append((1 << len(chunk)) | ((1 << len(chunk)) - 1))
        out += chunk
    out.append(0)
    return bytes(out)
