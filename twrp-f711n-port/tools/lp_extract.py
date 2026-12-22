#!/usr/bin/env python3
"""Extract one logical partition from a *sparse* super.img read from stdin.

The image is streamed, so the multi-GB super.img never has to be unpacked to
disk: only the requested partition is written.

  tar -xOf AP_xxx.tar super.img.lz4 | lz4 -dc | lp_extract.py vendor vendor.img

Supports Android sparse format (raw / fill / don't-care / crc32 chunks) and
LP metadata (liblp) with a single block device and linear extents.
"""
import struct
import sys

SPARSE_MAGIC = 0xED26FF3A
LP_GEOMETRY_MAGIC = 0x616C4467
LP_HEADER_MAGIC = 0x414C5030
LP_RESERVED = 4096                 # bytes before the geometry
LP_GEOMETRY_SIZE = 4096            # geometry is stored twice
HEAD_BYTES = 1 << 20               # enough to hold geometry + primary metadata
SECTOR = 512


def read_exact(f, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = f.read(n - len(buf))
        if not chunk:
            raise EOFError('unexpected end of input')
        buf += chunk
    return bytes(buf)


def skip(f, n):
    while n:
        chunk = f.read(min(n, 1 << 22))
        if not chunk:
            raise EOFError('unexpected end of input')
        n -= len(chunk)


def parse_lp(buf, want):
    gmagic, = struct.unpack_from('<I', buf, LP_RESERVED)
    if gmagic != LP_GEOMETRY_MAGIC:
        raise ValueError('LP geometry not found (not a super image?)')
    m = LP_RESERVED + LP_GEOMETRY_SIZE * 2
    hmagic, _maj, _min, hsize = struct.unpack_from('<IHHI', buf, m)
    if hmagic != LP_HEADER_MAGIC:
        raise ValueError('LP metadata header not found')
    # magic, major, minor, header_size, header_checksum[32], tables_size,
    # tables_checksum[32], then 4 table descriptors (offset, count, entry_size)
    q = m + 4 + 2 + 2 + 4 + 32 + 4 + 32
    tables = [struct.unpack_from('<III', buf, q + i * 12) for i in range(4)]
    base = m + hsize
    p_off, p_num, p_size = tables[0]
    e_off, e_num, e_size = tables[1]
    extents = [struct.unpack_from('<QIQI', buf, base + e_off + i * e_size)
               for i in range(e_num)]
    parts = {}
    for i in range(p_num):
        b = base + p_off + i * p_size
        name = buf[b:b + 36].rstrip(b'\0').decode()
        _attr, first, count, _group = struct.unpack_from('<IIII', buf, b + 36)
        parts[name] = extents[first:first + count]
    sizes = {k: sum(e[0] for e in v) * SECTOR for k, v in parts.items()}
    print('super partitions (MiB): %s' %
          {k: v >> 20 for k, v in sizes.items()}, file=sys.stderr)
    if want not in parts:
        raise KeyError('partition %r not in super (have: %s)' % (want, ', '.join(parts)))
    out, out_off = [], 0
    for num_sectors, target_type, target_data, target_source in parts[want]:
        if target_type != 0 or target_source != 0:
            raise ValueError('only linear extents on block device 0 are supported')
        start = target_data * SECTOR
        out.append((start, start + num_sectors * SECTOR, out_off))
        out_off += num_sectors * SECTOR
    return out, out_off


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    want, out_path = sys.argv[1], sys.argv[2]
    f = sys.stdin.buffer

    magic, _maj, _min, fhs, chs, blk, _tblks, nchunks, _ = struct.unpack(
        '<IHHHHIIII', read_exact(f, 28))
    if magic != SPARSE_MAGIC:
        sys.exit('input is not an Android sparse image')
    read_exact(f, fhs - 28)

    head = bytearray(HEAD_BYTES)
    extents = None
    total = written = pos = 0

    def overlaps(n):
        return [(s, e, o) for s, e, o in extents if max(s, pos) < min(e, pos + n)]

    with open(out_path, 'wb') as out:
        def put(data, n):
            nonlocal written
            for s, e, o in overlaps(n):
                a, b = max(s, pos), min(e, pos + n)
                out.seek(o + a - s)
                out.write(data[a - pos:b - pos])
                written += b - a

        for _ in range(nchunks):
            ctype, _r, csz, _tsz = struct.unpack('<HHII', read_exact(f, chs)[:12])
            n = csz * blk
            if ctype == 0xCAC1:                                   # raw
                if extents is None or overlaps(n):
                    data = read_exact(f, n)
                    if pos < HEAD_BYTES:
                        k = min(n, HEAD_BYTES - pos)
                        head[pos:pos + k] = data[:k]
                    if extents is None and pos + n >= HEAD_BYTES:
                        extents, total = parse_lp(bytes(head), want)
                    if extents:
                        put(data, n)
                else:
                    skip(f, n)
            elif ctype == 0xCAC2:                                 # fill
                fill = read_exact(f, 4)
                if pos < HEAD_BYTES:
                    k = min(n, HEAD_BYTES - pos)
                    head[pos:pos + k] = (fill * (k // 4 + 1))[:k]
                if extents and fill != b'\0\0\0\0':
                    put(fill * (n // 4), n)
            elif ctype == 0xCAC3:                                 # don't care
                pass
            elif ctype == 0xCAC4:                                 # crc32
                read_exact(f, 4)
            else:
                raise ValueError('unknown sparse chunk type %#x' % ctype)
            pos += n
            if extents is None and pos >= HEAD_BYTES:
                extents, total = parse_lp(bytes(head), want)
            if extents and pos >= max(e for _, e, _ in extents):
                break                       # partition complete; stop reading
        if extents is None:
            sys.exit('LP metadata was never found')
        out.truncate(total)
    print('extracted %s: %d bytes (%d bytes of data)' % (want, total, written),
          file=sys.stderr)


if __name__ == '__main__':
    main()
