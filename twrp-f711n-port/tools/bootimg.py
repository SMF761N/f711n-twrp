#!/usr/bin/env python3
"""Minimal Android boot image (header v0-v2) reader/writer.

Only what is needed to rebuild a Samsung recovery image:
  * parse the header and split kernel / ramdisk / second / recovery_dtbo / dtb
  * write a header v2 image back (mkbootimg-compatible layout, SHA-1 id)

Usage:
  bootimg.py info   <recovery.img>
  bootimg.py unpack <recovery.img> <out_dir>
"""
import hashlib
import json
import os
import struct
import sys

BOOT_MAGIC = b'ANDROID!'
# magic, kernel_size, kernel_addr, ramdisk_size, ramdisk_addr, second_size,
# second_addr, tags_addr, page_size, header_version, os_version, name[16],
# cmdline[512], id[32], extra_cmdline[1024]
V0_FMT = '<8s10I16s512s32s1024s'
V0_SIZE = struct.calcsize(V0_FMT)          # 1632
SAMSUNG_TAIL = b'SEANDROIDENFORCE'


def _pad(n, page):
    return (page - n % page) % page


class BootImage:
    def __init__(self):
        self.header_version = 2
        self.page_size = 4096
        self.kernel_addr = self.ramdisk_addr = self.second_addr = 0
        self.tags_addr = self.dtb_addr = 0
        self.os_version = 0
        self.name = ''
        self.cmdline = ''
        self.header_size = 1660
        self.kernel = self.ramdisk = self.second = b''
        self.recovery_dtbo = self.dtb = b''

    # ------------------------------------------------------------------ read
    @classmethod
    def load(cls, path):
        with open(path, 'rb') as f:
            data = f.read()
        if data[:8] != BOOT_MAGIC:
            raise ValueError('%s: not an Android boot image' % path)
        img = cls()
        (_, ksz, img.kernel_addr, rsz, img.ramdisk_addr, ssz, img.second_addr,
         img.tags_addr, img.page_size, img.header_version, img.os_version,
         name, cmd, _id, extra) = struct.unpack_from(V0_FMT, data, 0)
        if img.header_version > 2:
            raise ValueError('header v%d is not supported' % img.header_version)
        img.name = name.rstrip(b'\0').decode()
        img.cmdline = (cmd.rstrip(b'\0') + extra.rstrip(b'\0')).decode()
        off = V0_SIZE
        rdsz = dtbsz = 0
        if img.header_version >= 1:
            rdsz, _rdoff, img.header_size = struct.unpack_from('<IQI', data, off)
            off += 16
        if img.header_version >= 2:
            dtbsz, img.dtb_addr = struct.unpack_from('<IQ', data, off)
        pos = img.page_size
        for attr, size in (('kernel', ksz), ('ramdisk', rsz), ('second', ssz),
                           ('recovery_dtbo', rdsz), ('dtb', dtbsz)):
            setattr(img, attr, data[pos:pos + size])
            pos += size + _pad(size, img.page_size)
        return img

    # ----------------------------------------------------------------- write
    def build(self, samsung_tail=True):
        if self.header_version != 2:
            raise ValueError('only header v2 output is implemented')
        page = self.page_size
        sha = hashlib.sha1()
        for blob in (self.kernel, self.ramdisk, self.second,
                     self.recovery_dtbo, self.dtb):
            sha.update(blob)
            sha.update(struct.pack('<I', len(blob)))
        boot_id = sha.digest() + b'\0' * 12

        cmd = self.cmdline.encode()
        main, extra = cmd[:511], cmd[511:]
        if len(extra) >= 1024:
            raise ValueError('cmdline too long')

        rdtbo_off = page + sum(len(x) + _pad(len(x), page)
                               for x in (self.kernel, self.ramdisk, self.second))
        hdr = struct.pack(V0_FMT, BOOT_MAGIC, len(self.kernel), self.kernel_addr,
                          len(self.ramdisk), self.ramdisk_addr, len(self.second),
                          self.second_addr, self.tags_addr, page, 2,
                          self.os_version, self.name.encode(), main, boot_id, extra)
        hdr += struct.pack('<IQI', len(self.recovery_dtbo),
                           rdtbo_off if self.recovery_dtbo else 0, self.header_size)
        hdr += struct.pack('<IQ', len(self.dtb), self.dtb_addr)
        out = bytearray(hdr + b'\0' * _pad(len(hdr), page))
        for blob in (self.kernel, self.ramdisk, self.second,
                     self.recovery_dtbo, self.dtb):
            out += blob + b'\0' * _pad(len(blob), page)
        if samsung_tail:
            out += SAMSUNG_TAIL
        return bytes(out)

    def info(self):
        def patch_level(v):
            p = v & 0x7ff
            return '%04d-%02d' % (2000 + (p >> 4), p & 0xf)
        return {
            'header_version': self.header_version, 'page_size': self.page_size,
            'name': self.name, 'os_patch_level': patch_level(self.os_version),
            'os_version': hex(self.os_version), 'cmdline': self.cmdline,
            'kernel': len(self.kernel), 'ramdisk': len(self.ramdisk),
            'second': len(self.second), 'recovery_dtbo': len(self.recovery_dtbo),
            'dtb': len(self.dtb),
        }


def main(argv):
    if len(argv) < 3 or argv[1] not in ('info', 'unpack'):
        sys.exit(__doc__)
    img = BootImage.load(argv[2])
    print(json.dumps(img.info(), indent=1))
    if argv[1] == 'unpack':
        if len(argv) < 4:
            sys.exit(__doc__)
        os.makedirs(argv[3], exist_ok=True)
        for part in ('kernel', 'ramdisk', 'second', 'recovery_dtbo', 'dtb'):
            with open(os.path.join(argv[3], part), 'wb') as f:
                f.write(getattr(img, part))


if __name__ == '__main__':
    main(sys.argv)
