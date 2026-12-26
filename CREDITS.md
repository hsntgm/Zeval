# Credits

[English](#english) · [Türkçe](#türkçe)

---

## English

**Zeval** exists because of people who, for decades, shared what they learned about teaching machines to play chess. This file is a thank-you to them.

### In memory of my father

This engine is written in loving memory of my father, who taught me chess.

### The chess programming community

To everyone who has given their heart to chess programming: the researchers, engine authors, forum posters, wiki editors, testers and tuners who have produced algorithms, published papers, answered questions and opened their source code for more than half a century. Alpha-beta, transposition tables, null-move pruning, late move reductions, static exchange evaluation, magic bitboards, Texel-style tuning, Lazy SMP: every one of these exists because somebody explained it in public. This engine is a small piece of that shared work.

### The Chess Programming Wiki and Lichess

- **[Chess Programming Wiki](https://www.chessprogramming.org/)**, founded by Mark Lefler in 2007 and kept alive by Gerd Isenberg and the CPW team. It was my main reference while writing this engine.
- **[Lichess](https://lichess.org/)**, a free and open-source chess server, now hosts the Chess Programming Wiki. Lichess also helped me a great deal during development. Please consider [supporting Lichess](https://lichess.org/patron).

### TalkChess

**[TalkChess](https://talkchess.com/)**, the Computer Chess Club forum, and everyone who answers questions there, from a first perft bug to the finest details of search and evaluation. I learned a great deal from its discussions. Thank you to its members and moderators.

### Open-source engines and the people behind them

This engine was shaped by what I learned from many open-source engines. Here I name those whose contribution I can point to specifically:

- **Stockfish** and its developers: ideas for time management and Lazy SMP thread selection, the reference for endgame knowledge and tactical comparisons, and, through its static evaluation (version 19, GPLv3), the reference values that the piece-pair table was fitted to (see WhiteBox below). Positions from the games of its test framework were used as labelled data in the present tune (E44).
- **Ethereal** (Andrew Grant) and **Stash** (Gediminas Masaitis): positions from their games were used as labelled data while tuning the evaluation. A sample of the tuning positions, without labels, gives the endgame start positions of `tests/endgames.epd`.
- **Andrew Grant**'s paper *Evaluation & Tuning in Chess Engines* (2020): the method behind `tuner/resolve.py`, which builds training positions from the engine's own games by playing out the principal variation of a fixed-depth search.
- **Zurichess** (Alexandru Mosoi): the quiet-labelled position set used as tuning data.
- **Arasan** (Jon Dart): the test suites `arasan2026`, `bt2630`, `ecmgcp`, `iq4`, `lapuce2` and `wacnew` in `tactics/suites_epd/` and `tests/wac.epd` (MIT license, see `THIRD_PARTY_NOTICES.md`).

<!-- Add here any other engine whose source you studied, with its author. -->

### Data, tables and tools

- **PeSTO piece-square tables** (Ronald Friederich, Rofchade): the starting values of the tables, later retuned.
- **Texel tuning** (Peter Österlund): the method behind the evaluation tuner.
- **Syzygy tablebases** (Ronald de Man): the table format the engine reads and probes, and the tables used to calibrate and fit the endgame evaluation.
- **noob_3moves opening book**, from the book collection of the Stockfish project ([official-stockfish/books](https://github.com/official-stockfish/books), CC0 1.0): the start positions of the test matches and of the self-play data (`tests/books/noob_3moves.epd`, unchanged). Five more books of that collection gave the openings of the self-play games of the present tune (E44).
- **WhiteBox** (JackYBT, GPLv3, [github.com/JackYBT/whitebox](https://github.com/JackYBT/whitebox)): the program that fits a table of piece-pair values (`fit_pairs`, scheme 2, locally modified) and the position corpus (1.55 million positions) it was run on. The reference values for those positions are Stockfish 19's static evaluations. The result is the table `pairs_pf` of `src/eval.asm` (17,280 integers, written by `tools/gen_pairs.py`, switch `EV_PAIRS`), a fitted summary applied on top of this engine's own evaluation; since E43 it is the mean of that table and a new fit by a program of our own (`tuner/fit_tables.py`); no Stockfish or WhiteBox source code is part of the engine. The same corpus, with those reference values turned into soft labels (1.49 million positions after the quiet filter), was one of the tuning data sets of the retuned tables (`CHANGELOG.md`); in the present tune (E44) its positions have the results of their games as labels. Its pawn-pair study gave the slot layout of the pawn-pair values (`EV_PPAIRS`, table `ppv`); those values were fitted by this engine's own tuner. Its king-zone tables gave the idea of the table `kzone_pf` (`EV_KZONE`); that table was fitted by a program of our own on the main part of that corpus (1.4 million positions) with the same reference values (`tuner/fit_tables.py`). The corpus, converted to labelled positions, is in `tuner/data/` (`THIRD_PARTY_NOTICES.md`).
- **python-chess** (Niklas Fiekas): used throughout the test scripts.
- **cutechess**, **fastchess**, **Arena**, **Lucas Chess**: the GUIs and tournament managers the engine was run with or is meant to run in.
- **Chess-EPDs** (Chris Whittington): the test suites `bratko-kopec`, `hard-mates-blass-uri`, `kaufman`, `nolot` and `silent-but-deadly` in `tactics/suites_epd/` (public domain).
- **Classic test positions** (Win At Chess by Fred Reinfeld, Encyclopedia of Chess Middlegames, and the other suites above): the tactics checks of `tactics/` and `tests/`. Every third-party file of the repository is listed in `THIRD_PARTY_NOTICES.md`.

### Claude

This engine was developed with the assistance of **[Claude](https://www.anthropic.com/claude)**, the AI assistant made by Anthropic, and guided throughout by human knowledge and decisions: what to build, what to test, what to keep and what to throw away.

### About the code

The ideas in this engine come from the sources above and from the shared knowledge of the field. If you believe something here is missing or wrongly credited, please open an issue.

---

## Türkçe

**Zeval**, makinelere satranç oynamayı öğretmek için öğrendiklerini yıllardır başkalarıyla paylaşan insanların emeği sayesinde var. Bu dosya, onlara bir teşekkürdür.

### Babamın anısına

Bu motor, bana satrancı öğreten babamın aziz hatırasına adanmıştır.

### Satranç programlama topluluğu

Gönlünü satranç programlamaya vermiş herkese: yarım asırdan uzun süredir algoritma geliştiren, makale yazan, soru yanıtlayan ve kodunu herkese açan araştırmacılara, motor yazarlarına, forum üyelerine, wiki editörlerine, test edenlere ve parametre ayarlayanlara teşekkür ederim. Alfa-beta, transposition table, null-move budaması, late move reductions, static exchange evaluation, magic bitboard, Texel tarzı parametre ayarı, Lazy SMP... Bunların her biri, birileri bildiğini herkesle paylaştığı için bugün hepimizin elinde. Bu motor, o ortak emeğin küçük bir parçasıdır.

### Chess Programming Wiki ve Lichess

- **[Chess Programming Wiki](https://www.chessprogramming.org/)**, 2007'de Mark Lefler tarafından kuruldu ve Gerd Isenberg ile CPW ekibi sayesinde yaşamaya devam ediyor. Bu motoru yazarken başvurduğum başlıca kaynak oldu.
- Ücretsiz ve açık kaynaklı satranç sunucusu **[Lichess](https://lichess.org/)**, artık Chess Programming Wiki'ye ev sahipliği yapıyor. Geliştirme sürecinde bana da çok yardımı dokundu. [Lichess'e destek olmayı](https://lichess.org/patron) düşünebilirsiniz.

### TalkChess

**[TalkChess](https://talkchess.com/)** (Computer Chess Club forumu) ve orada soru yanıtlayan, deneyimini paylaşan herkes: ilk perft hatasından arama ve eval'in en ince ayrıntılarına kadar. Oradaki tartışmalardan çok şey öğrendim. Üyelerine ve moderatörlerine teşekkürler.

### Açık kaynak motorlar ve geliştiricileri

Bu motor, pek çok açık kaynak motordan öğrendiklerimle şekillendi. Burada, katkısını somut olarak gösterebildiklerimi anıyorum:

- **Stockfish** ve geliştiricileri: zaman yönetimi ile Lazy SMP'de thread seçimi için fikir kaynağı; oyun sonu bilgisi ve taktik karşılaştırmaları için başvuru noktası; ayrıca statik değerlendirmesi (sürüm 19, GPLv3) üzerinden, taş-çifti tablosunun fit edildiği referans değerler (aşağıdaki WhiteBox'a bakın). Test altyapısındaki oyunlardan alınan pozisyonlar şimdiki ayarda (E44) etiketli veri olarak kullanıldı.
- **Ethereal** (Andrew Grant) ve **Stash** (Gediminas Masaitis): oyunlarından alınan pozisyonlar, eval'i ayarlarken etiketli veri olarak kullanıldı. Bu pozisyonlardan etiketsiz bir örneklem, `tests/endgames.epd`'deki oyun sonu başlangıç pozisyonlarını oluşturuyor.
- **Andrew Grant**'ın *Evaluation & Tuning in Chess Engines* (2020) makalesi: `tuner/resolve.py`'nin yöntemi; eğitim pozisyonları, motorun kendi oyunlarından sabit derinlikli bir aramanın ana varyantı oynanarak elde ediliyor.
- **Zurichess** (Alexandru Mosoi): parametre ayarında kullanılan, "sessiz" (quiet) olarak etiketlenmiş pozisyon kümesi.
- **Arasan** (Jon Dart): `tactics/suites_epd/` içindeki `arasan2026`, `bt2630`, `ecmgcp`, `iq4`, `lapuce2` ve `wacnew` test setleri ile `tests/wac.epd` (MIT lisansı, bkz. `THIRD_PARTY_NOTICES.md`).

<!-- Kaynak kodunu incelediğiniz diğer motorları, yazarlarıyla birlikte buraya ekleyin. -->

### Veri, tablolar ve araçlar

- **PeSTO taş-kare tabloları** (Ronald Friederich, Rofchade): tabloların başlangıç değerleri olarak kullanıldı, sonrasında yeniden ayarlandı.
- **Texel yöntemi** (Peter Österlund): eval tuner'ının dayandığı parametre ayarı yöntemi.
- **Syzygy tablebase'leri** (Ronald de Man): motorun okuyup sorguladığı tablo biçimi; ayrıca oyun sonu değerlendirmesini kalibre etmek ve ayarlamak için kullanıldı.
- **noob_3moves açılış kitabı**, Stockfish projesinin kitap koleksiyonundan ([official-stockfish/books](https://github.com/official-stockfish/books), CC0 1.0): test maçlarının ve self-play verisinin başlangıç pozisyonları (`tests/books/noob_3moves.epd`, değiştirilmeden). Şimdiki ayarın (E44) self-play oyunlarının açılışları aynı koleksiyonun beş kitabından alındı.
- **WhiteBox** (JackYBT, GPLv3, [github.com/JackYBT/whitebox](https://github.com/JackYBT/whitebox)): taş-çifti değerleri tablosunu fit eden program (`fit_pairs`, scheme 2, yerelde değiştirildi) ve üzerinde çalıştırıldığı pozisyon külliyatı (1,55 milyon pozisyon). Bu pozisyonların referans değerleri Stockfish 19'un statik değerlendirmeleridir. Sonuç `src/eval.asm` içindeki `pairs_pf` tablosudur (17.280 tamsayı, `tools/gen_pairs.py` ile yazılır, `EV_PAIRS` anahtarı): motorun kendi değerlendirmesinin üstüne eklenen, fit edilmiş bir özet; E43'ten beri o tablonun ve kendi programımızla (`tuner/fit_tables.py`) yapılan yeni bir fit'in ortalamasıdır; motorda Stockfish ya da WhiteBox kaynak kodu yoktur. Aynı külliyat, bu referans değerleri yumuşak etiketlere çevrilerek (quiet filtresinden sonra 1,49 milyon pozisyon), yeniden ayarlanan tabloların ayar verilerinden biri oldu (`CHANGELOG.md`); şimdiki ayarda (E44) bu pozisyonların etiketi, oyunlarının sonucudur. Piyon-çifti çalışması, piyon-çifti değerlerinin (`EV_PPAIRS`, `ppv` tablosu) slot düzenini verdi; bu değerler motorun kendi tuner'ı ile fit edildi. Şah-bölgesi tabloları `kzone_pf` tablosunun (`EV_KZONE`) fikrini verdi; bu tablo o külliyatın ana bölümünde (1,4 milyon pozisyon) aynı referans değerlerle kendi programımızla fit edildi (`tuner/fit_tables.py`). Külliyat, etiketli pozisyonlara çevrilmiş haliyle `tuner/data/` altında (`THIRD_PARTY_NOTICES.md`).
- **python-chess** (Niklas Fiekas): tüm test betiklerinde kullanıldı.
- **cutechess**, **fastchess**, **Arena**, **Lucas Chess**: motoru çalıştırdığım ya da çalışmasını hedeflediğim arayüzler ve turnuva yöneticileri.
- **Chess-EPDs** (Chris Whittington): `tactics/suites_epd/` içindeki `bratko-kopec`, `hard-mates-blass-uri`, `kaufman`, `nolot` ve `silent-but-deadly` test setleri (kamu malı).
- **Klasik test pozisyonları** (Fred Reinfeld'in Win At Chess'i, Encyclopedia of Chess Middlegames ve yukarıdaki diğer setler): `tactics/` ve `tests/` altındaki taktik kontrolleri. Repodaki bütün üçüncü taraf dosyalar `THIRD_PARTY_NOTICES.md`'de listeleniyor.

### Claude

Bu motor, Anthropic'in geliştirdiği yapay zekâ asistanı **[Claude](https://www.anthropic.com/claude)**'un yardımıyla geliştirildi. Süreç boyunca motor tasarımı insan bilgisi ve kararlarıyla yönlendirildi: neyin yapılacağına, neyin test edileceğine, neyin tutulup neyin atılacağına insan karar verdi.

### Kod hakkında

Bu motordaki fikirler yukarıda anılan kaynaklardan ve alanın ortak birikiminden geliyor. Eksik ya da yanlış verilmiş bir atıf olduğunu düşünüyorsanız lütfen bir issue açın.
