# TWRP for Galaxy Z Flip3 SM-F711N (Korea)

SM-F711B용 TWRP 3.6.2(b2q)를 국내판 **SM-F711N**에서 쓸 수 있게 다시 만드는 스크립트입니다.
F711N 순정 펌웨어(AP)와 F711B TWRP를 넣으면 Odin으로 플래시할 수 있는 `recovery.img` / `.tar`가 만들어집니다.

> **English summary** — Scripts that rebuild the SM-F711B TWRP 3.6.2 for the Korean SM-F711N.
> They take the F711N stock kernel/dtb/recovery_dtbo, keep the TWRP ramdisk, add the touch
> kernel modules + firmware from the F711N vendor partition, and neutralise the bootloader's
> `usb_notify_layer.usb_restrict=1` so USB/ADB/MTP work. No firmware or TWRP binaries are
> included; you supply them.

테스트한 환경: SM-F711N, 펌웨어 **F711NKSSFKZH5**, TWRP-3.6.2_b2q_v1.0.1 (F711B).

---

## 왜 F711B TWRP가 F711N에서 안 되나

| 증상 | 원인 | 이 스크립트의 해결 방법 |
|---|---|---|
| 무한 부팅, TWRP 진입 불가 | F711B TWRP의 커널·dtb가 2022년 F711B 펌웨어 기준(5.4.86 커스텀 커널). 최신 F711N 부트로더·펌웨어와 맞지 않음 | 커널, dtb, recovery_dtbo, 헤더 값(보안 패치 레벨 등)을 **F711N 순정 리커버리**에서 가져옴 |
| 화면은 켜지지만 터치가 안 됨 | 예전 커널에는 터치 드라이버가 내장돼 있었지만, 순정 커널에서는 `/vendor/lib/modules`의 모듈로 분리돼 있음. 리커버리는 이 모듈을 불러오지 않음 | vendor에서 터치 모듈 9개와 터치 펌웨어 3개를 꺼내 램디스크 `/lib/modules`, `/lib/firmware`에 넣음. TWRP의 1단계 init이 `modules.load.recovery`를 읽어 SELinux 정책이 적용되기 전에 자동으로 로드 |
| PC에서 ADB/MTP가 전혀 안 잡힘 (장치 관리자에도 안 뜸) | 부트로더가 커널에 `usb_notify_layer.usb_restrict=1`을 넘김. 이 값이 1이면 커널이 USB 데이터 통신을 시작하지 않음. 정상 부팅에서는 안드로이드가 처리하지만 리커버리에서는 아무도 풀어주지 않고, sysfs도 읽기 전용 | 커널 이미지 안의 파라미터 이름을 `usb_restrict`에서 `usb_restricX`로 **1바이트만** 바꿈. 부트로더 값이 무시되고 기본값 0이 유지됨 |

### 참고: 함께 들어가는 작은 수정
- `prop.default`의 모델명을 `SM-F711B`에서 `SM-F711N`으로 바꿉니다.
- `init.recovery.usb.rc`
  - `mtp,adb` 구성에서 `acm.0`(시리얼)을 뺍니다.
  - [`patches/init.recovery.usb.rc.append`](patches/init.recovery.usb.rc.append)를 덧붙입니다. 이 sysfs 쓰기는 USB를 살리는 데 효과가 없었습니다. 실제 해결은 위의 커널 패치입니다. 실기기에서 검증한 빌드와 같은 결과를 내기 위해 남겨 두었고, 동작에 해는 없습니다.
- 커널 cmdline에 `androidboot.selinux=permissive buildvariant=eng`를 덧붙입니다. 원래 TWRP 이미지에 있던 옵션입니다.

### 넣는 터치 모듈 / 펌웨어
- 모듈: `sec_tsp_log` `sec_common_fn` `sec_cmd` `sec_tsp_dumpkey` `sec_secure_touch` `sec_tclm_v2` `input_booster_lkm` `stm_ts`(메인 화면) `zinitix_ts`(커버 화면)
- 펌웨어: `fts2ca78y_b2.bin` `fts9cu80f_b2.bin` `ztw522_b2.bin`
- 빌드할 때 각 모듈의 vermagic이 순정 커널 버전과 같은지 검사합니다. 다른 펌웨어의 모듈이 섞이면 빌드가 멈춥니다.

---

## 준비물

- **Linux 또는 WSL** (Ubuntu 기준)
  ```bash
  sudo apt install python3 lz4 e2fsprogs
  ```
- **F711N 순정 펌웨어의 AP 파일**: 예) `AP_F711NKSSFKZH5_..._meta_OS15.tar`
  - 실제로 쓰는 펌웨어와 **같은 버전**이어야 합니다. 커널과 모듈이 그 버전에 묶여 있습니다.
- **F711B용 TWRP**: `TWRP-3.6.2_b2q_v1.0.1.tar` (`.img`도 됩니다)
- 여유 공간 약 3GB. super.img에서 vendor(약 1.9GB)만 스트리밍으로 꺼내므로, super 전체를 풀지는 않습니다.

## 빌드

```bash
git clone <이 저장소> && cd twrp-f711n-port
chmod +x build.sh
./build.sh /path/to/AP_F711NKSSFKZH5_....tar /path/to/TWRP-3.6.2_b2q_v1.0.1.tar out
```

- 중간 파일은 `work/`에 생깁니다. 다른 위치를 쓰려면 `WORK=/경로 ./build.sh ...`처럼 지정합니다. WSL에서는 리눅스 쪽 경로(예: `~/twrp-work`)가 훨씬 빠릅니다.
- `work/vendor.img`가 이미 있으면 vendor 추출을 건너뜁니다. 펌웨어 버전을 바꿀 때는 `work/`를 지우고 다시 빌드하세요.

### 결과물 (`out/`)

| 파일 | 용도 |
|---|---|
| `TWRP-3.6.2_b2q_F711N_<펌웨어>.tar` | Odin **AP** 슬롯 |
| `TWRP-3.6.2_b2q_F711N_<펌웨어>.tar.md5` | 같은 내용, md5 검증 포함 |
| `recovery_TWRP-3.6.2_b2q_F711N_<펌웨어>.img` | TWRP의 Install → Install Image → Recovery |

## 플래시

> ⚠️ 부트로더 언락이 필요하고, 데이터가 지워질 수 있으며, Knox 워런티 비트가 올라갑니다. 모든 책임은 사용자에게 있습니다.

1. 부트로더를 언락합니다. 아직 안 했다면 `vbmeta_disabled.tar`(AVB 검증 끄기, flags=3)를 같이 플래시합니다.
2. Odin에서 **Auto Reboot를 끕니다**.
3. AP 슬롯에 `TWRP-...F711N_<펌웨어>.tar`(필요하면 vbmeta도 함께)를 넣고 Start를 누릅니다.
4. 플래시가 끝나면 바로 **볼륨 업 + 전원**으로 리커버리에 들어갑니다. 시스템으로 먼저 부팅하면 순정 리커버리로 되돌아갈 수 있습니다.
5. 데이터를 쓰려면 Wipe → Format Data가 필요할 수 있습니다.

## 동작 확인

TWRP의 Advanced → Terminal에서 아래 명령을 실행합니다.

```sh
cat /sys/mod*/usb_notify*/parameters/*     # 0 이어야 함 (USB 제한 해제)
cat /sys/class/udc/*/state                 # 케이블 연결 시 configured
lsmod                                      # stm_ts, zinitix_ts 등이 보여야 함
```

PC에서는 장치 관리자에 SAMSUNG Android 장치가 보이고 `adb devices`에 잡혀야 합니다. Samsung USB 드라이버가 필요합니다.

## 알려진 제한

- 다른 펌웨어 버전에서는 테스트하지 않았습니다. 새 펌웨어에서는 **그 펌웨어의 AP로 다시 빌드**하세요.
  - `usb_restrict` 문자열이 커널에 정확히 하나 있는지, 모듈 vermagic이 맞는지는 스크립트가 검사합니다.
- 데이터 암호화 해제(decrypt)는 확인하지 않았습니다. TWRP 원본이 Android 11 소스로 빌드된 것이라 최신 펌웨어에서는 안 될 수 있습니다.
- 출력 이미지는 AVB 서명이 없습니다. vbmeta 검증을 꺼야 부팅됩니다.

## 저장소 구성

```
build.sh                          전체 파이프라인 (AP tar + TWRP → Odin tar)
tools/port_recovery.py            커널·램디스크 조합과 패치 (핵심 로직)
tools/bootimg.py                  Android boot image v2 읽기/쓰기
tools/lp_extract.py               sparse super.img에서 논리 파티션 하나를 스트리밍 추출
patches/init.recovery.usb.rc.append
```

이 저장소에는 **펌웨어, 커널, TWRP 바이너리가 들어 있지 않습니다**. Samsung 펌웨어와 TWRP 이미지는 각자 받아서 사용하세요.

## Credits

- [TWRP](https://twrp.me/) — TeamWin Recovery Project
- SM-F711B(b2q) TWRP 3.6.2 원본 빌드 제작자
- 이 저장소는 F711N 이식용 스크립트만 담고 있습니다.

## License

스크립트는 [MIT License](LICENSE)입니다. TWRP와 Samsung 펌웨어는 각자의 라이선스를 따릅니다.
