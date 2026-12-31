<div align="center">
<img src="docs/zeval-logo.svg" alt="Zeval logo" width="150" height="150">

# Zeval

<a href="https://lichess.org/@/Zeval_Bot"><img src="https://img.shields.io/badge/Lichess-@Zeval__Bot-black?style=for-the-badge&logo=lichess&logoColor=white" alt="Lichess Bot"></a>

<a href="https://lichess.org/@/Zeval_Bot/perf/bullet"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Flichess.org%2Fapi%2Fuser%2FZeval_Bot&query=%24.perfs.bullet.rating&label=Bullet&color=D55E00&style=for-the-badge&logo=lichess&logoColor=white" alt="Bullet Rating"></a>
<a href="https://lichess.org/@/Zeval_Bot/perf/blitz"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Flichess.org%2Fapi%2Fuser%2FZeval_Bot&query=%24.perfs.blitz.rating&label=Blitz&color=E69F00&style=for-the-badge&logo=lichess&logoColor=white" alt="Blitz Rating"></a>
<a href="https://lichess.org/@/Zeval_Bot/perf/rapid"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Flichess.org%2Fapi%2Fuser%2FZeval_Bot&query=%24.perfs.rapid.rating&label=Rapid&color=009E73&style=for-the-badge&logo=lichess&logoColor=white" alt="Rapid Rating"></a>
<br>
<a href="https://lichess.org/@/Zeval_Bot/all"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Flichess.org%2Fapi%2Fuser%2FZeval_Bot&query=%24.count.all&label=Total%20Games&color=0072B2&style=for-the-badge" alt="Total Games"></a>
<a href="https://lichess.org/@/Zeval_Bot/all"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Flichess.org%2Fapi%2Fuser%2FZeval_Bot&query=%24.count.win&label=Wins&color=009E73&style=for-the-badge" alt="Wins"></a>
<a href="https://lichess.org/@/Zeval_Bot/all"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Flichess.org%2Fapi%2Fuser%2FZeval_Bot&query=%24.count.draw&label=Draws&color=999999&style=for-the-badge" alt="Draws"></a>
<a href="https://lichess.org/@/Zeval_Bot/all"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Flichess.org%2Fapi%2Fuser%2FZeval_Bot&query=%24.count.loss&label=Losses&color=D55E00&style=for-the-badge" alt="Losses"></a>

<img src="docs/zeval-rating-badge.svg" height="30"> <img src="docs/status.svg" height="22">

[English](#english) · [Türkçe](#türkçe)

<img src="docs/milstone_position.png">
</div>

---

## English

A UCI chess engine written entirely in x86-64 assembly (NASM), with a classical tapered evaluation. **In loving memory of my father.**

Zeval is a self-contained engine: no C library, no C runtime, no external dependencies. The Linux build is a static ELF that talks to the kernel through raw system calls; the Windows build is a single `zeval.exe` that imports nothing but `KERNEL32.dll`. Both are built from the same source. At a fixed depth they search the same tree and report identical node counts on Linux and Windows.

### Project Structure

The repository holds the engine and everything used to build, test and tune it:

- **Engine** (`src/`): the assembly source. Move generation, search, evaluation, UCI, the Windows platform layer, the thread code and the Syzygy tablebase decoder.
- **Build** (`build/`): `build.sh` (Linux, also cross-builds the Windows executable) and `build.bat` (Windows).
- **Tests** (`tests/`): Python test scripts. Fixed-depth regression, perft, UCI conformance, time management, Lazy SMP audits, a self-play match runner with SPRT.
- **Tactics** (`tactics/`): a tactical test suite of 1,146 positions with a runner, an A/B analysis and recorded reference results.
- **Tuner** (`tuner/`): Texel-style tuning of the evaluation in Python, with a bit-exact Python model of the engine's evaluation.
- **Tools** (`tools/`): magic bitboard and KPK bitbase generators, SPSA tuning of search parameters, candidate builds, script lint.

### Architecture Highlights

#### Search

Principal Variation Search with iterative deepening and aspiration windows; after a fail high the root search is one ply shallower.

- **Transposition table:** lock-free (key XOR data), two-entry buckets, aging (a deeper entry of the same position survives older searches), mate-score aware (a mate or tablebase score counts only when the fifty-move counter leaves room for it), also used in quiescence. The static evaluation is cached in the table entry. On Linux the table is backed by transparent huge pages.
- **Pruning and reductions:** null-move pruning, razoring, reverse futility pruning, futility pruning (on the LMR depth), late-move pruning, SEE pruning of captures and quiet moves, internal iterative reduction, late move reductions with history, cut-node and improving adjustments.
- **Extensions:** check extension away from the leaves and singular extension of the TT move (with multi-cut; two plies for a clearly singular move).
- **Repetitions:** a position that can repeat an earlier one with a single move is worth at least a draw.
- **Move ordering:** TT move, captures by MVV-LVA plus capture history, split into good and bad by static exchange evaluation with a threshold that follows the capture history (bad captures after the quiet moves), killer moves, history with malus (split by whether the from and the to square are attacked), continuation history (one and two plies back).
- **Quiescence:** captures and promotions (a capture that loses at most about a third of a pawn by SEE is still searched), check evasions (the quiet ones only until one evasion avoids a decided loss), SEE, delta and move-count pruning (after the first two moves only promotions, recaptures and checks); the stand-pat value is the transposition-table score when its bound allows it.
- **Pre-make pruning:** legality and "gives check" of a quiet move are decided from the bitboards before making it, and so is the legality of every move at a node in check, so pruned and illegal moves are never made and unmade.
- **Correction history:** the static evaluation is corrected per pawn structure, per placement of the pieces and per pair of moves (the last move with the move two and four plies before it) by what the search has found for them in the current game.
- **Endgame tablebases:** Syzygy WDL and DTZ tables of 3 to 5 men. The search probes positions right after a capture or a pawn move; in a root position of the tables the moves are ranked by DTZ, so won endings are converted under the fifty-move rule. The files are memory-mapped when `SyzygyPath` is set.

#### Parallelism

Lazy SMP with up to 32 threads.

- **Thread units:** the search code is assembled once per thread, and each copy has its own state block. No thread-local storage or OS thread API is involved in reaching per-thread state.
- **Thread pool:** helper threads are created once and wait between searches without using CPU time.
- **Shared state:** the threads share only the transposition table. Helpers use staggered aspiration windows.
- **Best move:** chosen by a vote over the root results of all threads.

#### Time Management

- **Allocation:** the time per move follows the game: a share of the remaining clock plus the expected increments, rising over the first moves of the game.
- **Adjustment per move:** the stop time is shortened when the best move is stable or one root move takes most of the nodes. It is lengthened when the best move changes or the score falls.
- **Safety:** a hard limit per move and a configurable Move Overhead.

#### Evaluation

A classical evaluation, tapered between middlegame and endgame:

- **Base:** material and piece-square tables (incremental), mobility over a pin-aware mobility area, bishop pair, tempo.
- **Piece pairs:** every pair of pieces (pawn-pawn excluded) is worth a value that depends on the two types, their colours and their relative position, kept incrementally.
- **King zones:** every piece is also worth a value by its square and by the zone each of the two kings stands in, kept incrementally.
- **Pawn structure:** doubled, isolated, supported and phalanx pawns, and a value for every pair of pawns (own and enemy) by their files and ranks, kept in a pawn cache.
- **Passed pawns:** rank, king distances, file, free and defended path.
- **Pieces:** rooks on open and semi-open files, knight outposts.
- **King safety:** one king-safety term (attackers of the king ring and their weights, weak ring squares, safe and unsafe checks, flank attack and defence, pawn shelter and storm by castling side) with a quadratic danger, and open lines against the king (open files, storming pawns, rooks and queens on the files without a shelter pawn).
- **Threats:** pawn threats, hanging pieces, restricted squares, threats against the queen.
- **Endgame scale factor:** drawish material, opposite-coloured bishops, wrong bishop, typical drawn single-pawn endings, rook endings, few pawns.
- **Special endgame knowledge:** mating patterns against a bare king (including KBNK), a KPK bitbase built into the binary, KQ-KR, KR-KB and KR-KN.

Every term but the king-safety term is linear in its parameters, and those values were tuned on about 5.9 million quiet positions (the piece-pair and king-zone values are fitted apart and held fixed in the tune); the king-safety constants were fitted to game results. `tuner/check_eval.py` proves that the Python model reproduces the engine's evaluation exactly. The evaluation picks a POPCNT or a plain x86-64 code path at start-up.

### Building the Engine

#### Prerequisites

- **Linux, release build:** NASM 2.16 or newer, GNU `ld`, and LLVM (`lld-link`, `llvm-dlltool`, `llvm-rc`) for the Windows executable.
- **Windows:** NASM and the Visual Studio Build Tools (an "x64 Native Tools Command Prompt").
- **Optional, for tests, tactics and tuning:** Python 3.8 or newer with `python-chess`, plus `numpy` and `scipy` for the tuner.

#### Linux

```sh
sudo apt install nasm lld llvm
sh build/build.sh
```

This produces `dist/zeval` (Linux) and `dist/zeval.exe` (Windows, cross-built), each with 32 thread units.

A quick single-threaded build for experiments:

```sh
sh tests/build1.sh ./zeval
```

#### Windows

Open an "x64 Native Tools Command Prompt" with `nasm.exe` on the `PATH`:

```bat
build\build.bat
```

The executable is `dist\zeval.exe`.

#### Build Switches

Search and evaluation features are build-time switches, documented in the headers of `src/p1_data.asm` and `src/eval.asm`:

```sh
NASMFLAGS="-DSING=0" sh build/build.sh          # for example: without the singular extension
```

[docs/README.md](docs/README.md) maps every switch and tunable constant with its default value and its test status.

### Usage

Zeval speaks the Universal Chess Interface and runs in any UCI GUI or tournament manager (Arena, Cute Chess, fastchess, cutechess-cli, Lucas Chess, python-chess and others).

#### UCI Options

| Option | Default | Range | Description |
|---|---|---|---|
| `Hash` | 32 | 1 to 32768 | transposition table size in MB |
| `Clear Hash` | | button | empties the transposition table and the history tables |
| `Threads` | 1 | 1 to 32 | search threads (Lazy SMP) |
| `NumaPolicy` | auto | auto, system, none | placement of the threads and their memory on a machine with several NUMA nodes (see below) |
| `Move Overhead` | 12 | 0 to 5000 | time in ms reserved for GUI and network latency |
| `Ponder` | false | check | announced for GUIs that ponder only when the engine offers it; the engine needs no setting for `go ponder` |
| `SyzygyPath` | `<empty>` | directories | Syzygy tablebase folders, separated by `;` on Windows and `:` on Linux; empty = no tablebases |
| `SyzygyProbeDepth` | 1 | 1 to 100 | least depth at which positions with as many men as `SyzygyProbeLimit` are probed |
| `Syzygy50MoveRule` | true | check | a win or loss that the fifty-move rule turns into a draw counts as a draw |
| `SyzygyProbeLimit` | 5 | 0 to 5 | most men of a probed position (0 = no probing) |

#### Large Pages (Windows)

Zeval puts its transposition table (`Hash` 2 MB or more) and its other tables on 2 MB pages when its process holds the right "Lock pages in memory" (`SeLockMemoryPrivilege`). No account has it by default:

1. Run `secpol.msc` (not part of Windows Home), open Local Policies > User Rights Assignment > "Lock pages in memory" and add your account.
2. Sign out and sign in again.
3. With an administrator account, also start the GUI or the terminal with "Run as administrator".

An info line after `uci`, `Hash` and `Threads` then says what is on large pages. Without the right nothing changes and nothing is printed; the command `lpinfo` answers in both cases.

Large pages need contiguous free memory and are never paged out: after a long uptime Windows may refuse them until a restart (error 1450), and `Hash` must leave enough memory for the system. On Linux nothing has to be set.

#### NUMA

On a machine with several NUMA nodes (two or more sockets, some workstation and server processors) Zeval can bind each search thread to a node and spread the hash table over the nodes in use. The search itself does not change. `NumaPolicy`:

- `auto` (default): when `Threads` is more than half of the processors of the largest node, or at least 4 per node (nodes smaller than 60 % of the largest one not counted).
- `system`: whenever `Threads` is 2 or more.
- `none`: never; the operating system places everything.

With one thread or one node nothing is done. An info line after `setoption` on such a machine says what was done; the console command `numainfo` says it on any machine. A change of the nodes in use empties the hash table, so set `Threads` and `NumaPolicy` before a game. On Windows the tables of each helper thread are also moved to memory of its node; a helper that has already searched starts with empty history there.

The affinity the process was given is respected (`taskset`, `numactl --cpunodebind`, `start /affinity`); on Linux the hash table is left to the memory policy of the process when it has one (`numactl --interleave` / `--membind`). Windows with more than 64 logical processors (several processor groups): before Windows 11 / Server 2022 a process runs in one group, and NUMA placement stays inside it (nothing is done when that group is a single node); from Windows 11 / Server 2022 on, an affinity that covers a whole group may not be detected. Where several engines share a machine (tournament matches), give each its own affinity or set `none`: otherwise they bind to the same nodes.

#### Supported UCI Commands

- `uci`, `isready`, `ucinewgame`, `setoption name <name> value <value>`
- `position [startpos | fen <fen>] moves <moves>`
- `go` with `depth`, `nodes`, `movetime`, `wtime` / `btime` / `winc` / `binc` / `movestogo`, `infinite`, `searchmoves`, `ponder`
- `ponderhit`, `stop`, `quit`

`go ponder` searches without a limit and prints no `bestmove` until `ponderhit` or `stop`. The clock counts from the `go`: after `ponderhit`
the limits of the `go` act. The answer comes at once past the hard limit, or when an iteration already ended with the time up; otherwise
at the end of the current iteration.

The output has the full principal variation, `seldepth`, `hashfull`, `currmove` lines during long searches, and `bestmove ... ponder ...`.

#### Console Mode

Started without a GUI, Zeval plays in the terminal:

```sh
./zeval
```

Type moves like `e2e4` (promotion: `e7e8q`). Other commands:

- `go`: the engine moves.
- `new`: a new game.
- `time <ms>`: the time per move.
- `d`: shows the board.
- `perft <n>`: move-generation count.
- `eval`: the static evaluation; `evalcfg`: the evaluation switches of the build (a bit mask).
- `verify`: turns on or off a check of the incremental state after every move (exit code 2 on a mismatch).
- `tbinfo`: the tablebase files found; `tbprobe` / `tbdtz`: the WDL value / the distance to zeroing of the current position; `tbraw`, `tbrawz <wdl>`: the raw table values.
- `numainfo`: NUMA policy, nodes, threads per node, whether the hash table is spread over them and (Windows) how many helper threads have their tables on their node.
- `lpinfo` (Windows): whether the right is there, whether the hash table and the tables of how many thread units are on large pages, each with the Windows error code if not (1300: no right; 1450: no contiguous memory; 50: not supported).
- `quit`: exits.

Typing `uci` switches to UCI mode.

#### Requirements

An x86-64 CPU (SSE2 and SSE3; POPCNT and SSE4.1 are used when present) running Linux or 64-bit Windows 10 / 11.

### Testing

```sh
python3 tests/t_golden.py ./dist/zeval     # fixed-depth search == the recorded reference
python3 tests/t_perft.py                   # move generation against python-chess
python3 tests/t_uci.py                     # UCI conformance
python3 tests/t_cpu.py                     # the build on older CPUs (Linux, qemu-user)
./tactics.sh smoke                         # tactical smoke test (Windows: tactics.bat)
```

The test scripts use `zeval` (`zeval.exe` on Windows) in the root of the checkout, else the one in `dist/`; `ENGINE=path` selects another build.

On Windows, `verify.bat` checks a build against the recorded reference. `verify_smp.bat` and `verify_units.bat` also need test builds, made with `tools\build_testbuilds.bat` (Linux: `sh tools/build_testbuilds.sh`).

`tests/match.py` plays self-play matches with paired openings and a pentanomial SPRT; changes to the search and the evaluation are decided by such matches.

### Limitations

- **Not supported:** MultiPV, opening books and tablebases of more than 5 men.
- **Determinism:** a search with `Threads` above 1 is not deterministic; with one thread a fixed-depth search is.

### License

This project is licensed under the GNU General Public License v3.0. See the [LICENSE](LICENSE) file for details.

### Credits

See [CREDITS.md](CREDITS.md).

---

## Türkçe

Tamamı x86-64 assembly (NASM) ile yazılmış, klasik ve kademeli (tapered) bir değerlendirmeye sahip UCI satranç motoru. **Babamın aziz hatırasına.**

Zeval kendi kendine yeten bir motordur: C kütüphanesi, C runtime ya da harici bir bağımlılık yoktur. Linux sürümü, çekirdekle doğrudan sistem çağrılarıyla konuşan statik bir ELF'tir; Windows sürümü ise `KERNEL32.dll` dışında hiçbir şey içe aktarmayan tek bir `zeval.exe` dosyasıdır. İkisi de aynı kaynaktan derlenir. Sabit derinlikte aynı ağacı ararlar ve Linux ile Windows'ta birebir aynı node sayılarını verirler.

### Proje Yapısı

Depo, motoru ve onu derlemek, test etmek ve ayarlamak için kullanılan her şeyi içerir:

- **Motor** (`src/`): assembly kaynak kodu. Hamle üretimi, arama, değerlendirme, UCI, Windows platform katmanı, thread kodu ve Syzygy tablebase çözücüsü.
- **Derleme** (`build/`): `build.sh` (Linux; Windows çalıştırılabilir dosyasını da çapraz derler) ve `build.bat` (Windows).
- **Testler** (`tests/`): Python test betikleri. Sabit derinlik regresyonu, perft, UCI uyumluluğu, zaman yönetimi, Lazy SMP denetimleri, SPRT'li bir self-play maç yürütücüsü.
- **Taktikler** (`tactics/`): 1.146 pozisyonluk bir taktik test seti; çalıştırıcı, A/B analizi ve kayıtlı referans sonuçlarla birlikte.
- **Tuner** (`tuner/`): değerlendirmenin Python ile Texel tarzı ayarı; motorun değerlendirmesini bit düzeyinde birebir üreten bir Python modeliyle birlikte.
- **Araçlar** (`tools/`): magic bitboard ve KPK bitbase üreteçleri, arama parametrelerinin SPSA ile ayarı, aday derlemeler, betik denetimi (lint).

### Mimari

#### Arama

Iterative deepening ve aspiration window'larla Principal Variation Search; kökte fail high'tan sonra arama bir ply sığ yapılır.

- **Transposition table:** kilitsiz (anahtar XOR veri), iki girişli kovalar, yaşlandırma (aging; aynı pozisyonun daha derin girişi eski aramalardan sonra da kalır), mat skorlarını doğru saklar (mat ya da tablebase skoru yalnızca 50 hamle sayacı izin verdiğinde kullanılır), quiescence'ta da kullanılır. Statik değerlendirme tablo girişinde saklanır. Linux'ta tablo transparent huge page'lerle desteklenir.
- **Budama ve azaltmalar:** null-move budaması, razoring, reverse futility budaması, futility budaması (LMR derinliğinde), late-move budaması, taş alan ve sessiz hamlelerde SEE budaması, internal iterative reduction, history destekli late move reductions, cut-node ve improving ayarlamaları.
- **Uzatmalar:** yapraklardan uzakta şah uzatması ve TT hamlesinin singular uzatması (multi-cut ile; açıkça singular olan hamleye iki ply).
- **Tekrarlar:** tek bir hamleyle önceki bir pozisyonu tekrarlayabilen pozisyon en az beraberlik değerindedir.
- **Hamle sıralama:** TT hamlesi; MVV-LVA ve capture history'ye göre sıralı, eşiği capture history'ye göre kayan static exchange evaluation ile iyi ve kötü olarak ayrılan taş almalar (kötü almalar sessiz hamlelerden sonra), killer hamleler, malus'lu history (çıkış ve varış karesinin saldırı altında olup olmamasına göre ayrılmış), continuation history (bir ve iki yarım hamle geriye).
- **Quiescence:** taş almalar ve terfiler (SEE'ye göre en fazla bir piyonun yaklaşık üçte biri kadar kaybettiren bir alış da aranır), şahtan kaçışlar (sessiz kaçışlar yalnızca bir kaçış kesin kayıptan kurtulana kadar), SEE, delta ve hamle sayısı budaması (ilk iki hamleden sonra yalnızca terfiler, geri almalar ve şah çekmeler); bound'u izin verdiğinde stand pat değeri transposition table skorudur.
- **Hamle yapmadan budama:** sessiz bir hamlenin yasallığı ve şah çekip çekmediği, şah altındaki bir düğümde ise her hamlenin yasallığı, hamle yapılmadan bitboard'lardan belirlenir; böylece budanan ve yasa dışı hamleler hiç yapılıp geri alınmaz.
- **Düzeltme geçmişi (correction history):** statik değerlendirme, piyon yapısına, taşların yerleşimine ve hamle çiftlerine (son hamle ile iki ve dört yarım hamle önceki hamle) göre, aramanın o oyunda bunlar için bulduğu sonuçlarla düzeltilir.
- **Oyun sonu tablebase'leri:** 3-5 taşlı Syzygy WDL ve DTZ tabloları. Arama, bir taş alma ya da piyon hamlesinden hemen sonraki pozisyonları tablolara sorar; kök pozisyon tablolardaysa hamleler DTZ'ye göre sıralanır, böylece kazanılmış oyun sonları 50 hamle kuralı içinde kazanılır. Dosyalar `SyzygyPath` verildiğinde belleğe eşlenir.

#### Paralellik

32 thread'e kadar Lazy SMP.

- **Thread birimleri:** arama kodu her thread için ayrı derlenir ve her kopyanın kendi durum bloğu vardır. Thread'e özel duruma ulaşmak için thread-local storage ya da işletim sisteminin thread API'si kullanılmaz.
- **Thread havuzu:** yardımcı thread'ler bir kez oluşturulur ve aramalar arasında CPU harcamadan bekler.
- **Paylaşılan durum:** thread'ler yalnızca transposition table'ı paylaşır. Yardımcı thread'ler kademeli aspiration window'lar kullanır.
- **En iyi hamle:** tüm thread'lerin kök sonuçları üzerinden oylamayla seçilir.

#### Zaman Yönetimi

- **Süre dağıtımı:** hamle başına süre oyunun gidişine göre belirlenir: kalan sürenin bir payı artı beklenen artışlar; bu pay oyunun ilk hamlelerinde giderek büyür.
- **Hamle başına ayarlama:** en iyi hamle sabit kaldığında ya da node'ların çoğu tek bir kök hamleye gittiğinde durma zamanı kısaltılır; en iyi hamle değiştiğinde ya da skor düştüğünde uzatılır.
- **Güvenlik:** hamle başına kesin bir üst sınır ve ayarlanabilir bir Move Overhead.

#### Değerlendirme

Orta oyun ile oyun sonu arasında kademeli geçiş yapan (tapered) klasik bir değerlendirme:

- **Temel:** materyal ve taş-kare tabloları (artımlı), açmazları hesaba katan bir hareket alanında mobilite, fil çifti, tempo.
- **Taş çiftleri:** her taş çifti (piyon-piyon hariç), iki taşın türüne, renklerine ve göreli konumuna bağlı bir değer taşır; artımlı tutulur.
- **Şah bölgeleri:** her taş ayrıca karesine ve iki şahın her birinin bulunduğu bölgeye bağlı bir değer taşır; artımlı tutulur.
- **Piyon yapısı:** çift, izole, desteklenen ve yan yana (phalanx) piyonlar; ayrıca her piyon çifti (kendi ve rakip) için dikeylerine ve yatay sıralarına bağlı bir değer; piyon önbelleğinde tutulur.
- **Geçer piyonlar:** yatay sıra, şah mesafeleri, dikey, serbest ve korunan yol.
- **Taşlar:** açık ve yarı açık dikeylerde kaleler, at karakolları (outpost).
- **Şah güvenliği:** karesel bir tehlike değeriyle tek bir şah güvenliği terimi (şah çevresine saldıran taşlar ve ağırlıkları, zayıf çevre kareleri, güvenli ve güvensiz şah çekmeler, kanat saldırısı ve savunması, rok tarafına göre piyon siperi ve fırtınası) ve şaha karşı açık hatlar (açık hatlar, fırtına piyonları, siper piyonu olmayan hatlardaki kale ve vezirler).
- **Tehditler:** piyon tehditleri, korumasız taşlar, kısıtlanan kareler, vezire yönelik tehditler.
- **Oyun sonu ölçek faktörü:** beraberliğe yakın materyal, zıt renkli filler, yanlış fil, tipik berabere tek piyonlu oyun sonları, kale oyun sonları, az piyon.
- **Özel oyun sonu bilgisi:** yalnız şaha karşı mat kalıpları (KBNK dahil), binary'ye gömülü bir KPK bitbase'i, KQ-KR, KR-KB ve KR-KN.

Şah güvenliği terimi dışındaki her terim kendi parametrelerine göre doğrusaldır ve bu değerler yaklaşık 5,9 milyon sessiz pozisyon üzerinde ayarlandı (taş-çifti ve şah-bölgesi değerleri ayrı uydurulur ve ayar sırasında sabit tutulur); şah güvenliği sabitleri oyun sonuçlarına uyduruldu. `tuner/check_eval.py`, Python modelinin motorun değerlendirmesini birebir ürettiğini kanıtlar. Değerlendirme, açılışta POPCNT kullanan ya da düz x86-64 kod yolunu seçer.

### Derleme

#### Gereksinimler

- **Linux, release derlemesi:** NASM 2.16 ya da daha yenisi, GNU `ld` ve Windows çalıştırılabilir dosyası için LLVM (`lld-link`, `llvm-dlltool`, `llvm-rc`).
- **Windows:** NASM ve Visual Studio Build Tools ("x64 Native Tools Command Prompt").
- **İsteğe bağlı; testler, taktikler ve ayar için:** Python 3.8 ya da daha yenisi ile `python-chess`; tuner için ayrıca `numpy` ve `scipy`.

#### Linux

```sh
sudo apt install nasm lld llvm
sh build/build.sh
```

Bu komut `dist/zeval` (Linux) ve `dist/zeval.exe` (Windows, çapraz derlenmiş) dosyalarını üretir; her biri 32 thread birimi içerir.

Denemeler için hızlı, tek thread'li bir derleme:

```sh
sh tests/build1.sh ./zeval
```

#### Windows

`nasm.exe`'nin `PATH` üzerinde olduğu bir "x64 Native Tools Command Prompt" açın:

```bat
build\build.bat
```

Çalıştırılabilir dosya `dist\zeval.exe`'dir.

#### Derleme Anahtarları

Arama ve değerlendirme özellikleri derleme zamanında açılıp kapatılan anahtarlardır; `src/p1_data.asm` ve `src/eval.asm` dosyalarının başlıklarında belgelenmiştir:

```sh
NASMFLAGS="-DSING=0" sh build/build.sh          # örneğin: singular uzatma olmadan
```

Tüm anahtarların ve ayarlanabilir sabitlerin varsayılan değerleri ve test durumları [docs/README.md](docs/README.md) dosyasındadır.

### Kullanım

**Zeval**, Universal Chess Interface (UCI) protokolünü konuşur ve her UCI arayüzünde ya da turnuva yöneticisinde çalışır (Arena, Cute Chess, fastchess, cutechess-cli, Lucas Chess, python-chess ve diğerleri).

#### UCI Seçenekleri

| Seçenek | Varsayılan | Aralık | Açıklama |
|---|---|---|---|
| `Hash` | 32 | 1 - 32768 | transposition table boyutu (MB) |
| `Clear Hash` | | düğme | transposition table'ı ve history tablolarını boşaltır |
| `Threads` | 1 | 1 - 32 | arama thread'leri (Lazy SMP) |
| `NumaPolicy` | auto | auto, system, none | birden çok NUMA node'u olan makinede thread'lerin ve belleklerinin yerleşimi (aşağıda) |
| `Move Overhead` | 12 | 0 - 5000 | arayüz ve ağ gecikmesi için ayrılan süre (ms) |
| `Ponder` | false | onay kutusu | yalnızca motor sunduğunda ponder yapan arayüzler için; `go ponder` için ayar gerekmez |
| `SyzygyPath` | `<empty>` | klasörler | Syzygy tablebase klasörleri, Windows'ta `;`, Linux'ta `:` ile ayrılır; boş = tablebase yok |
| `SyzygyProbeDepth` | 1 | 1 - 100 | `SyzygyProbeLimit` kadar taşlı pozisyonların sorulduğu en küçük derinlik |
| `Syzygy50MoveRule` | true | onay kutusu | 50 hamle kuralının beraberliğe çevirdiği galibiyet ya da yenilgi beraberlik sayılır |
| `SyzygyProbeLimit` | 5 | 0 - 5 | sorulan bir pozisyonun en fazla taş sayısı (0 = sorma yok) |

#### Büyük Sayfalar (Windows)

Süreç "Lock pages in memory" (`SeLockMemoryPrivilege`) hakkına sahipse Zeval transposition table'ı (`Hash` 2 MB ve üzeri) ve diğer tablolarını 2 MB'lık sayfalara koyar. Bu hak varsayılan olarak hiçbir hesapta yoktur:

1. `secpol.msc` açın (Windows Home'da yoktur); Yerel İlkeler > Kullanıcı Hakları Ataması altında "Lock pages in memory" ilkesine (Türkçe Windows'ta adı çevrilmiştir) hesabınızı ekleyin.
2. Oturumu kapatıp yeniden açın.
3. Yönetici hesabında arayüzü ya da terminali ayrıca "Yönetici olarak çalıştır" ile başlatın.

Bundan sonra `uci`, `Hash` ve `Threads` komutlarının ardından gelen info satırı nelerin büyük sayfada olduğunu yazar. Hak yoksa hiçbir şey değişmez ve hiçbir şey yazılmaz; `lpinfo` komutu iki durumda da yanıt verir.

Büyük sayfa bitişik boş bellek ister ve diske hiç taşınmaz: bilgisayar uzun süre açık kaldıysa Windows yeniden başlatılana kadar reddedebilir (hata 1450) ve `Hash` sisteme yetecek bellek bırakmalıdır. Linux'ta bir ayar gerekmez.

#### NUMA

Birden çok NUMA node'u olan bir makinede (iki ya da daha çok soket, bazı iş istasyonu ve sunucu işlemcileri) Zeval her arama thread'ini bir node'a bağlayabilir ve hash tablosunu kullanılan node'lara yayabilir. Arama değişmez. `NumaPolicy`:

- `auto` (varsayılan): `Threads`, en büyük node'un işlemci sayısının yarısından fazlaysa ya da node başına en az 4 ise (en büyüğün %60'ından küçük node'lar sayılmaz).
- `system`: `Threads` 2 ve üzeri olduğunda her zaman.
- `none`: hiçbir zaman; her şeyi işletim sistemi yerleştirir.

Tek thread ya da tek node ile hiçbir şey yapılmaz. Böyle bir makinede `setoption` sonrasındaki info satırı ne yapıldığını yazar; `numainfo` komutu her makinede yazar. Kullanılan node'lar değişince hash tablosu boşalır; `Threads` ve `NumaPolicy` oyun başlamadan ayarlanmalıdır. Windows'ta her yardımcı thread'in tabloları da kendi node'unun belleğine taşınır; daha önce arama yapmış bir yardımcı orada boş history ile başlar.

Sürece verilmiş affinity'ye uyulur (`taskset`, `numactl --cpunodebind`, `start /affinity`); Linux'ta sürecin kendi bellek politikası varsa (`numactl --interleave` / `--membind`) hash tablosu o politikaya bırakılır. 64'ten çok mantıksal işlemcili Windows'ta (birden çok işlemci grubu): Windows 11 / Server 2022 öncesinde süreç tek bir grupta çalışır ve NUMA yerleşimi o grubun içinde kalır (grup tek node ise hiçbir şey yapılmaz); Windows 11 / Server 2022 ve sonrasında bir grubun tamamını kapsayan affinity fark edilmeyebilir. Aynı makinede birden çok motor çalışıyorsa (turnuva maçları) her birine ayrı affinity verin ya da `none` seçin; yoksa hepsi aynı node'lara bağlanır.

#### Desteklenen UCI Komutları

- `uci`, `isready`, `ucinewgame`, `setoption name <name> value <value>`
- `position [startpos | fen <fen>] moves <moves>`
- `go`: `depth`, `nodes`, `movetime`, `wtime` / `btime` / `winc` / `binc` / `movestogo`, `infinite`, `searchmoves`, `ponder` ile
- `ponderhit`, `stop`, `quit`

`go ponder` sınırsız arar ve `ponderhit` ya da `stop` gelene kadar `bestmove` vermez. Süre `go` anından sayılır: `ponderhit`ten sonra
`go`nun sınırları geçerli olur. Kesin sınır geçilmişse ya da bir iterasyon süre dolmuş olarak bitmişse cevap hemen gelir; yoksa o anki
iterasyonun sonunda.

Çıktıda tam ana varyant (principal variation), `seldepth`, `hashfull`, uzun aramalarda `currmove` satırları ve `bestmove ... ponder ...` yer alır.

#### Konsol Modu

Arayüz olmadan başlatıldığında Zeval terminalde oynar:

```sh
./zeval
```

Hamleleri `e2e4` biçiminde yazın (terfi: `e7e8q`). Diğer komutlar:

- `go`: motor hamle yapar.
- `new`: yeni oyun.
- `time <ms>`: hamle başına süre.
- `d`: tahtayı gösterir.
- `perft <n>`: hamle üretimi sayımı.
- `eval`: statik değerlendirme; `evalcfg`: derlemenin değerlendirme anahtarları (bit maskesi).
- `verify`: her hamleden sonra artımlı durumun kontrolünü açar ya da kapatır (uyuşmazlıkta çıkış kodu 2).
- `tbinfo`: bulunan tablebase dosyaları; `tbprobe` / `tbdtz`: mevcut pozisyonun WDL değeri / sıfırlamaya uzaklığı (DTZ); `tbraw`, `tbrawz <wdl>`: ham tablo değerleri.
- `numainfo`: NUMA politikası, node'lar, node başına thread sayısı, hash tablosunun bunlara yayılıp yayılmadığı ve (Windows) kaç yardımcı thread'in tablolarının kendi node'unda olduğu.
- `lpinfo` (Windows): hakkın olup olmadığı, hash'in ve kaç thread biriminin tablolarının büyük sayfada olduğu, yanlarında Windows hata kodu (1300: hak yok; 1450: bitişik boş bellek yok; 50: işlemci desteklemiyor).
- `quit`: çıkış.

`uci` yazıldığında motor UCI moduna geçer.

#### Sistem Gereksinimleri

Linux ya da 64 bit Windows 10 / 11 çalıştıran bir x86-64 işlemci (SSE2 ve SSE3; varsa POPCNT ve SSE4.1 kullanılır).

### Test

```sh
python3 tests/t_golden.py ./dist/zeval     # sabit derinlikte arama == kayıtlı referans
python3 tests/t_perft.py                   # hamle üretimi, python-chess ile karşılaştırma
python3 tests/t_uci.py                     # UCI uyumluluğu
python3 tests/t_cpu.py                     # build'in eski işlemcilerde çalışması (Linux, qemu-user)
./tactics.sh smoke                         # hızlı taktik testi (Windows: tactics.bat)
```

Test betikleri deponun kökündeki `zeval`'i (Windows'ta `zeval.exe`), yoksa `dist/` altındakini kullanır; başka bir derleme için `ENGINE=yol`.

Windows'ta `verify.bat`, bir derlemeyi kayıtlı referansla karşılaştırır. `verify_smp.bat` ve `verify_units.bat` ayrıca test derlemelerine ihtiyaç duyar; bunlar `tools\build_testbuilds.bat` ile üretilir (Linux: `sh tools/build_testbuilds.sh`).

`tests/match.py`, eşleştirilmiş açılışlar ve pentanomial SPRT ile self-play maçlar oynatır; arama ve değerlendirmedeki değişikliklere bu tür maçlarla karar verilir.

### Sınırlamalar

- **Desteklenmeyenler:** MultiPV, açılış kitapları ve 5 taştan büyük tablebase'ler.
- **Determinizm:** `Threads` 1'den büyükken arama deterministik değildir; tek thread ile sabit derinlikte arama deterministiktir.

### Lisans

Bu proje GNU General Public License v3.0 ile lisanslanmıştır. Ayrıntılar için [LICENSE](LICENSE)

### Teşekkürler

[CREDITS.md](CREDITS.md#türkçe)
