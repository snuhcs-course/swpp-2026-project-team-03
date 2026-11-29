# 짧은 도입 리프 복원 실험 (핵심 24곡)

## 목적과 입력

기존 R은 4마디 미만의 도입 리프를 후보에서 제외한다. Europe 6–8마디의 반복 신스 선율과 Antifreeze 초반의 오르간·신스 리드 분할 채보를 대상으로, 기존 R의 다른 구간을 최대한 유지하면서 후보 허용 범위만 확장한다. 마디 번호는 MIDI 처리 상태의 1 기반 번호다.

입력은 GPU05 `/work/drum_sync_priority_20261125/transcription/<folder>/<song>/{raw.mid,aligned.mid,status.json}`의 기존 드럼 기준 보정·Beat This! 정렬 결과와 `/work/core_one_group_harmony_20261126/<folder>/<song>/`의 비교 기준이다. MuScriptor, stem 분리, 드럼 보정 및 박 정렬은 재실행하지 않는다. 핵심 24곡 명단은 `core_manifest.tsv`에 고정한다.

## 변경 규칙

기존 R의 4마디 이상 리프 후보 규칙은 그대로 둔다. 초반의 비피아노 악기 라벨에만 아래 예외를 적용한다. 첫 입력 마디부터 8마디 동안만 같은 악기 라벨의 강한 후보가 2마디 이상, 총 8타건 이상 나타나면 짧은 도입 후보로 본다. 강한 후보는 기존과 같이 메인보다 타건 밀도 1.5배 이상, 선율 이동 2회 이상, 마디 내 타건 4회 이상이어야 한다. 후보 사이의 최대 2마디 공백을 허용한다.

짧은 후보는 **곡의 다른 곳에서 반복되는 5타건 선율**이 있거나, **다른 비메인 라벨과 같은 음높이·시작 tick의 음이 한 마디에 3개 이상 겹칠 때**만 승인한다. 승인된 후보의 앞뒤 최대 2마디에서는 해당 라벨이 실제로 타건한 마디만 메인 선택에 추가한다. 최종 메인은 기존 R의 국소 점수와 악기 전환 벌점으로 결정한다. 두 손 5음·손당 14반음·총 10음 제한과 기존 R의 정확한 리듬 추가 규칙은 유지한다. 짧은 고립 단발음 필터도 유지한다.

## 출력·검증·롤백

`run_r.py --start 1 --end 24`는 GPU05의 새 `/work/core_short_intro_riff_v2_20261129/<folder>/<song>/R.mid`와 `status.json`만 쓴다. 상태에는 기존/새 리프 후보, 도입 후보 근거, 마디별 메인, 입력·출력 SHA-256과 두 손 검증 결과를 남긴다. 출력은 GM program 0 한 트랙이다. 기존 결과·운영 코드·DB를 변경하지 않는다.

Alpha 검증은 24곡 완료 여부, Europe·Antifreeze 도입 후보와 메인 변화, 기존 R 대비 전곡 변경 마디, MIDI 해시와 두 손 감사로 한다. Beta UAT는 두 곡 도입부의 원곡·이전 R·새 R 청감 비교와 다른 22곡의 불필요한 전환 여부를 확인한다. 청감이 악화되면 새 출력 대신 기존 `core_riff_boundary_unified_20261127`의 R MIDI를 사용한다. ZIP은 만들지 않는다.

## 실행 및 Alpha 결과

사용자가 승인한 범위에서 GPU05 `ferrari`의 ConfigMap `rocky-short-intro-riff-v2-scripts-20261129`와 CPU Pod `rocky-short-intro-riff-v2-20261129`를 실행했다. Pod는 exit 0이고 24곡 상태가 모두 `complete`다. GPU에서 MIDI를 저장 후 재읽기하며 두 손 5음·손당 14반음·총 10음·중복 음높이를 감사했다. 로컬 복사 후 `verify_r.py`로 24개 SHA-256과 MIDI 헤더를 검증했다. 새 24곡 총 음표는 30,644개이며, 이전 R은 30,671개다.

| 곡 | 기존 R 대비 메인 변화 | 기존 → 새 음표 |
| --- | --- | ---: |
| Europe — The Final Countdown | 6–10마디 `piano_merged → synth_lead` | 1,018 → 992 |
| 검정치마 — Antifreeze | 2–3마디 `piano_merged → synth_strings`, 4–6마디 `→ organ`, 7–8마디 `→ synth_lead` | 1,091 → 1,090 |

Antifreeze 1마디는 입력에 음표가 없고, 9마디는 synth lead가 1번만 타건되어 피아노 화음을 메인으로 유지했다. 2마디의 `synth_strings` 5음 음형은 6마디에서 `organ`으로 채보된 5음 음형과 음높이·박자 구조가 같아, 라벨이 달라도 도입 선율이 보존된다. 새 후보를 허용한 9마디에서도 최종 메인 선택은 기존 R과 같다.

나머지 **22곡은 MIDI SHA-256까지 이전 R과 동일**하다. Europe의 실제 MIDI 이벤트 변화는 6–10마디, Antifreeze는 2–4·6–8마디에서만 시작한다. 두 곡 모두 한 마디만 다른 악기로 튀는 구간은 0개다. 첫 실행(v1)에서는 SPYAIR 1–2마디 `synth_lead → piano_merged` 회귀가 있었으나, v2에서 비피아노 도입 후보로 한정해 SPYAIR 결과가 이전 R과 바이트 단위로 동일해졌다. 전체 비교는 `comparison.csv`에 있다.

| 재현 파일 | SHA-256 |
| --- | --- |
| `riff_base.py` | `18a9a2f2ec7777aa921f87fd32ff41f10363b393780df5dd12df7149d0c51d31` |
| `core_base.py` | `4cf93daf1cde9ff68b6653f39d98a0d8ecc6a7505b93a873b7ca1bc0cf1cd126` |
| `bar_base.py` | `2f96af10aefb23c0f0f3e9b4c9c6f8251e4b341364fe4bc1484b39a21c337d82` |
| `melody_motifs.py` | `e9aff8ceaf3f01b0b2b05186e07804704d2c14cbebee2bb97b6ed21d85e5b5b4` |
| `piano_other_duration_priority_20261125.py` | `6e0bf1f74b6960eee86452f299105c8e184971015617bde11548eccde62fd3c5` |
| `core_manifest.tsv` | `1f2dc9e5fc5c77fd5920cca983ac1131fad8b7dd9b2e020039bbb5fcaadc0536` |

재현 시 위 파일을 `/experiment` ConfigMap으로 마운트하고 `pod-r.yaml`처럼 `/data/rocky-unified/.venv/bin/python /experiment/run_r.py --start 1 --end 24`를 GPU05에서 실행한다. 동일한 출력 경로에 덮어쓰지 않고 새 결과 경로를 지정한다. 로컬 `곡명별 MIDI/R_짧은 도입 리프/`에 24곡을 복사했고, 핵심 네 곡 비교 폴더에 `50_R_Short_intro_riff.mid`를 추가했다.

## Beta UAT와 롤백

청감 평가는 아직 수행하지 않았다. Europe 6–10마디는 신스 도입 선율을 더 잘 살리는지, Antifreeze 2–9마디는 오르간·신스 리드 전환과 9마디 피아노 복귀가 자연스러운지 원곡 및 이전 R과 동일 음량으로 비교한다. 특히 Antifreeze 2–3마디가 `synth_strings` 라벨에서 선택된 것이 바람직한지 확인이 필요하다. 평가는 라벨의 진위가 아니라 들리는 선율·반주와 연주 가능성으로 한다.

기존 `/work/core_riff_boundary_unified_20261127/`와 로컬 `rocky-core-boundary-unified-20261127/`의 R 결과를 보존했다. 악화된 곡은 기존 R MIDI를 다시 선택하면 된다. 운영 pipeline·DB·기존 PVC 결과는 변경하지 않았다. PVC의 새 실험 경로나 Pod/ConfigMap을 정리할 때는 영향 범위를 별도로 확인한다.
