# 피아노·신스 채보와 연주 가능 MIDI 실험

GPU05에서 수행한 ROCKY 개발 실험의 알고리즘 코드와 방법 요약이다. 운영 파이프라인, 모델 가중치와 독립 시험 세트는 변경하거나 사용하지 않았다. 원곡, stem, 곡별 명단, 출력 MIDI, 상태 파일과 자격 증명은 포함하지 않는다. 이 브랜치의 실행 스크립트는 공개 가능한 형태로 입력 명단과 범위를 일반화했으므로, GPU05에서 사용한 스냅샷과 바이트 단위로 동일하지 않다.

## 공통 입력과 출력

BS-RoFormer의 `piano.wav`와 `other.wav`를 샘플별로 합친다. MuScriptor에는 `acoustic_piano`, `electric_piano`, `organ`, `synth_strings`, `synth_lead`, `synth_pad`, `brass_section`을 지정한다. Other 단독 채보에는 신스 후보 네 라벨만 지정한다. 원시 채보 → 약한 구간 음표 제거 → Beat This! 박 정렬 순서로 처리한다. 후속 드럼 보정 실험에서는 드럼 채보를 이용해 음 시각을 보정한 뒤 정렬한다.

라벨 유지 출력은 각 GM 프로그램을 보존한다. 연주 가능 축약 출력은 소스 라벨을 점수와 선택에 사용한 뒤 단일 GM program 0 트랙으로 저장한다. 손당 동시 최대 5음, 손당 14반음, 전체 동시 최대 10음을 검사한다. 이 검사는 실제 연주 품질의 보증이 아니다.

## 실험 단계

| 단계 | 코드 | 핵심 규칙 |
| --- | --- | --- |
| Stem 준비 | [01_separation](01_separation/) | 기존 BS-RoFormer를 독립 실행 |
| 채보 | [02_transcription](02_transcription/) | Other 단독 또는 Piano+Other 합성 stem을 MuScriptor로 채보 |
| 초기 축약 | [03_playable_baselines](03_playable_baselines/) | 전 악기 병합, 또는 마디별 피아노 계열 우선 |
| 연주 분량 우선 | [04_duration_repeat](04_duration_repeat/) | 곡 전체 발음 시간과 같은 음높이의 빠른 반복에 점수 부여 |
| 드럼 보정 | [05_drum_sync](05_drum_sync/) | 드럼 MIDI 기준 음 시각 보정과 Beat This! 정렬 |
| 마디별 악기 선택 | [06_bar_instrument](06_bar_instrument/) | 전체 또는 마디 분량으로 메인 악기 선택 |
| 공통음·음형 | [07_consensus_motif](07_consensus_motif/) | 라벨 간 공통음과 반복 음형 반영 |
| 국소 창 | [08_core_local_window](08_core_local_window/) | 현재 마디와 앞뒤 마디의 발음 시간 반영 |
| 피아노 묶음·리듬 병합 | [09_one_group_harmony](09_one_group_harmony/README_ko.md) | 피아노 라벨 묶음, 고립음 제거, 리듬·화음 조건부 추가 |
| 반복 선율 | [10_melody_motif](10_melody_motif/README_ko.md) | 절대 음높이 또는 조옮김을 허용한 선율 구절 비교 |
| 전환·리프 | [11_riff_continuity](11_riff_continuity/README_ko.md) | 악기 전환 벌점과 밀도·선율 움직임 기반 리프 선택 |
| 시작 박·화음 | [12_onset_harmony](12_onset_harmony/README_ko.md) | 시작 시각 또는 화음 적합성으로 추가 음 선택 |
| 마디별 라벨 복구 | [13_bar_label_repair](13_bar_label_repair/README_ko.md) | 라벨 오인식을 마디 단위로 판단 |
| 잠재 파트 복원 | [14_latent_parts](14_latent_parts/README_ko.md) | 라벨 무시, 구절 연결, 음향 보조, 파트 벌점 제거 비교 |
| 경계 보정 | [15_latent_parts_v2](15_latent_parts_v2/README_ko.md) | 부동소수점 마디 경계 오차 수정 |
| 공통 경계 수정 | [16_boundary_unified](16_boundary_unified/README_ko.md) | 마디·반복음 경계 규칙 통일 후 재생성 |
| 짧은 도입 리프 | [17_short_intro_riff_v1](17_short_intro_riff_v1/README_ko.md), [18_short_intro_riff_v2](18_short_intro_riff_v2/README_ko.md) | 짧은 리프 후보 확장과 회귀 방지 |
| 전 악기 병합 후 축약 | [19_all_merge_prune](19_all_merge_prune/README_ko.md) | 모든 라벨 음을 후보로 모은 뒤 분량·리프·화음·두 손 제약으로 제거 |

초기 실험의 빠른 반복음 규칙과 후속 실험의 **반복 멜로디** 규칙은 다르다. 후자는 노래 안에서 다시 등장하는 음높이·박자 간격의 구절을 뜻하며 악기 라벨이 달라도 찾는다.

## 재현과 검증

입력은 외부 `manifest.tsv`에서 읽는다. 개발 입력은 `folder`, 내부 song ID, 원곡 확장자를 사용하고, 핵심 입력은 `folder`, 내부 song ID, 표시 제목을 사용한다. 명단과 곡 수는 코드에 고정하지 않는다. 분리·채보·정렬 결과가 있으면 후속 MIDI 편집은 이를 재사용한다. GPU05의 기존 ROCKY Python 환경, MuScriptor 가중치, BS-RoFormer, Beat This! checkpoint, `rule_gates.py`, `align.py`, `piano_playable.py`가 필요하다. 코드·모델·입력 해시를 기록하고 새 출력 경로를 사용한다.

Pod YAML은 `<START_INDEX>`와 `<END_INDEX>`를 외부 manifest에 맞게 채워야 하는 템플릿이다. 로컬 복사 검증 스크립트의 비교 폴더는 `ROCKY_REVIEW_DIR`로 지정한다. 비교용 표시 제목이 필요한 경우 Git에 넣지 않은 `review_manifest.tsv`에 원본 제목과 표시 제목을 탭으로 구분해 둔다.

Alpha 검증에서는 결과 MIDI 재읽기, 해시 대조, 중복 음높이, 두 손 제한을 감사했다. Beta 청감·연주 UAT는 완료되지 않았다. 동일 음량으로 박, 리프, 화음, 악기 전환, 실제 손 배치를 비교해야 한다. 음표 수나 제약 통과만으로 청감 품질을 판정하지 않는다.

롤백은 새 MIDI 대신 직전 드럼 보정 결과 또는 운영 ROCKY 출력을 선택하는 것이다. 이 브랜치는 운영 배포와 기존 PVC 결과를 변경하지 않는다.
