#!/usr/bin/env python3
"""Port the SM-F711B TWRP to SM-F711N (Galaxy Z Flip3, Korean model).

What it does (see README for the reasons behind each step):
  1. kernel / dtb / recovery_dtbo / header values  <- F711N stock recovery
  2. ramdisk                                       <- TWRP (F711B)
  3. ramdisk: model name SM-F711B -> SM-F711N in prop.default
  4. ramdisk: touch modules + touch firmware from the F711N vendor partition,
              loaded by first-stage init via /lib/modules/modules.load.recovery
  5. ramdisk: init.recovery.usb.rc - drop acm.0 from mtp,adb, append patch
  6. kernel : rename built-in param usb_notify_layer.usb_restrict so the
              bootloader's usb_restrict=1 is ignored (USB/ADB would be dead)

Usage:
  port_recovery.py --stock stock_recovery.img --twrp twrp_recovery.img \
      --modules vendor/lib/modules --firmware vendor_firmware_dir \
      --out recovery.img
"""
import argparse
import gzip
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bootimg import BootImage  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH_DIR = os.path.join(HERE, '..', 'patches')

# Load order matters only for readability; every dependency is checked below.
TOUCH_MODULES = [
    'sec_tsp_log', 'sec_common_fn', 'sec_cmd', 'sec_tsp_dumpkey',
    'sec_secure_touch', 'sec_tclm_v2', 'input_booster_lkm',
    'stm_ts',        # main display touch (STM FTS)
    'zinitix_ts',    # cover display touch (Zinitix ZTW522)
]
TOUCH_FIRMWARE = ['fts2ca78y_b2.bin', 'fts9cu80f_b2.bin', 'ztw522_b2.bin']
EXTRA_CMDLINE = ['androidboot.selinux=permissive', 'buildvariant=eng']
USB_RESTRICT_PARAM = b'usb_notify_layer.usb_restrict\x00'
USB_RESTRICT_RENAMED = b'usb_notify_layer.usb_restricX\x00'
ACM_LINK = (b'    symlink /config/usb_gadget/g1/functions/acm.0 '
            b'/config/usb_gadget/g1/configs/b.1/f2\n')


def log(msg):
    print('[port] ' + msg)


def pad(n, p):
    return (p - n % p) % p


# ----------------------------------------------------------------- cpio newc
def cpio_read(buf):
    entries, off = [], 0
    while True:
        magic = buf[off:off + 6]
        if magic not in (b'070701', b'070702'):
            raise ValueError('bad cpio magic at %#x' % off)
        fields = [int(buf[off + 6 + i * 8: off + 14 + i * 8], 16) for i in range(13)]
        namesize, filesize = fields[11], fields[6]
        name = buf[off + 110: off + 110 + namesize - 1].decode()
        doff = off + 110 + namesize
        doff += pad(doff, 4)
        entries.append([magic, fields, name, buf[doff:doff + filesize]])
        off = doff + filesize
        off += pad(off, 4)
        if name == 'TRAILER!!!':
            return entries


def cpio_write(entries):
    out = bytearray()
    for magic, fields, name, data in entries:
        fields = list(fields)
        fields[6] = len(data)
        fields[11] = len(name.encode()) + 1
        out += magic + b''.join(b'%08X' % x for x in fields) + name.encode() + b'\0'
        out += b'\0' * pad(len(out), 4)
        out += data
        out += b'\0' * pad(len(out), 4)
    out += b'\0' * pad(len(out), 512)
    return bytes(out)


class Ramdisk:
    def __init__(self, compressed):
        self.entries = cpio_read(gzip.decompress(compressed))
        self.trailer = self.entries.pop()
        self.names = {e[2] for e in self.entries}
        self.ino = 0x7F000000

    def get(self, name):
        for e in self.entries:
            if e[2] == name:
                return e
        raise KeyError(name)

    def add(self, name, mode, data=b''):
        if name in self.names:
            return
        self.ino += 1
        nlink = 1 if mode & 0o100000 else 2
        self.entries.append([b'070701', [self.ino, mode, 0, 0, nlink, 0, 0, 0, 0, 0, 0, 0, 0],
                             name, data])
        self.names.add(name)

    def pack(self):
        cpio = cpio_write(self.entries + [self.trailer])
        cpio_read(cpio)                           # self-check
        return gzip.compress(cpio, 9, mtime=0)


# ------------------------------------------------------------------- patches
def patch_model(rd, old, new):
    changed = []
    for e in rd.entries:
        if e[2] in ('prop.default', 'system/etc/prop.default') or e[2].endswith('/build.prop'):
            data = e[3].replace(old.encode(), new.encode())
            if data != e[3]:
                e[3] = data
                changed.append(e[2])
    log('model %s -> %s in %s' % (old, new, changed or 'nothing (already done?)'))


def patch_usb_rc(rd):
    e = rd.get('init.recovery.usb.rc')
    data = e[3]
    if data.count(ACM_LINK) != 1:
        raise SystemExit('init.recovery.usb.rc: acm.0 link not found - unexpected TWRP build')
    with open(os.path.join(PATCH_DIR, 'init.recovery.usb.rc.append'), 'rb') as f:
        append = f.read().replace(b'\r\n', b'\n')
    e[3] = data.replace(ACM_LINK, b'') + append
    log('init.recovery.usb.rc: removed acm.0 from mtp,adb, appended usb_notify writes')


def read_modules_dep(mod_dir):
    deps = {}
    with open(os.path.join(mod_dir, 'modules.dep')) as f:
        for line in f:
            key, _, val = line.partition(':')
            deps[os.path.basename(key.strip())] = [os.path.basename(x) for x in val.split()]
    return deps


def inject_touch(rd, mod_dir, fw_dir, kernel_release):
    deps = read_modules_dep(mod_dir)
    for i, m in enumerate(TOUCH_MODULES):
        for dep in deps[m + '.ko']:
            if dep[:-3] not in TOUCH_MODULES[:i]:
                raise SystemExit('%s needs %s, which is not loaded before it' % (m, dep))
        ko = open(os.path.join(mod_dir, m + '.ko'), 'rb').read()
        vm = re.search(rb'vermagic=(\S+)', ko)
        if not vm or vm.group(1).decode() != kernel_release:
            raise SystemExit('%s.ko vermagic %s != kernel %s (modules from another firmware?)'
                             % (m, vm and vm.group(1).decode(), kernel_release))

    for d in ('lib', 'lib/modules', 'lib/firmware'):
        rd.add(d, 0o040755)
    dep_txt = load_txt = ''
    for m in TOUCH_MODULES:
        ko = m + '.ko'
        rd.add('lib/modules/' + ko, 0o100644, open(os.path.join(mod_dir, ko), 'rb').read())
        dep_txt += '/lib/modules/%s:%s\n' % (ko, ''.join(' /lib/modules/' + x for x in deps[ko]))
        load_txt += ko + '\n'
    rd.add('lib/modules/modules.dep', 0o100644, dep_txt.encode())
    rd.add('lib/modules/modules.load', 0o100644, load_txt.encode())
    rd.add('lib/modules/modules.load.recovery', 0o100644, load_txt.encode())
    rd.add('lib/modules/modules.alias', 0o100644, b'')
    rd.add('lib/modules/modules.softdep', 0o100644, b'')
    for fw in sorted(TOUCH_FIRMWARE):
        rd.add('lib/firmware/' + fw, 0o100644, open(os.path.join(fw_dir, fw), 'rb').read())
    log('touch: %d modules + %d firmware files -> /lib' % (len(TOUCH_MODULES), len(TOUCH_FIRMWARE)))


def patch_kernel_usb_restrict(kernel):
    n = kernel.count(USB_RESTRICT_PARAM)
    if n != 1:
        raise SystemExit('kernel: expected 1 copy of usb_notify_layer.usb_restrict, found %d' % n)
    log('kernel: usb_notify_layer.usb_restrict -> usb_restricX (bootloader value ignored)')
    return kernel.replace(USB_RESTRICT_PARAM, USB_RESTRICT_RENAMED)


def kernel_release(kernel):
    m = re.search(rb'Linux version (\S+)', kernel)
    if not m:
        raise SystemExit('stock kernel must be an uncompressed arm64 Image')
    return m.group(1).decode()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--stock', required=True, help='F711N stock recovery.img (decompressed)')
    ap.add_argument('--twrp', required=True, help='F711B TWRP recovery.img')
    ap.add_argument('--modules', required=True, help='dir with F711N vendor /lib/modules')
    ap.add_argument('--firmware', required=True, help='dir with the touch firmware .bin files')
    ap.add_argument('--out', required=True, help='output recovery.img')
    ap.add_argument('--model', default='SM-F711N')
    ap.add_argument('--no-usb-restrict-patch', action='store_true',
                    help='do not touch the kernel (USB/ADB will not work)')
    args = ap.parse_args()

    stock = BootImage.load(args.stock)
    twrp = BootImage.load(args.twrp)
    release = kernel_release(stock.kernel)
    log('stock: %s, kernel %s, patch %s' % (stock.name, release, stock.info()['os_patch_level']))
    log('twrp : %s, patch %s' % (twrp.name, twrp.info()['os_patch_level']))

    rd = Ramdisk(twrp.ramdisk)
    patch_model(rd, 'SM-F711B', args.model)
    inject_touch(rd, args.modules, args.firmware, release)
    patch_usb_rc(rd)

    out = BootImage()
    for attr in ('page_size', 'kernel_addr', 'ramdisk_addr', 'second_addr', 'tags_addr',
                 'dtb_addr', 'os_version', 'name', 'header_size', 'recovery_dtbo', 'dtb'):
        setattr(out, attr, getattr(stock, attr))
    out.kernel = stock.kernel if args.no_usb_restrict_patch else patch_kernel_usb_restrict(stock.kernel)
    out.ramdisk = rd.pack()
    out.cmdline = stock.cmdline
    for extra in EXTRA_CMDLINE:
        if extra not in out.cmdline:
            out.cmdline += ' ' + extra

    data = out.build()
    with open(args.out, 'wb') as f:
        f.write(data)
    log('wrote %s (%d bytes)' % (args.out, len(data)))


if __name__ == '__main__':
    main()
