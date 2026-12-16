# 박자·마디 보정 (beat-fix)

`ml/beat_align/align.py` 위에 얹어서 MuScriptor 채보의 박·마디선·음 위치를 다듬는 코드입니다. 실험으로 시작해서 폴더 이름이 `experiments/`로 남아 있지만, 지금은 통합 파이프라인의 align 단계에서 씁니다 (PR #63). `unified.py --beat-fix auto`(기본값)는 이 모듈이 `beat_fix/`로 설치돼 있으면 쓰고, 없거나 `--beat-fix off`이면 `align.py`만 씁니다.

- `beat_fix.py`: 박·마디 보정과 건반 음 보정 (옵션으로 하나씩 켬)
- `run_song.py`: 곡 하나의 모든 악기를 최종 설정으로 처리 (건반은 `beat_fix.py` 전체, 기타·베이스 등은 같은 박·마디선에 정렬)
- 파이프라인(`ml/pipeline/unified.py`)은 `run_song.align_song()`을 align 단계에서 부릅니다. 서버에는 두 파일을 `/data/rocky-unified/ml/beat_fix/`에 둡니다 (`beat_align`과 같은 폴더 아래).

## 실행

```bash
# 악기가 한 파일에 다 들어 있을 때 (MuScriptor 출력, 정렬 전)
python experiments/beat-fix/run_song.py --midi muscriptor.mid --beats beats.json \
  --out-dir out --name "Song"

# 건반·드럼(·기타/베이스)이 따로 있을 때
python experiments/beat-fix/run_song.py --keys gated.mid --drums drums_gated.mid [--other guitar_bass.mid] \
  --beats beats.json --out-dir out --name "Song"
```

- `--beats`: Beat This! JSON (`{"beats": [...], "downbeats": [...]}`)
- `--tempo-map`: 구간별 템포를 넣은 파일도 함께 씀 (아래 "구간별 템포")
- `--compound-as-4`: 12/8·6/8로 판정된 곡을 4/4 + 셋잇단으로 씀 (Beautiful Things처럼 4/4인데 겹박자로 판정되는 곡에 직접 켬)
- 필요한 패키지: `pretty_midi`, `mido`, `numpy`

출력 (`--out-dir`):

| 파일 | 내용 |
|---|---|
| `<name> - final.mid` | 모든 악기, 같은 박·마디선 |
| `<name> - final+tempo.mid` | `--tempo-map`일 때, 재생 템포만 구간별로 바꾼 것 |
| `<name> - report.json` | `beat_fix.py` 보고서 + 어떤 악기로 박을 정했는지 |
| `_parts/` | 중간 파일 |

## 처리 순서 (`run_song.py`)

1. 악기 나누기: 건반 계열(피아노·오르간·신스·현악/금관 앙상블), 그 밖(기타·베이스 등), 드럼.
2. 박과 마디 위치 정하기
   - 건반 음이 100개 이상이면 건반으로 `beat_fix.py` 최종 설정을 돌림. 기타·베이스 음은 곡 시작 박 보정에만 씀 (`--other`).
   - 아니면 기타·베이스로 정함 (박·마디 보정만, 음 보정 없음). 건반이 신스·스트링 몇 음뿐인 곡(Heavy Is the Crown, Rain, Time-Bomb)이 여기에 해당.
3. 기타·베이스·드럼을 그 박과 마디 위치로 `align.py` 정렬. 음 단위 보정은 하지 않음.
4. 인트로 박자표(예: 3/4 인트로)를 합친 파일에 씀.

`beat_fix.py` 최종 설정: `--crash-phase --tempo-gaps --short-beats --check-beats --triplets --keep-runs --late-runs --bass-anchor`

## 박·마디 보정 (정렬 전)

**박 고치기** (`--tempo-gaps`, `--short-beats`)

| 규칙 | 하는 일 |
|---|---|
| 반 속도 구간 채우기 (`fill_half_tempo`, 항상) | 박 간격이 곡 중앙값의 약 2배인 구간이 4박 이상 이어지면 가운데에 박을 넣음 |
| 빠른 박 묶음 합치기 (`fix_fast_bursts`) | 느린 구간 안에서 2–4박만 두 배 속도로 찍힌 곳을 합침 |
| 빠진 박 채우기 (`fix_missed_beats`) | 일정한 구간에서 박이 빠진 자리를 채움 |
| 두 배 속도 구간 줄이기 (`fix_double_runs`) | 곡 중앙값의 약 절반 간격이 8박 이상 이어지면 하나 걸러 하나를 뺌. 남길 쪽은 구간 밖 Beat This! 다운비트와 더 맞는 쪽 |
| 마디 박 수 고치기 (`fix_bar_counts`) | 4박 마디 사이에서 3·5박이 된 마디를 고침 |
| 반 속도 인트로 채우기 (`fill_half_intro`) | 곡 첫 구간(곡의 1/4 이하)이 바로 뒤 32박 간격의 약 2배면 박을 넣음. 곡 중간과 끝부분은 이웃과 비교하지 않음 |
| 곡 시작 박 (`fix_intro_beats`) | 첫 안정 구간 앞을 다시 셈. 아래 세 경우 |
| 늘인음 구간 박 (`fix_sparse_bars`) | 템포가 느려지고 늘어져 Beat This! 박이 드문 구간(앞 박의 1.5배 넘는 간격이 3개 이상, 한 마디 넘는 간격 포함, 다운비트에서 다운비트까지): 다운비트와 "한 마디 이상 새 음이 없다가 나온 음"을 마디선으로 삼고, 마디마다 박을 고르게 넣음. 새 음 없이 늘어진 마디는 길이와 상관없이 한 마디 |
| 짧은 박·셋잇단 박·늘인 마디 (`fix_short_beats`, `fix_pulse_beats`, `fix_held_bars`) | 8가지 조합 중 다운비트 일치가 가장 높은 것을 씀 |

곡 시작 박 (`fix_intro_beats`):
- 인트로에 Beat This! 박이 다운비트뿐이면, 다운비트 사이를 마디 하나로 보고 박 수를 정함 (2–4박). 그 뒤 본곡 마디선과 만나는 곳에 길이가 다른 마디를 하나 둠 (`intro_downbeat_bars`, `link_intro_bars`).
- 인트로에 박이 거의 없고 화음이 일정한 간격으로 4개 이상 나오면, 화음마다 박 위에 놓음. 마지막 화음부터 본곡까지는 본곡 박 길이로 채움 (`intro_pulse_beats`).
- 그 밖에는 안정 구간의 박 길이로 거꾸로 셈. 박 길이는 중앙값 ±3% 안에서 인트로 음이 16분·셋잇단 자리에 가장 많이 맞는 값 (`intro_beat_length`).
- 첫 음은 모든 악기(건반·드럼·`--other`)에서 찾음.

**검사** (`--check-beats`): 박 고치기마다 "곡 전체에서 Beat This! 다운비트가 한 마디 위치에 모이는 비율"이 떨어지면 되돌림. 두 배 속도 구간 줄이기는 구간 밖 다운비트로만 검사함 (구간 안의 다운비트도 두 배 속도라서).

**마디 위치** (`--crash-phase`): 크래시 심벌이 1박에 오는 위치를 먼저 봄. 근거가 부족하면 `align.py`의 위치(첫 다운비트 + 드럼 백비트)를 쓰고, Beat This! 다운비트 다수결과 다를 때는 건반 화음 변화가 그 위치 1박에서 1.5배 이상일 때만 바꿈.

## 건반 음 보정

| 옵션 | 하는 일 |
|---|---|
| (항상) `fix_runs` | 간격이 일정한 화음 3개 이상을 묶어 한꺼번에 격자에 놓음 |
| (항상) `fix_ends`, `fix_chord_ends` | 음 끝을 다음 화음에 붙이고, 같이 시작한 음은 같이 끝나게 함 |
| `--triplets` | 건반 음이 박의 1/3·2/3 자리를 모두 채운 박만 셋잇단으로 씀 |
| `--keep-runs` | drum sync가 화음·연속 음을 서로 다르게 옮기지 않게, 화음·연속 음 단위로 같은 만큼 옮김 |
| `--late-runs` | 8분 연속 음의 화음 변화(C3 아래 베이스 음)가 계속 박보다 늦게 채보된 곳을 당김 |
| `--bass-anchor` | 마디 1박의 킥·스네어 근처(16분 0.9칸 안)에 있는 베이스 화음을 그 타격에 맞춤 |

## 구간별 템포 (`--tempo-map`)

음 위치는 그대로 두고 재생 템포만 바꿉니다.
1. 박이 직선에서 1/8박 넘게 벗어나지 않는 동안 한 구간으로 잡음 (`tempo_sections`).
2. 템포가 4% 안으로 비슷한 이웃 구간을 합치고, 4마디보다 짧은 구간은 템포가 가까운 이웃에 붙인 뒤, 정수로 반올림 (`group_tempo_sections`).

Welcome to the Black Parade: 151 → 194 → 175 → 190 (판매 드럼 악보 150 → 192 → 173 → 192). 끝부분(214마디부터)은 Beat This!가 반 속도로 세서 141로 나옴.

## 결과

데이터: 팀 개발용 24곡(건반·드럼 따로), 10곡(MuScriptor large, 모든 악기), 03_jae_woo.

**다운비트 일치율** (Beat This! 다운비트 중 마디 첫 박에 오는 비율): 24곡 평균 79% → 92%, 나머지 11곡 평균 85% → 96%, 나빠진 곡 없음.

| 곡 | 일치율 |
|---|---|
| Warriors | 23% → 100% |
| Welcome to the Black Parade | 22% → 92% |
| 그대에게 | 9% → 86% |
| Heroine | 3% → 67% |
| 흰수염고래 | 4% → 95% |
| L15 | 85% → 100% |

이 지표는 Beat This! 다운비트를 정답으로 삼기 때문에, 다운비트 자체가 틀린 곳에서는 맞지 않습니다 (SPYAIR 71–84마디처럼 두 배 속도로 찍힌 구간 등).

**듣고 확인한 것**
- 21 Guns: 박이 없던 인트로 화음 7개가 2분음표로, 인트로 5마디.
- 흰수염고래: 인트로 3/4 세 마디 후 4/4. 8마디 리타르단도·9마디 늘인음·10마디 보컬 시작(26.9초)이 판매 악보 마디선과 맞음. 기타·베이스까지 박 보정한 결과가 기존보다 나음.
- Welcome to the Black Parade: 반 속도로 적히던 인트로(1–10마디)가 ♩=150으로 1–20마디.
- SPYAIR 71–84마디, Let Her Go 66–73마디, 한 페이지가 될 수 있게 123마디: 두 배 속도 구간을 줄임. 재생 길이가 음원과 같아짐 (SPYAIR 211초 → 190초, 음원 187초; Let Her Go 249초 → 228초, 음원 229초).
- 03_jae_woo: 12/8. 판매 악보 1마디가 우리 악보 2마디 (1마디 4박은 판매 악보에 없는 음).

## 남은 문제

- Warriors 63–68마디, Circles 18–20마디, L15 24–26마디: 채보 자체의 리듬 오류라 박 보정으로 못 고침.
- Welcome to the Black Parade 끝부분: 반 속도로 센 구간이 곡의 마지막 구간이 아니라서 `fill_half_intro`에 걸리지 않음.
- 박자표는 곡 전체에 하나 (인트로 박자표만 예외). 곡 중간의 박자 변화는 다루지 않음.

## 시험했지만 넣지 않은 것

| 방법 | 넣지 않은 이유 |
|---|---|
| `--bass-late` (킥 뒤 늦게 온 건반 베이스 당기기) | Black Parade 153–156마디가 나빠짐 |
| `--bar-shifts` (크래시 근거로 곡 중간 마디 위치 바꾸기) | 그대에게는 처음부터 4/4가 맞음 |
| 끝부분 반 속도 채우기 | SPYAIR, 한 페이지가 될 수 있게의 끝부분은 원래 속도가 맞음 |
| 곡 중간 구간을 이웃 구간과 비교해 반 속도 채우기 | SPYAIR, Let Her Go 곡 대부분이 두 배가 됨 |
| 기타 스트럼 묶기 (0.09초 안의 기타 음을 한 화음으로) | Sweet Child O Mine의 빠른 리드 연주를 화음으로 합침 |
| 베이스 트랙 킥 맞추기, 베이스 트랙 `--late-runs`/`--bass-late` | 10곡에서는 효과 없음 / Yoru ni Kakeru에서 나빠짐 / 03_jae_woo는 판단 어려움 |
| 오디오 onset에 음 맞추기, 악기 라벨별 지연·격자 | 격자 오차가 오히려 커지거나 차이가 없음 |
| `--bass-warp` (박을 베이스 음에 맞춰 휨) | 음 1093개를 옮김 |
| Beat This! 없이 MIDI만으로 박 찾기 (librosa 박 추적) | 24곡 중 13곡만 Beat This!와 0.9 이상 일치. 템포가 바뀌는 곡·겹박자 곡에서 실패 |

Written with Claude (AI); reviewed by Soobin Jo.
