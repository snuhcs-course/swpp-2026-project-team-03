# 핵심 24곡: R과 하위 네 변형의 공통 경계 수정 재생성

2026-11-27 GPU05에서 실행했다. 기존 R·v1·v2와 운영 pipeline·DB는 수정하지 않았다. 새 R은 `/work/core_riff_boundary_unified_20261127/`, 새 하위 네 변형은 `/work/core_latent_parts_boundary_unified_20261127/`에 저장했다. 로컬 [곡명별 MIDI](곡명별%20MIDI)에는 R 24개와 하위 96개를 곡명으로 복사했다. [핵심 네 곡 비교 폴더](../rocky-piano-synth-4song-comparison)에는 45번 R 및 46–49번 하위 변형을 추가했다. ZIP은 만들지 않았다.

## 입력·출력 계약과 코드

입력은 기존 드럼 기준 시각 보정·Beat This! 정렬 완료 `/work/drum_sync_priority_20261125/transcription/<구분>/<ID>/{raw.mid,aligned.mid,status.json}`과 이전 R의 비교 상태·MIDI다. 하위 네 변형은 **이번에 새로 생성한 R**의 `R.mid`와 `status.json`을 입력으로 사용한다. 음향 보조 변형만 보관된 piano/other WAV를 읽는다. 분리·MuScriptor·박 정렬은 재실행하지 않았다. 출력은 변형별 MIDI 및 곡별 `status.json`이며, 입력·출력 SHA-256과 메인 선택·리프 후보·두 손 감사가 기록된다.

공통 규칙은 (1) `bar_base.segment_bars`에서 마디 첫 박의 `1e-6s` 경계 허용 오차, (2) `riff_base.collect_features`와 변경 마디 판정의 같은 허용 오차, (3) `core_base.isolated_short_bursts`의 마디·±2마디 창 경계 허용 오차, (4) `piano_other_duration_priority_20261125.repeated_ids`의 정확히 0.375/2/4박 비교에 `1e-6s` 허용 오차다. 후자의 반복 플래그는 기존 동일 음 3회 판정이며, R의 반복 **멜로디 구절** 점수와는 별개다.

`run_r.py`가 R 생성, `run.py`가 하위 네 변형을 실행한다. `pods-r.yaml`의 GPU05(ferrari) CPU Pod 3개가 명단 1–8·9–16·17–24를 처리한 뒤, `pods-latent.yaml`의 Pod 3개가 같은 분할로 하위 MIDI를 처리했다. Europe 1곡은 `pod-smoke-r.yaml`로 먼저 점검했다. 각 Pod는 CPU 2·메모리 8Gi 제한이다. 사용한 ConfigMap은 `rocky-core-boundary-scripts-20261127`이다.

| 재현 파일 | SHA-256 |
| --- | --- |
| `run.py` | `1D5A99CFE3DA8DC8E598DCAE101E5A4CB689DB5287A3A8B1BCF032697B3F1C34` |
| `run_r.py` | `441A8183152207F22B860EA7DD4FB65BA95533331BF0B8B642FDEB0ACC823067` |
| `riff_base.py` | `93B2D24D9BE47405E9CF4391599C66861B733F712CF448530CD78AE520F6DC1D` |
| `bar_base.py` | `2F96AF10AEFB23C0F0F3E9B4C9C6F8251E4B341364FE4BC1484B39A21C337D82` |
| `core_base.py` | `4CF93DAF1CDE9FF68B6653F39D98A0D8ECC6A7505B93A873B7CA1BC0CF1CD126` |
| `piano_other_duration_priority_20261125.py` | `6E0BF1F74B6960EEE86452F299105C8E184971015617BDE11548ECCDE62FD3C5` |
| `core_manifest.tsv` | `1F2DC9E5FC5C77FD5920CCA983AC1131FAD8B7DD9B2E020039BBB5FCAADC0536` |

## 변경 마디: 원인을 분리한 읽기 전용 재계산

기존 코드의 재계산은 저장된 R 메인과 **0마디 차이**여서 비교 기준을 확인했다. 아래의 처음 두 열은 **마디 시각 경계만** 보정했을 때이며, 마지막 열은 정확히 2박 반복음 문턱 보정이 추가로 일으킨 R 메인 변화다. 마디 번호는 1부터 시작한다.

| 곡 | 시각 경계만: R 메인 변경 | 시각 경계만: 리프 후보 구간 출현/소멸 | 반복음 문턱 추가: R 메인 변경 |
| --- | --- | --- | --- |
| Europe — The Final Countdown | **25–37** | **25** | — |
| 검정치마 — Antifreeze | **90–92, 102–103** | **100–103** | **88** |
| Imagine Dragons — Warriors | **47–51** | — | — |
| Lady Gaga·Bruno Mars — Die With A Smile | — | **77–82** | — |
| 신해철 — 그대에게 | — | **111–116** | **68** |
| Oasis — Don't Look Back In Anger | — | — | **53, 70** |

시각 경계만의 R 메인 변경은 **23마디**, 리프 후보 구간 출현/소멸은 **17마디**다. 새 R에 **두 경계 수정 모두** 적용하면 R 메인은 **27마디** 달라진다. 메인 라벨은 Europe 25마디 `piano_merged→synth_lead`, 26–33마디 `brass_section→synth_lead`, 34–37마디 `brass_section→piano_merged`; Antifreeze 88마디 `synth_lead→brass_section`, 90–92·102–103마디 `synth_strings→synth_lead`; Warriors 47–51마디 `piano_merged→organ`; 신해철 68마디 `piano_merged→synth_lead`; Oasis 53마디 `organ→piano_merged`, 70마디 `piano_merged→organ`이다.

새 R의 리프 후보 **구간 출현/소멸**은 19마디다. Antifreeze 93–94마디 변화가 추가됐다. 또한 후보 구간 자체는 그대로지만 후보 **라벨**이 달라진 Warriors 75–83마디가 있어, *후보 내용까지* 비교하면 총 **28마디**가 다르다. 이전의 17마디는 시각 경계만의 구간 출현/소멸을 센 값이며 후보 라벨 전체 비교와 구분해야 한다.

## Alpha 결과와 Beta UAT

점검 Pod와 R용/하위용 Pod 6개가 모두 exit 0이었다. R 상태 24개와 하위 상태 24개가 `complete`다. `python verify_r.py`와 `python verify_copy.py`가 R MIDI 24개와 하위 MIDI 96개의 로컬 SHA-256·MIDI 헤더를 검증한다. 저장 직후 재읽기·동일 음 중복·지속음 포함 손당 5음/14반음·전체 10음 감사가 모두 통과했다. 하위 96개에서 이번 **새 R의 음높이·시작·끝 tick 이벤트는 전부 보존**됐다.

| 변형 | 이전 v2 24곡 음표 | 공통 경계 수정 후 | 증가 |
| --- | ---: | ---: | ---: |
| R | 30,638 | **30,671** | +33 |
| A: 모든 라벨 | 34,620 | **34,654** | +34 |
| B: MIDI 파트 | 34,220 | **34,253** | +33 |
| C: 음향 보조 | 34,278 | **34,306** | +28 |
| D: 파트 벌점 제거 | 34,434 | **34,464** | +30 |

청감 우열은 아직 판정하지 않았다. 원곡·악보를 보며 Europe 25–37, Antifreeze 88·90–94·100–103, Warriors 47–51 및 75–83, 신해철 68·111–116, Oasis 53·70, Die With A Smile 77–82마디를 이전 R/v2와 같은 음량으로 비교한다. 특히 메인 라벨 변화가 실제 리프·반주를 더 잘 살리는지와 두 손 난이도를 확인한다. 음표 수 증가는 음악적 정확성의 증거가 아니다.

## 롤백과 영향 범위

기존 `core_riff_continuity_20261126`의 R 및 `core_latent_parts_v2_20261127`의 하위 MIDI를 그대로 보존했다. 청감이 악화되면 곡별로 이전 버전을 선택한다. 운영 pipeline·기존 결과·DB·Pod는 변경하지 않았다. 새 PVC 경로나 Pod/ConfigMap을 정리할 때는 영향 범위를 별도로 확인한다.
