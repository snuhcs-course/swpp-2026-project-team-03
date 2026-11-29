# 핵심 24곡: 7악기 전체 병합 후 음표 축약

## 가설과 입력·출력 계약

마디마다 메인 악기를 먼저 선택하면 다른 라벨에 채보된 중요한 선율이나 화음이 사라질 수 있다. 이번 실험은 **모든 7악기 음을 후보로 병합한 뒤** 중복·고립음·화음 근거·두 손 제약에 따라 음표를 줄인다. 핵심 24곡 `core_manifest.tsv`만 사용한다. 기타 개수 독립 테스트 데이터는 읽지 않는다.

입력은 GPU05의 기존 `/work/drum_sync_priority_20261125/transcription/<folder>/<song>/{raw.mid,aligned.mid,status.json}`이다. 이미 드럼 기준 보정과 Beat This! 박 정렬을 마친 결과이므로 stem 분리·MuScriptor·박 정렬을 다시 실행하지 않는다. 출력은 새 `/work/core_all_merge_prune_20261129/<folder>/<song>/{soft_chord.mid,weak_off_chord.mid,status.json}`이다. 각 MIDI는 피아노 GM program 0 한 트랙으로 쓰고 입력·출력 SHA-256을 기록한다. 기존 결과나 운영 pipeline은 변경하지 않는다.

## 공통 처리

1. `acoustic_piano`와 `electric_piano`를 `piano_merged`로 묶고, 기존 ±2마디 창의 고립 단발음 필터를 적용한다.
2. 악기별 50ms 중복음 병합과 `merge_reattacks_tagged`를 수행한다. 반복 선율이나 높은 타건 밀도로 확인된 리프 마디는 재타건 병합 전 음표를 대신 사용해 빠른 리프를 보존한다.
3. 7개 원본 라벨을 전부 후보로 넣는다. 곡 전체 발음 분량, 현재 마디 발음 비율, ±2마디 발음 비율, 곡 안에서 되풀이되는 5타건 선율, 리프 밀도, 여러 라벨의 같은 음·시각 지지, 마디 화음 적합성을 음표 점수에 반영한다. **메인 악기 선택이나 특정 라벨의 음표 강제 보존은 없다.**
4. 같은 음높이의 중복과 충돌을 정리하고, 동시에 손당 최대 5음·14반음, 두 손 총 10음을 만족하도록 낮은 점수의 음부터 제거한다. 지속음도 포함한다.

`soft_chord`는 화음 밖 음에 낮은 점수만 부여한다. `weak_off_chord`는 여기에 더해 **1박 이하·반복 구절 아님·주변 5마디 발음 비율 25% 미만·다른 라벨의 동일 음 지지 없음**인 화음 밖 음을 제거한다. 선율의 경과음이 무조건 삭제되지 않도록 두 결과를 비교한다. 화음은 7악기 후보의 중복 음을 접은 뒤 마디별로 추정하며, 선택한 메인 악기 한 개에서 추정하지 않는다.

## 재현·검증·롤백

`pods.yaml`의 GPU05(`ferrari`) CPU Pod 3개가 1–8·9–16·17–24번을 나눠 `/data/rocky-unified/.venv/bin/python /experiment/run.py`를 실행한다. 각 Pod 제한은 CPU 2·메모리 8Gi다. 사용한 코드와 명단은 새 ConfigMap에만 마운트한다. 결과 파일과 상태를 로컬로 읽기 복사해 SHA-256, 곡별 음표 수, 기존 전체 병합 결과 및 R과의 차이를 검증한다. 핵심 네 곡 비교 폴더에는 이번 두 변형을 추가하고 ZIP은 만들지 않는다.

Alpha 기준은 24곡×2종 모두 `complete`, MIDI 재읽기와 두 손 감사 통과, 입력·출력 해시 일치, 각 악기 출처별 보존량과 제거 이유 기록이다. Beta UAT는 핵심 네 곡과 Europe·Antifreeze에서 원곡/기존 전체 병합/새 두 결과를 같은 음량으로 청취해 리프·화음·연주 난도를 확인한다. **청감 UAT는 자동 음표 수 통계만으로 판정하지 않는다.** 악화되면 기존 `rocky-drum-sync-priority-20261125/곡명별 MIDI` 또는 `rocky-core-boundary-unified-20261127/` R MIDI를 선택한다. 기존 PVC 경로와 DB·운영 Pod는 그대로 둔다.

## 실행 결과 (2026-11-29)

사용자가 승인한 GPU05 ConfigMap `rocky-all-merge-prune-scripts-20261129`와 CPU Pod 3개가 모두 exit 0이었다. 24곡×2종의 `status.json`이 `complete`이고, GPU 저장 직후 MIDI 재읽기·동일 음높이 중복·손당 5음/14반음·총 10음 감사가 통과했다. 로컬 `package_results.py`는 48개 MIDI 헤더·SHA-256을 검증해 곡명별 폴더에 복사했고, 핵심 네 곡 비교 폴더에 번호 51·52를 추가했다. ZIP은 만들지 않았다.

| 처리 | 24곡 최종 음표 | 비고 |
| --- | ---: | --- |
| 기존 전체 병합 기준선 | 33,835 | 기존 곡명별 MIDI |
| 새 `soft_chord` | **37,442** | 49,961개 후보 음표 조각 중 두 손 검증에서 12,409개 새 음표 제외 |
| 새 `weak_off_chord` | **37,406** | 화음 밖 짧은 약한 후보 38개 선제 제외; 최종 MIDI는 7곡에서 변화 |

새 결과는 기준선보다 음이 많다. 중요한 파트 보존을 우선해 전 악기를 후보로 넣은 결과이며, 음표 수 증가만으로 청감 품질 향상을 주장하지 않는다. `weak_off_chord`의 최종 변화는 7곡·36음이고 핵심 네 곡의 두 변형 MIDI는 동일하다. 원본 악기별 후보 49,961개 중 `soft_chord`의 채택 출처는 `piano_merged` 23,466, `organ` 3,587, `synth_strings` 1,989, `synth_lead` 4,258, `synth_pad` 692, `brass_section` 3,450개다. 동일 음이 여러 라벨에 있으면 출처 하나만 남으므로 이 수치는 원곡의 실제 악기 수나 악기별 정확도를 뜻하지 않는다.

원본 `synth_lead`와 결과 MIDI의 음높이·시작 tick을 대조한 Alpha 표본에서, Big Void 54–72마디의 일치 타건은 기존 전체 병합 **680/770**에서 새 `soft_chord` **747/770**으로 늘었다. Europe 6–10마디는 기존·새 결과 모두 **27/27**, Antifreeze 2–9마디의 원본 organ/synth lead 타건은 **34/39 → 35/39**였다. 이는 리프 보존에 대한 정량 근거이며, 최종 화음의 청감 품질이나 실제 악기 판정 근거는 아니다.

| 재현 파일 | SHA-256 |
| --- | --- |
| `run.py` | `d9d3b13c461c506aafebba3aec573291e9ff33b826e7b834433f4590bdcc7348` |
| `core_base.py` | `2f3df6e3896c9ba8ecf70b8ea1d6665689d38ed2835dca49308650806d1d2d52` |
| `bar_base.py` | `2f96af10aefb23c0f0f3e9b4c9c6f8251e4b341364fe4bc1484b39a21c337d82` |
| `melody_motifs.py` | `e9aff8ceaf3f01b0b2b05186e07804704d2c14cbebee2bb97b6ed21d85e5b5b4` |
| `riff_base.py` | `93b2d24d9be47405e9cf4391599c66861b733f712cf448530cd78ae520f6dc1d` |
| `onset_base.py` | `b79105c0c00542a9d9a85bf6b55f3e6676a01589717b4274b502b6aaa4284f35` |
| `piano_other_duration_priority_20261125.py` | `6e0bf1f74b6960eee86452f299105c8e184971015617bde11548eccde62fd3c5` |
| `core_manifest.tsv` | `1f2dc9e5fc5c77fd5920cca983ac1131fad8b7dd9b2e020039bbb5fcaadc0536` |

곡별 기존/새 음표 수와 출력 SHA-256은 `comparison.csv`, 악기별 출처·화음 추정·제거 건수·입력 해시는 각 곡 `remote/<folder>/<song>/status.json`에 있다. Beta 청감 UAT는 아직 수행하지 않았다. 특히 Big Void 리프, DAY6 화음, Benson Boone의 짧은 오채보, Antifreeze 도입부를 비교해야 한다. 운영 배포나 기존 MIDI 교체는 하지 않았으므로 롤백은 이전 파일을 선택하는 것으로 끝난다.
