# MVS-analyzer — Аудит и статус исправления багов (`v1.5.0`, ветка `fix/bug-audit-v1.5.0`)

> **Дата аудита и фиксов:** 2026-12-01  
> **Базовый коммит:** `fe946bf` (`main`, `v1.5.0`)  
> **Расположение документа:** перенесён из корня в `docs/BUG_AUDIT.md`, так как `tools/test_root_layout.py` проверяет строгий список из 15 корневых файлов репозитория.

---

## Статус исправлений (Stage 50)

| Статус | Баги | Комментарий |
|---|---|---|
| **Исправлено полностью (19)** | `BUG-01`, `BUG-02`, `BUG-03`, `BUG-04`, `BUG-06`, `BUG-07`, `BUG-08`, `BUG-10`, `BUG-11`, `BUG-12`, `BUG-13`, `BUG-14`, `BUG-21`, `BUG-22`, `BUG-23`, `BUG-24`, `BUG-25`, плюс 2 скрытых бага шага `Independent validation-tool regressions` в CI (`validation/requirements-rank-reference.txt` без пина `numpy==2.3.5` для `prospective_cases.py` и отсутствие мока `os.sched_getaffinity` в `validation/test_prospective_cost_probe.py` на 4-ядерном CI-раннере) | Оба активных P0-блокера CI, все баги `Benchmark/`, `Infrastructure/`, `MvsAnalyzer.Cli/`, `Core/MelsmAnalysis.cs`, `.github/workflows/release.yml`, Python SDK/workflow, Colab, `change_guard.py`, `migrate_root_layout.py`, валидационных тестов CI и тестовых обвязок. Пересобраны `notebooks/MVS_Colab*.ipynb`, `Assets/colab-cli-source.zip` и оформлен манифест `validation/source-pin-revisions-v6.json`. |
| **Исправлено частично (3)** | `BUG-09` (все, кроме `Core/Models.cs`), `BUG-16` (`Core/MelsmAnalysis.cs` передаёт нештрафованный `RawObjective`), `BUG-20` (`Benchmark/BenchmarkMath.cs`) | Оставшиеся части находятся в замороженных `Core/*.cs` (см. ниже). |
| **Отложено: заблокировано замороженными историческими протоколами (5)** | `BUG-05` (`Core/AnalysisEngine.cs`), `BUG-15` (`Core/NumericalMethods.cs`), `BUG-17` (`Core/MetricRegistry.cs`), `BUG-18` (`Core/CalibrationRecommendations.cs`), `BUG-19` (`Core/VarianceAnalysis.cs`) + замороженные части `BUG-09`/`BUG-16`/`BUG-20` (`Core/Models.cs`, `Core/NumericalMethods.cs`, `Core/ScientificInfrastructure.cs`) | Эти 6 файлов `Core/*.cs` криптографически привязаны к неизменяемым историческим протоколам (`validation/benchmark-suite-v1.json`, `validation/prospective-ademp-v1.json`, `validation/candidate_set_stability.py`, `docs/ROUND49_VARIANCE_BOOTSTRAP_PROTOCOL.md`). Их изменение требует отдельного научного раунда с переверсионированием протоколов (`v1.6` / Round 54+), иначе падают `benchmark_suite.py` и `test_prospective_ademp.py`. |

---

## Сводка исходного аудита

| Приоритет | Кол-во | Что входит |
|---|---:|---|
| **P0 (Блокеры CI)** | 2 | Оба активных падения последнего прогона GitHub Actions (`41270404054`): джобы `cli-python` и `static`. |
| **P1 (Критичные)** | 12 | Ошибки статистической/численной логики (`Core/`, `Benchmark/`), безопасности плагинов и CSV-импорта, CWD-загрязнение на Linux, релизные контрольные суммы и критичные Windows-дефекты (включая поломку SHA-256 в `change_guard.py` и 47 падений `migrate_root_layout.py`). |
| **P2 (Средние)** | 11 | Краевые случаи оптимизатора/гессиана/квантилей, расхождения контрактов метрик и рекомендаций, мелкие баги CLI/Python API и непереносимость тестовых обвязок на Windows. |
| **Итого** | **25** | Все пункты привязаны к точным файлам и строкам. |

---

## Покрытие проверки и среда

- **Подтверждено вживую по логам GitHub Actions (Linux `ubuntu-26.04`):** последний прогон `41270404054` на коммите `fe946bf` — обе джобы (`static` и `cli-python`) красные.
- **Прогнано вживую на Windows 11 / Python 3.12:**
  - `python -m pytest python/tests -v --tb=short` → **26 failed, 72 passed, 75 skipped**.
  - `python tools/test_root_layout.py` → **47 failures, 14 errors**.
  - `python tools/test_paper_benchmark_runner.py` → **88 errors** (`FileNotFoundError: bash`).
  - `python tools/test_release_bundle.py` → **1 failure, 7 errors**.
  - `python tools/test_colab.py` → **1 failure, 3 errors**.
  - `python tools/test_colab_control.py` → **1 error** (`signal.SIGKILL`).
  - `python tools/test_paper_benchmark.py` → **2 errors** (`WinError 1314` на `symlink_to`).
  - Живые минимальные репродусеры для `change_guard.py` (`O_BINARY`), `migrate_root_layout.py` (`st_ctime_ns`) и `mvs_colab.safe_extract` (`/tmp/bad`).
  - Прошли чисто: `tools/check_csharp_structure.py` (115 файлов), `tools/check_cli_contract.py`, `tools/test_source.py` (6/6), `tools/test_backups.py` (17/17), `tools/test_colab_lifecycle.py` (29/29), `tools/test_failure_reporting.py` (5/5), `tools/test_round2.py` (21/21), `tools/test_source_pins.py` (88/88), `tools/test_ui_patch.py` (18/18), `.codex/skills/mvs-safe-development/scripts/test_change_guard.py` (30/30).
  - Также отдельно проверен `Assets/colab-cli-source.zip` напрямую из git-объекта `HEAD` — устаревших файлов внутри архива нет (`0` расхождений).
- **Ограничение локальной среды:** локально установлен только .NET runtime (8.0/9.0), без `.NET 8 SDK`, поэтому `dotnet build` / `dotnet test` локально не запускались; все C#-дефекты в `Core/`, `Benchmark/`, `Infrastructure/`, `MvsAnalyzer.Cli/` проверены статическим анализом кода (и для `BUG-01` подтверждены живыми логами CI).

---

## P0 — Активные блокеры CI (падает прогон `41270404054`)

### BUG-01 — Необработанное `JsonException` в `BenchmarkStabilityMethod.ValidateBackup` и сломанный тест `BenchmarkExcluded`
- **Статус в CI:** Падает джоба `cli-python`, шаг `Resumed partial export evidence regressions`, кейс `benchmark_validation_callbacks_absent`.
- **Файлы и строки:**
  - `Benchmark/BenchmarkMath.cs:144-164` (`BenchmarkStabilityMethod.ValidateBackup`)
  - `validation/resume_output_harness/Program.cs:304-311` (`Suite.BenchmarkExcluded`)
- **Симптом (из лога CI `41270404054`):**
  ```text
  System.InvalidOperationException: Benchmark pre-model path acquired observers.
     at Suite.Assert(Boolean condition, String message) in .../validation/resume_output_harness/Program.cs:line 84
     at Suite.BenchmarkExcluded(String dir) in .../validation/resume_output_harness/Program.cs:line 309
  ```
- **Корневая причина:**
  1. `BenchmarkStabilityMethod.ValidateBackup` (строки 153 и 159) вызывает `unit.Value.Deserialize<BenchmarkRunner.StabilityCheckpoint>(...)` и `result.Deserialize<BenchmarkOutcome>(...)` без проверки `ValueKind == JsonValueKind.Object` и без перехвата `JsonException`. Остальная валидация `BackupSession.Validate` по контракту бросает `InvalidDataException`, а здесь повреждённый/несовпадающий по JSON-форме юнит роняет процесс сырым `System.Text.Json.JsonException`.
  2. Тест `Suite.BenchmarkExcluded` (`Program.cs:306`) берёт завершённый чекпоинт **калибровки** (`completed["calibrate"]`, где `Units["result"]` — JSON-массив `List<CalibrationRow>`), подменяет только `Request.Kind = "benchmark"` и `Request.Benchmark = null`, не очищая `Units`. При вызове `BackupSession.Validate` -> `ValidateBackup` падает `JsonException` на попытке десериализовать массив в `BenchmarkOutcome`, не доходя до ветки `Missing benchmark profile.` в `Infrastructure/BackupRunner.cs:49`.
- **Воспроизведение:**
  ```bash
  dotnet run --project validation/resume_output_harness/ResumeOutputHarness.csproj -c Release -- --candidate MvsAnalyzer.Cli/bin/Release/net8.0/mvs.dll --out /tmp/resume-repro
  ```
- **Направление исправления:**
  1. В `Benchmark/BenchmarkMath.cs:150-163` проверять `ValueKind == JsonValueKind.Object` и/или перехватывать `JsonException`, оборачивая его в `InvalidDataException("Invalid benchmark ... checkpoint.")`.
  2. В `validation/resume_output_harness/Program.cs:306` очищать `doc.Units` и сбрасывать `CalculationComplete = false` при конструировании синтетического benchmark-документа без профиля.

---

### BUG-02 — `tools/run_paper_benchmark_chunk.sh` падает с кодом `137` под `uutils timeout` на Ubuntu 26.04 и при эскалации `--kill-after`
- **Статус в CI:** Падает джоба `static`, шаг `Source and backup regressions`, тест `test_real_timeout_of_fake_cli_saves_incomplete_checkpoint`.
- **Файлы и строки:**
  - `tools/run_paper_benchmark_chunk.sh:75, 90, 97, 108`
  - `tools/test_paper_benchmark_runner.py:372-377`
- **Симптом (из лога CI `41270404054` на образе `ubuntu-26.04`):**
  ```text
  FAIL: test_real_timeout_of_fake_cli_saves_incomplete_checkpoint
  AssertionError: 1 != 0 : Benchmark command returned unexpected exit code 137; outputs/checkpoints retained.
  ```
  Причём тест завершился за ~1.18 с (не дожидаясь 120 с), но получил `137` вместо `124`.
- **Корневая причина:**
  1. На `ubuntu-26.04` (`ubuntu-latest` в GitHub Actions) системный `timeout` — это Rust `uutils/coreutils`, у которого комбинация `timeout --signal=INT --kill-after=120 1s ...` возвращает код **`137`** вместо ожидаемого GNU-кода **`124`**.
  2. Кроме того, даже под GNU `timeout`, если реальный бенчмарк не успеет завершиться за 120 с после `SIGINT`, `--kill-after=120` посылает `SIGKILL` и возвращает **`137`**, а строки 90/97/108 принимают за плановый таймаут **только `124`**, отбрасывая валидный чанк с чекпоинтом.
- **Воспроизведение:** `python3 tools/test_paper_benchmark_runner.py` на Ubuntu 26.04 (`uutils/coreutils`).
- **Направление исправления:** Заменить внешний `timeout --signal=INT --kill-after=120` на небольшой stdlib-супервизор на Python (например, подкоманда в `tools/paper_benchmark_paths.py`), который запускает процесс в отдельной группе, по истечении `chunk_seconds` шлёт `SIGINT`, через 120 с эскалирует в `SIGKILL` и **детерминированно возвращает `124` именно для планового таймаута** (оставляя внешний/OOM `SIGKILL` до истечения `chunk_seconds` ошибкой `137`).

---

## P1 — Критичные баги функциональности, математики, безопасности и Windows

### BUG-03 — Стадия plasmode на реальных данных падает в 100% репликаций на датасетах, удовлетворяющих документации (включая свой же PhysioNet `gaitndd`)
- **Файлы и строки:**
  - `Benchmark/BenchmarkRunner.cs:312-316, 433-450, 586-587`
  - `Benchmark/BenchmarkDatasets.cs:153-155, 225-239`
- **Корневая причина:** `BenchmarkDatasets.LoadReal` выбирает одну крупнейшую группу и пропускает любой CSV с `entities >= 8` и `minMeasurements = 6` (это же указано в `benchmark_data/README.md:53-55`). Но `BenchmarkRunner.Run` передаёт в `PlanReal` жёстко зашитый дизайн `gaitHeavy` (`EntitiesPerGroup = 16`, `MeasurementsPerEntity = 40`), а `BenchmarkDatasets.Plasmode` требует `usable.Count >= entitiesPerGroup * 2` (**32 сущности** минимум по **40 измерений**) и бросает `InvalidDataException`.
- **Воздействие:** Любой реальный датасет с 8–31 сущностью в крупнейшей группе (включая результат собственного конвертера `benchmark_data/prepare_physionet.py` для `gaitndd`, где крупнейшая когорта `hunt` = 20 субъектов, `control` = 16) проходит `LoadReal` без предупреждений, но затем **100% репликаций `real_*` падают** (`Completed = 0`).
- **Направление исправления:** Рассчитывать `entitiesPerGroup` и `measurements` для plasmode по фактическому `RealDataset` (`Math.Min(plan.Design.EntitiesPerGroup, usableCount / 2)` при минимуме 4 на группу и т. п.) либо проверять реальный порог 32×40 уже в `LoadReal` и обновить документацию.

---

### BUG-04 — Катастрофическое вычитание в Sherman–Morrison и отравление `MelsmEntity.LocationEffect` через `0.0 * NaN`
- **Файлы и строки:** `Core/MelsmAnalysis.cs:95-99, 120-129`
- **Корневая причина:**
  1. На строках 95–97 вычисляются `denominator = 1 + randomVariance * a` и `quad = c - randomVariance * b * b / denominator`. На крайних узлах Гаусса–Эрмита (при больших `omega` и малых `sigma`, когда `logV <= -36` и `weight = exp(-logV) ~ 1e16..1e18`) `+ 1` в `denominator` теряется в точности `double`, а вычитание двух чисел масштаба `~1e17` даёт погрешность `O(10)`: искажается лог-правдоподобие либо `quad < -1e-6` ложно возвращает `(double.NegativeInfinity, double.NaN)`.
  2. На строке 128 (`Integrate` при `predict == true`), если хотя бы один узел вернул `(-Infinity, NaN)` при конечном `likelihood`, то `weight = Math.Exp(-Infinity - likelihood)` равен `0.0`, а `location += 0.0 * double.NaN` в IEEE-754 даёт `NaN`, отравляя всё эмпирико-байесовское предсказание `LocationEffect` субъекта.
- **Направление исправления:** Переписать `quad` в заведомо неотрицательной форме без вычитания больших чисел: $\bar{r}_w = b / a$, $c_0 = \sum w_j (r_j - \bar{r}_w)^2$, тогда `quad = c0 + a * rBar * rBar / denominator`. В строке 128 пропускать узлы с `!double.IsFinite(logWeights[i])` или `weight <= 0`.

---

### BUG-05 — `AnalysisEngine.SplitEntities` может молча перевернуть порядок `GroupNames`, инвертируя знак эффекта и целевую группу симуляции
- **Файлы и строки:** `Core/AnalysisEngine.cs:26, 178, 430-441`
- **Корневая причина:** `AnalysisEngine.Build` (строка 26) задаёт порядок `GroupNames` по порядку первого появления группы в списке `observations`. `SplitEntities` (строка 439) просто фильтрует `data.Observations` и передаёт их в `Build`.
- **Воздействие:** На любом датасете, где строки разных групп перемешаны (например, отсортированном по `sequence` или `entity`), если первая строка группы A попала в `Calibration`, а первая строка группы B — в `Analysis`, порядок `Analysis.GroupNames` переворачивается в `[B, A]`. В `Results` меняются местами медианы групп и инвертируются знаки `Effect` (Cliff's delta) и `EffectPercent`. Если порядок перевернулся в `Calibration` при несбалансированных размерах групп, `Simulate` (строка 178: `bool affected = g == counts.Length - 1`) вводит симулированный эффект в группу другого размера.
- **Направление исправления:** Сохранять исходный порядок `data.GroupNames` при построении обеих половин в `SplitEntities` (передавать `groupOrder` в `Build` или упорядочивать наблюдения по индексу исходной группы).

---

### BUG-06 — `BenchmarkDatasets.Plasmode` обнуляет инъекцию сдвига локации на центрированных (zero-mean) реальных датасетах
- **Файлы и строки:** `Benchmark/BenchmarkDatasets.cs:161, 179`
- **Корневая причина:** `double commonShiftScale = Math.Abs(dataset.Pool.Average(x => x.Value));` — в отличие от `Core/AnalysisEngine.cs:87-89`, где используется `Math.Max(Math.Abs(center), pooledWithinSd)` с откатом к `1`, здесь нет резервной шкалы по SD.
- **Воздействие:** Для z-стандартизованных или центрированных реальных CSV `commonShiftScale ≈ 0`, и условие мощности `real_<name>_location_105` (строка 179) прибавляет `0 * (effect - 1) = 0`, превращая тест мощности в повторный нулевой прогон.
- **Направление исправления:** Считать `commonShiftScale` через `Math.Max(Math.Abs(center), pooledSd)` с fallback `1` при `<= 0` или нефинитном значении.

---

### BUG-07 — Тихое искажение чисел в 10–1000 раз и тихий сброс строк в `CsvImporter.TryDouble`
- **Файлы и строки:** `Infrastructure/CsvImporter.cs:83-91`
- **Корневая причина:** Строка 89 безусловно переписывает разделители:
  ```csharp
  v = decimalComma ? v.Replace(".", "").Replace((char)44, (char)46) : v.Replace((char)44, (char)46);
  ```
- **Воздействие:**
  - При `decimalComma == false` (по умолчанию): число с англоязычным разделителем тысяч `"1,234"` превращается в `1.234` (тихое занижение в **1000 раз**), а `"1,234.56"` превращается в `"1.234.56"` и тихо отбрасывается как `invalid/nonfinite`.
  - При `decimalComma == true`: число с точкой `"123.45"` превращается в **`12345`** (искажение в **100 раз**), а научная нотация `"1.5e-3"` — в **`15e-3`** (искажение в **10 раз**).
- **Направление исправления:** Удалять точки как разделители тысяч при `decimalComma == true` только при наличии запятой и строгом соответствии 3-значным группам (`^\s*[+-]?\d{1,3}(\.\d{3})+(,\d+)?$`), а при `decimalComma == false` не менять слепо любую запятую на точку (отклонять неоднозначные форматы вместо тихого искажения).

---

### BUG-08 — Повреждение состояния плагинов (`.installing` остаётся включённым) и обход лимита 64 МБ (zip-bomb) в `PluginManager`
- **Файлы и строки:** `Infrastructure/PluginManager.cs:30, 52, 58, 63-70`
- **Корневая причина:**
  1. Строка 63 создаёт временную папку распаковки `string temp = target + ".installing";` прямо внутри `Root` без `try/finally`-очистки. Если после распаковки `plugin.json` на следующем файле архива сработает проверка пути (строка 66) или `IOException`, папка `<Root>/<id>.installing` с `plugin.json` остаётся на диске. `ListInstalled()` (строка 30) рекурсивно сканирует `Directory.GetFiles(Root, "plugin.json", SearchOption.AllDirectories)` и загружает оборванную установку как установленный и **включённый** плагин (включая каждый вызов `OutputExporter.Export:61`).
  2. Строка 52 проверяет недоверенное поле заголовка ZIP `archive.Entries.Sum(e => e.Length) > MaxUnpackedBytes`, после чего строки 58 (`reader.ReadToEnd()`) и 67 (`entry.ExtractToFile`) выполняют неограниченную декомпрессию без подсчёта фактически распакованных байт.
- **Направление исправления:** Удалять `temp` в `finally` при ошибке; в `ListInstalled()` сканировать только непосредственные подкаталоги `Root` и игнорировать `*.installing`; читать и распаковывать архив через буферный цикл со строгим подсчётом фактически распакованных байт `<= MaxUnpackedBytes` (как в `PortableBackup.ReadEntry`).

---

### BUG-09 — Создание `MVS_Analyzer/plugins` и `MVS_Analyzer/MVS_Backups` в текущей рабочей директории (CWD) на Linux/macOS при несуществующем `XDG_DATA_HOME`
- **Файлы и строки:**
  - `Infrastructure/PluginManager.cs:24`
  - `Infrastructure/PortableBackup.cs:72-73`
  - (также `Core/Models.cs:146`, `Benchmark/BenchmarkOptions.cs:16`, `Benchmark/BenchmarkReport.cs:726`)
- **Корневая причина:** `ApplicationDataPaths.GetLocalApplicationData()` по умолчанию вызывает `Environment.GetFolderPath(LocalApplicationData, SpecialFolderOption.None)`. На Linux/macOS, если `XDG_DATA_HOME` (или `$HOME/.local/share`) ещё не существует, .NET возвращает пустую строку `""`. В `Infrastructure/RunAuditor.cs:19-23` это уже исправлено через `SpecialFolderOption.DoNotVerify`, а в `PluginManager.cs` и `PortableBackup.cs` — нет. В результате `Path.Combine("", "MVS_Analyzer", ...)` превращается в относительный путь внутри CWD.
- **Воспроизведение:** `XDG_DATA_HOME=/tmp/does-not-exist mvs analyze ...` на Linux (без `MVS_APPDATA_ROOT` и `MVS_BACKUP_DIR`) создаёт `<CWD>/MVS_Analyzer/plugins` и `<CWD>/MVS_Analyzer/MVS_Backups`.
- **Направление исправления:** Использовать `Environment.SpecialFolderOption.DoNotVerify` и проверять `Path.IsPathFullyQualified(...)` во всех местах, вызывающих `GetLocalApplicationData()`.

---

### BUG-10 — Неверная классификация ошибок файловой системы и ACL на Windows в `workflow.py` / `workflow_cli.py`
- **Файлы и строки:**
  - `python/src/mvs/workflow.py:97-102, 116-133, 188, 198, 209-214`
  - `python/src/mvs/_windows_files.py:202-226, 325-408`
  - `python/src/mvs/workflow_cli.py:25-32`
- **Корневая причина:** На Linux `_read_regular` (`workflow.py:121-133`) переводит файловые ошибки в точные `WorkflowError` (`input_unavailable`, `invalid_file`, `input_changed`). На Windows `_read_regular` (`118-120`) и `_mkdir` (`98-100`) напрямую вызывают `_windows_files.read_regular` и `private_mkdir` **без трансляции исключений**. Они бросают обычный `ValueError` (при файле > лимита, hard-link, изменении файла при чтении, широком/наследуемом ACL `work_root`) и `FileNotFoundError` (`OSError`). Далее `WorkflowService.dispatch` (`211-214`) и `workflow_cli.py:29-30` превращают эти `ValueError` в ложный **`"code": "invalid_json"`**, а отсутствующий файл — в `"storage_error"` вместо `"input_unavailable"`.
- **Направление исправления:** Ввести типизированные исключения в `_windows_files.py` (либо явно транслировать их в `_read_regular` и `_mkdir` в `workflow.py`) в соответствующие коды `WorkflowError`.

---

### BUG-11 — Сломанная проверка Python wheel в релизном `SHA256SUMS.txt`
- **Файлы и строки:** `.github/workflows/release.yml:141, 150-154`
- **Корневая причина:** Строка 141 запускает `sha256sum "MVS_Analyzer_${tag}_linux-x64-cli.zip" "MVS_Analyzer_${tag}_source.zip" publish/python/*.whl > SHA256SUMS.txt`, записывая путь с подкаталогами `publish/python/mvs_analyzer-0.1.0-py3-none-any.whl`. При этом `softprops/action-gh-release@v2` (строки 150-154) публикует все файлы релиза плоско (только по basename). Команда `sha256sum -c SHA256SUMS.txt` на скачанных файлах релиза всегда падает на `.whl` (`No such file or directory`).
- **Направление исправления:** Собрать все ассеты в один плоский каталог `release-assets/` и генерировать `SHA256SUMS.txt` внутри него (`(cd release-assets && sha256sum * > SHA256SUMS.txt)`).

---

### BUG-12 — `.codex/skills/mvs-safe-development/scripts/change_guard.py` на Windows искажает SHA-256 всех бинарных файлов (нет `os.O_BINARY`)
- **Статус:** Подтверждено живым запуском на Windows 11 / Python 3.12.
- **Файлы и строки:** `.codex/skills/mvs-safe-development/scripts/change_guard.py:96`
- **Корневая причина:** `flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)` не содержит `getattr(os, "O_BINARY", 0)`. На Windows `os.open` без `O_BINARY` открывает файл в текстовом режиме CRT: преобразует `\r\n` → `\n` и **обрывает чтение на первом байте `0x1A` (Ctrl-Z / EOF)**.
- **Воспроизведение (подтверждено):** Для файла с содержимым `b"header\r\n\x1aREST_OF_BINARY_DATA"` `hashlib.sha256` даёт `88a13ab0d33b...`, а `change_guard.entry(...)["sha256"]` возвращает `565f129f4727...` (`MATCH: False`). Любые изменения бинарных архивов (`.zip`, `.png`, `.mvsplugin`) после первого `0x1A` полностью невидимы для `change_guard.py` на Windows.
- **Направление исправления:** Добавить `| getattr(os, "O_BINARY", 0)` в строку 96 и добавить регрессионный тест с `\r\n` и `\x1a` в `test_change_guard.py`.

---

### BUG-13 — `tools/migrate_root_layout.py` ломается на Windows из-за сравнения `st_ctime_ns` между `os.lstat` и `os.fstat`
- **Статус:** Подтверждено живым запуском на Windows 11 / Python 3.12 (`tools/test_root_layout.py`: **47 failures, 14 errors**).
- **Файлы и строки:** `tools/migrate_root_layout.py:233-246`
- **Корневая причина:** В Python 3.12 на Windows `os.lstat(path).st_ctime_ns` возвращает время создания файла (`CreationTime`), тогда как `os.fstat(fd).st_ctime_ns` возвращает `ChangeTime` (время последнего изменения метаданных/записи). Для любого файла, который был создан и затем записан (даже на 1 мс позже), `_identity(before) != _identity(opened)` всегда истинно и бросает `MigrationError: File changed while opening: ...`.
- **Воспроизведение:** `python tools/test_root_layout.py` на Windows 11 / Python 3.12.
- **Направление исправления:** Исключить `st_ctime_ns` из кросс-сравнения `lstat` vs `fstat` на Windows (сравнивать `(st_dev, st_ino, st_size, st_mtime_ns)` между `lstat` и `fstat`, либо сравнивать `fstat` только с `fstat` до/после чтения, как сделано в `change_guard.py:100-109`).

---

### BUG-14 — Windows-дефекты в `notebooks/mvs_colab.py`: обход проверки абсолютных путей в `safe_extract` и `AttributeError: signal.SIGKILL`
- **Статус:** Подтверждено живым запуском `tools/test_colab.py` (1 failure, 3 errors) и `tools/test_colab_control.py` (1 error) на Windows.
- **Файлы и строки:**
  - `notebooks/mvs_colab.py:62` (`safe_extract`)
  - `notebooks/mvs_colab.py:868-870` (`stop_process`)
- **Корневая причина:**
  1. На Windows `Path("/tmp/bad").is_absolute()` возвращает **`False`** (нет буквы диска, только `anchor == '\\'`), поэтому `safe_extract` не отклоняет ZIP-запись `"/tmp/bad"` (`test_zip_traversal` падает: `AssertionError: ValueError not raised`). Кроме того, в самом тесте `zipfile.ZipFile.writestr("a\\b", ...)` на Windows нормализует `\` в `/` при записи, поэтому строка `"a\\b"` вообще не проверяет обратные слеши на Windows.
  2. `stop_process` на строках 868–870 безусловно обращается к `signal.SIGKILL` и `os.killpg`, которых нет на Windows (`AttributeError: module 'signal' has no attribute 'SIGKILL'`), а часть тестов в `tools/test_colab.py` безусловно импортирует `fcntl`.
- **Направление исправления:** В `safe_extract` дополнительно проверять `item.filename.startswith("/") or bool(relative.anchor)` (или `PurePosixPath(item.filename).is_absolute()`). В `stop_process` (если модуль должен тестироваться кроссплатформенно) добавить fallback на `process.terminate()` / `process.kill()` на Windows, либо явно помечать Linux-only тесты Colab через `@unittest.skipUnless(os.name == "posix", ...)`.

---

## P2 — Средние баги (численные краевые случаи, CLI, Python API и тесты)

### BUG-15 — `NumericalMethods.MinimizeWithRecording` не валидирует `start` на конечность и схлопывает симплекс на узких границах
- **Файлы и строки:** `Core/NumericalMethods.cs:17-19, 32-34`
- **Причина:**
  1. Строка 17 проверяет `lower` и `upper` на `double.IsFinite`, но не проверяет `start`. `Math.Clamp(double.NaN, lower[i], upper[i])` возвращает `NaN`, и оптимизатор впустую крутит все `maximumIterations`.
  2. Строка 33 вычисляет `step = .08 * Math.Max(1, Math.Abs(start[i - 1]))`. Если `upper[i - 1] - lower[i - 1] < step` и `points[0][i - 1] == lower[i - 1]`, шаг вниз обрезается обратно в `lower[i - 1]`, схлопывая вершину `i` в точку `0` (вырожденный симплекс с 0-й итерации).
- **Исправление:** Проверять `start.All(double.IsFinite)` на входе и ограничивать `step` шириной допустимого интервала (выбирая направление с большим запасом до границы).

---

### BUG-16 — `NumericalMethods.StandardErrors` принимает штрафной сентинел `1e100` из `MelsmAnalysis.Objective` за валидную NLL
- **Файлы и строки:** `Core/MelsmAnalysis.cs:137, 159`; `Core/NumericalMethods.cs:90-104`
- **Причина:** `MelsmAnalysis.Objective` подменяет нефинитную NLL конечным штрафом `1e100` (нужно для Nelder–Mead). На строке 159 эта же функция передаётся в `StandardErrors`. Если конечная разность `±1e-4` попадает в область нефинитной NLL (`1e100`), диагональ гессиана становится `~1e108`, разложение Холецкого может пройти и вернуть фиктивные микроскопические `SE ~ 1e-54` со статусом `"approximate_pointwise_wald_95"`.
- **Исправление:** Передавать в `StandardErrors` нештрафованную функцию (возвращающую `double.NaN` при отказе) и проверять `double.IsFinite` для всех вычислений `objective` в `StandardErrors`.

---

### BUG-17 — `MetricRegistry.ComputeLegacy` нарушает контракт `MinMeasurements = 2` и фильтрацию нефинитных значений
- **Файлы и строки:** `Core/MetricRegistry.cs:38-49, 92-93, 141-165`
- **Причина:** Все 12 legacy-метрик объявляют `MinMeasurements = 2` и требуют конечности всех элементов (как в `UnavailabilityReason` и `Compute`), но `ComputeLegacy` проверяет только `values.Length == 0`. Для `[10.0]` возвращает конечные числа для 10 из 12 метрик, а для `[double.NaN, 10.0, 20.0]` возвращает конечные `median = 10.0`, `mad = 0.0`, `normalized_mad = 0.0`.
- **Исправление:** Заменить на строке 143 `if (values.Length == 0)` на `if (values.Length < 2 || values.Any(x => !double.IsFinite(x)))`.

---

### BUG-18 — Расхождение tie-break между `CalibrationRecommendations.Build` и `Summarize` + инверсия `-1` для staged-метрик
- **Файлы и строки:** `Core/CalibrationRecommendations.cs:67-71, 125`
- **Причина:** `Build` (строка 70) разрешает ничьи по `Power` через `.ThenBy(x => Array.IndexOf(AnalysisEngine.MetricKeys, x.Row.Metric))`, а `Summarize` (строка 125) использует `.OrderByDescending(x => x.Power).FirstOrDefault()` без `.ThenBy(...)`. На неупорядоченном списке `rows` при равной мощности (часто `1.0`) `Build` и `Summarize` могут выбрать разные `BestMetric`. Кроме того, для любой staged-метрики 1.5 `Array.IndexOf` вернёт `-1`, поставив её *раньше* индекса `0`.
- **Исправление:** Вынести единый порядок сравнения по `MetricRegistry.All` (с fallback `int.MaxValue`) и использовать его в обоих методах.

---

### BUG-19 — Вводящий в заблуждение `MdeStatus` в `VarianceAnalysis` при отказе нулевой модели или избытке ошибок симуляции
- **Файлы и строки:** `Core/VarianceAnalysis.cs:179, 192-199, 206-207`
- **Причина:** При `!usable` цикл симуляции не запускается, `gridTotal` остаётся `[0,0,0,0,0]`, и строка 207 записывает `MdeStatus = "insufficient_simulations"` (или `"zero_baseline"`) вместо `"bootstrap_or_fit_failure"`, даже если задано `repetitions >= 500`. При `!validRates` (избытке ошибок) `MdeStatus` сообщает `"target_not_reached_or_invalid_curve"` вместо `"excess_simulation_failures"`.
- **Исправление:** В `MdeStatus` сначала проверять `!usable ? "bootstrap_or_fit_failure" : componentAtBoundary ? "zero_baseline" : !validRates ? "excess_simulation_failures" : ...`.

---

### BUG-20 — `ScientificMath.Quantile` и `BenchmarkMath.Quantile` падают с `IndexOutOfRangeException` при `q = double.NaN`
- **Файлы и строки:** `Core/ScientificInfrastructure.cs:169`; `Benchmark/BenchmarkMath.cs:93-96`
- **Причина:** В .NET `Math.Clamp(double.NaN, 0, 1)` возвращает `NaN`, а приведение `(int)NaN` в unchecked-контексте даёт `int.MinValue`, что немедленно бросает `IndexOutOfRangeException` при обращении к `sorted[lo]` / `clean[low]`.
- **Исправление:** Добавить `if (!double.IsFinite(q)) return double.NaN;` в начале обоих методов.

---

### BUG-21 — Дублирующиеся заголовки столбцов CSV тихо игнорируются в `CsvImporter`
- **Файлы и строки:** `Infrastructure/CsvImporter.cs:40-46, 76-81`
- **Причина:** `Find`/`Match` берёт индекс первого совпадения. При дублировании колонок (например, `entity,group,value,value`) второй столбец молча отбрасывается без ошибки и предупреждения.
- **Исправление:** Отклонять дублирующиеся заголовки (без учёта регистра) либо явно запрещать неоднозначное сопоставление обязательных ролей (`entity`, `group`, `value`, `sequence`).

---

### BUG-22 — Перекрытие верифицированного `import_profile.json` в `RemoteJob.Read` и падение `mvs state-check --job <dir>`
- **Файлы и строки:** `Infrastructure/RemoteJob.cs:122-129`; `MvsAnalyzer.Cli/HeadlessRun.cs:153, 182`
- **Причина:**
  1. `RemoteJob.cs:128` добавляет верифицированный по хешу `import_profile.json` в `PluginAssets.Current.ImportProfiles` только если там ещё нет профиля с таким `Id`. Если локально установлен плагин с тем же `Id`, верифицированный профиль задания тихо игнорируется.
  2. `HeadlessRun.StateCheck` (строка 182) передаёт `--job` напрямую в `RemoteJob.Read(jobPath)` без разворачивания каталога в `job.json`, в отличие от `HeadlessRun.Settings` (строка 153). При передаче каталога команда падает с `IOException`/`UnauthorizedAccessException`.
- **Исправление:** Передавать профиль задания с явным приоритетом над глобальным `PluginAssets.Current`; в `StateCheck` нормализовать каталог в `Path.Combine(path, RemoteJob.JobFileName)` так же, как в `Settings`.

---

### BUG-23 — Утечка `JsonDocument` в `RunAuditor.ReadJournal` и локально-зависимый `int.TryParse` в `PluginAssets.Apply`
- **Файлы и строки:** `Infrastructure/RunAuditor.cs:150`; `Infrastructure/PluginAssets.cs:149-153`
- **Причина:**
  1. В `RunAuditor.ReadJournal:150` `JsonDocument.Parse(lines[i])` не обёрнут в `using` (утечка арендованных буферов `ArrayPool<byte>` на каждой строке журнала; на строке 200 в `AuditRun` `using` используется).
  2. В `PluginAssets.Apply:149-153` `int.TryParse` вызывается без `CultureInfo.InvariantCulture`; в локалях с Юникод-минусом `U+2212` (`sv-SE`, `fi-FI`, `nn-NO`) отрицательные значения вроде `minValue = "-1000000"` не парсятся и молча игнорируются.
- **Исправление:** Добавить `using` в `RunAuditor.cs:150` и `NumberStyles.Integer, CultureInfo.InvariantCulture` в `PluginAssets.cs:149-153`.

---

### BUG-24 — Баги Python-обёртки `mvs.engine.Engine`: `~`, дубликаты `--json`/`--quiet` и экранирование путей на Windows
- **Статус:** Пункт 3 подтверждён живым прогоном `pytest python/tests` на Windows (**20 падений** в `test_engine_errors.py`).
- **Файлы и строки:** `python/src/mvs/engine.py:88-90, 94, 98, 102, 121-139`; `python/tests/test_engine_errors.py:73, 207`
- **Причина:**
  1. На строке 89 `Path(explicit).exists()` вызывается **до** `.expanduser()`, из-за чего `Engine("~/bin/mvs")` всегда даёт ложный `EngineNotFoundError`.
  2. `_invoke` (строка 122) безусловно дописывает `--json` и `--quiet`, а `CliArguments.Validate` запрещает дубликаты флагов -> `engine.calibrate(..., quiet=True)` падает с `InputError: Duplicate option: --quiet`.
  3. В строках 94, 98, 102, 131, 135, 139 путь форматируется через `{requested!r}` / `{self.executable!r}` (`repr`), который на Windows удваивает обратные слеши (`'C:\\\\Users\\\\...'`). При этом `test_engine_errors.py:73, 207` проверяет `self.assertIn(str(self.cli), str(exc))`, что даёт 20 падений на Windows.
- **Исправление:** Вызывать `.expanduser()` до `.exists()`; не дублировать/отклонять `json` и `quiet` в `_append_options`; согласовать формат пути в сообщениях об ошибках и тестах (`repr(str(self.cli))` в тестах или неэкранированный путь в `engine.py`).

---

### BUG-25 — Непереносимые POSIX-допущения в тестовых обвязках на Windows
- **Статус:** Подтверждено живыми прогонами на Windows 11 / Python 3.12.
- **Файлы и строки:**
  1. `python/tests/test_api.py:84-86` — создаёт POSIX shebang-скрипт `mvs-fake` без `.cmd`/обёртки и без `@unittest.skipUnless(os.name == "posix", ...)` → **4 падения** `OSError: [WinError 193]`.
  2. `python/tests/test_windows_workflow.py:49-50` — жёсткий `self.assertTrue(configured, "Set MVS_ACL_TEST_PROBE ...")` вместо `self.skipTest(...)` → **2 падения** при стандартном запуске `pytest python/tests` без предсобранного `WindowsAclProbe.exe`.
  3. `tools/test_release_bundle.py:70` — использует `str(path.relative_to(self.out))` (с `\` на Windows) вместо `.as_posix()`, из-за чего падает `test_complete_fixture_bytes_and_cli_mode`, плюс 7 тестов вызывают `symlink_to` без `skipTest` при `WinError 1314`.
  4. `tools/test_paper_benchmark_runner.py:111` (88 ошибок `FileNotFoundError: bash`) и `tools/test_paper_benchmark.py:159` (2 ошибки `WinError 1314` на `symlink_to`) — не пропускаются корректно на Windows без `bash` / прав на симлинки.
- **Исправление:** Добавить кроссплатформенную `.cmd`-обёртку в `test_api.py`, использовать `.as_posix()` в `test_release_bundle.py:70`, и использовать `self.skipTest(...)` при отсутствии `MVS_ACL_TEST_PROBE`, `bash` или прав создания симлинков (`WinError 1314`).

---

## Что НЕ является багом (задокументированные ограничения / контракты)

Чтобы при исправлении ИИ-агент не сломал намеренные контракты репозитория, отдельно фиксируем пункты, которые **НЕ нужно «чинить»**:
- **Научный статус `BENCH-1.2.0` (`NO-GO`):** задокументировано в `docs/PROJECT_READINESS_HANDOFF.md` (мощность не прошла порог, стабильность не определена); активный движок `1.6.2`, 12 legacy-метрик, Bonferroni, профиль `MVS-1.4.0`.
- **Версия `1.4.0` в `README.md`, `MvsAnalyzer.csproj` и `MvsAnalyzer.Cli.csproj`:** намеренно закреплена статическим контрактом в `tools/check_source.py:95-96` (`1.4.0` — замороженный релиз desktop, `1.5.0` — рабочий чекпоинт развития).
- **Staged-метрики (`Huber`, `Hodges-Lehmann`, `Qn`, `log-SD`) и отсутствие production null-генератора для `maxT`:** явно помечены как незавершённые/экспериментальные в `docs/PROJECT_READINESS_HANDOFF.md`.
- **Исторические архивы в `benchmark_history/` и `validation/`:** защищены правилами `.codex/skills/mvs-safe-development/SKILL.md` — изменять их нельзя.
