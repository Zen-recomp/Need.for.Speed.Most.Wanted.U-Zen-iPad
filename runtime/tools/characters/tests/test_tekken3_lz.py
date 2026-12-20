"""The LZ scheme of Tekken 3's 2D items (tekken3/lz.py), on hand-built streams.

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_lz.py'
"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from ttt2char.tekken3 import lz                     # noqa: E402


def ref(distance, length):
    """A reference's two bytes (0 stands for 2048 / 32)."""
    w = (length % 32) << 11 | (distance % 2048)
    return bytes([w >> 8, w & 0xFF])


def group(items):
    """One group: its flag byte, then the items (bytes of one literal, or a reference's 2 bytes)."""
    f = 1 << len(items)                             # the stop mark above the items
    body = b''
    for k, it in enumerate(items):
        if len(it) == 1:
            f |= 1 << k
        body += it
    return bytes([f]) + body


class Decode(unittest.TestCase):
    def test_literals(self):
        stream = group([b'a', b'b', b'c']) + b'\0'
        self.assertEqual(lz.decode(stream), (b'abc', len(stream)))

    def test_seven_literals_in_0xff(self):
        stream = b'\xff' + b'1234567' + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'1234567')

    def test_reference(self):
        stream = group([b'x', b'y', b'z', ref(3, 3)]) + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'xyzxyz')

    def test_overlapping_reference(self):
        """distance 1, length 5: the byte repeated, each copied byte read after it was written"""
        stream = group([b'q', ref(1, 5)]) + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'q' * 6)
        stream = group([b'a', b'b', ref(2, 5)]) + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'abababa')

    def test_length_zero_means_32(self):
        stream = group([b'r', ref(1, 0)]) + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'r' * 33)

    def test_distance_zero_means_2048(self):
        body = bytes(random.Random(3).randrange(256) for _ in range(2048))
        stream = lz.encode_literals(body)[:-1] + group([ref(0, 4)]) + b'\0'
        out = lz.decode(stream)[0]
        self.assertEqual(out, body + body[:4])

    def test_reference_before_the_start_copies_zeros(self):
        stream = group([ref(4, 6), b'k']) + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'\0\0\0\0\0\0k')

    def test_flag_one_carries_no_item(self):
        stream = b'\x01' + group([b'm']) + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'm')

    def test_reference_bytes_are_big_endian(self):
        """w = 0x1805: length 3, distance 5"""
        stream = group([b'1', b'2', b'3', b'4', b'5', b'\x18\x05']) + b'\0'
        self.assertEqual(lz.decode(stream)[0], b'12345123')

    def test_start_and_end(self):
        stream = b'junk' + group([b'a']) + b'\0' + b'tail'
        out, end = lz.decode(stream, 4)
        self.assertEqual((out, stream[end:]), (b'a', b'tail'))

    def test_literal_round_trip(self):
        body = bytes(range(256)) * 3 + b'end'
        self.assertEqual(lz.decode(lz.encode_literals(body))[0], body)
        self.assertEqual(lz.encode_literals(b''), b'\0')

    def test_cut_streams(self):
        for stream in (b'', group([b'a']), b'\x03', b'\x02\x18', b'\xff12'):
            with self.assertRaises(lz.LzError, msg=stream):
                lz.decode(stream)

    def test_limit(self):
        stream = group([b'r', ref(1, 0)]) + b'\0'
        self.assertEqual(len(lz.decode(stream, limit=33)[0]), 33)
        with self.assertRaises(lz.LzError):
            lz.decode(stream, limit=20)


if __name__ == '__main__':
    unittest.main()
