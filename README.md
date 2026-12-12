<p align="center"><img src="docs/assets/logo.png" width="176" alt="MVS Analyzer logo"></p>
<h1 align="center">MVS Analyzer</h1>
<p align="center">Explore what repeated measurements can reveal about differences between groups.</p>
<p align="center"><a href="#русский">Русский</a></p>

<p align="center">
  <img src="https://img.shields.io/github/actions/workflow/status/d1d2dopamine/MVS-Analyzer/ci.yml?branch=main&label=build&style=flat-square" alt="build">
  <img src="https://img.shields.io/badge/release-1.4.0-1f6feb?style=flat-square" alt="release 1.4.0">
  <img src="https://img.shields.io/badge/engine-1.6.2-6f42c1?style=flat-square" alt="engine 1.6.2">
  <img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT license">
  <a href="https://doi.org/10.5281/zenodo.22836364"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.22836364.svg" alt="DOI: 10.5281/zenodo.22836364"></a>
</p>

MVS Analyzer is a local tool for comparing groups when each person, sample or device was measured more than once. Say two groups each took a reaction-time test several times. Did one group respond more slowly? Did reaction times vary more from trial to trial, or did people in one group differ more from one another? Each person counts as one unit in the group comparison.

## What you can do

- Compare independent groups and inspect the size of the differences, their uncertainty, and the analysis diagnostics.
- Run a calibration: simulate changes you care about and see how often different summaries detect them or flag a difference when none was simulated.
- Estimate how much variability comes from within or between people, compare estimators on simulated data with known answers, or explore different conditions measured on the same people.
- Save the calibration, results, and run settings so you can check what went into the analysis.

The calibration applies to the data and scenarios you chose. A metric that works well in one study may not suit another. The development version has not been validated for confirmatory research. See [validation and limitations](docs/VALIDATION.md) and [project readiness](docs/PROJECT_READINESS_HANDOFF.md).

## Quick start

Install the [.NET 8 SDK](https://dotnet.microsoft.com/download/dotnet/8.0), then run from the repository root:

```bash
dotnet run --project MvsAnalyzer.Cli -- calibrate --in examples/demo_three_groups.csv --out calibration --repetitions 150 --seed 20260719
dotnet run --project MvsAnalyzer.Cli -- analyze --in examples/demo_three_groups.csv --calibration calibration --out analysis
```

The first command estimates how well the summaries detect simulated changes in the bundled data. The second uses that calibration to compare the groups in the example. The 150 repetitions keep the demo small; they are not a recommended budget for a research calibration.

Start with `calibration/calibration.csv` for the calibration summary, then look for `results.csv` in the run folder under `analysis/`. See [output files](docs/OUTPUTS.md) for what the columns mean. For CLI options, use `dotnet run --project MvsAnalyzer.Cli -- --help`.

For your own CSV or TSV, put one measurement on each row. Use `entity` for the person, sample or device ID, `group` for its independent group, and `value` for the number you measured. You can add `sequence` for an integer measurement order or time point. Keep to one outcome and consistent units. If the same people were measured under multiple conditions, use the repeated-measures workflow instead. See [input requirements and examples](docs/DATA_FORMAT.md).

## Ways to use MVS

- **CLI:** run analyses locally or from scripts.
- **Python, Jupyter and Colab:** use the [Python API](docs/PYTHON_API.md), which calls the same compiled engine. A compatible CLI is required; statistical methods are not reimplemented in Python.
- **Local MCP:** an optional [experimental interface](docs/LOCAL_MCP.md) for summary analysis with an existing calibration. The [Windows Server acceptance run for `b60824d`](https://github.com/d1d2dopamine/MVS-analyzer/actions/runs/38962489804) passed; newer source and a Windows 11 desktop MCP host still need verification.

Development focuses on CLI and Python. The desktop application is archived at version 1.4.0.

## Documentation

Start with [methods](docs/METHODS.md), [validation and limitations](docs/VALIDATION.md), or the [documentation index](docs/README.md). Setup guides, output formats, compatibility rules and development reports live there.

## Contributing

Start with [the project guide](AGENTS.md) for the source map and quick checks.

## Privacy

Local analysis requires no MVS account and sends no telemetry. Colab runs on Google's service; review sensitive data before uploading or sharing a notebook or job archive.

## License and citation

MVS Analyzer is released under the [MIT License](LICENSE). Use [CITATION.cff](CITATION.cff) for citation metadata. Archived software version 1.4.0: [doi:10.5281/zenodo.22836364](https://doi.org/10.5281/zenodo.22836364).

## Русский

MVS Analyzer помогает сравнивать группы, когда каждого человека, образец или прибор измеряли несколько раз. Например, две группы людей по нескольку раз прошли тест на скорость реакции. Можно проверить, кто реагировал медленнее в целом, у кого сильнее менялось время от попытки к попытке и в какой группе различия между людьми были больше. В таком сравнении каждый человек считается одним наблюдением.

При калибровке программа моделирует изменения, которые вас интересуют. Затем показывает, как часто разные показатели замечают эти изменения и как часто находят различия там, где их не было. Результаты сохраняются вместе с настройками и диагностикой. Выводы калибровки зависят от ваших данных и выбранного сценария: показатель, полезный в одном исследовании, может не подойти для другого.

Есть отдельные сценарии для оценки разброса внутри людей и между ними, сравнения методов на моделируемых данных с известными параметрами и экспериментального анализа повторных условий. Текущая версия ещё не прошла валидацию для подтверждающих научных выводов. См. [ограничения](docs/VALIDATION.md) и [состояние готовности](docs/PROJECT_READINESS_HANDOFF.md).

Чтобы попробовать программу, установите .NET 8 SDK и выполните две команды из раздела [Quick start](#quick-start). Первая готовит калибровку, вторая сравнивает группы на примере из репозитория. Чтобы взять свои данные, сделайте CSV или TSV с одной строкой на измерение и столбцами `entity`, `group` и `value`. Если одни и те же люди участвовали в нескольких условиях, используйте сценарий повторных измерений. Подробнее см. [формат данных](docs/DATA_FORMAT.md).

Основные интерфейсы — CLI и [Python API](docs/PYTHON_API.md), использующие один вычислительный движок. Есть экспериментальный [локальный MCP](docs/LOCAL_MCP.md) для анализа с готовой калибровкой; [проверка на Windows Server для `b60824d`](https://github.com/d1d2dopamine/MVS-analyzer/actions/runs/38962489804) прошла. Более свежий код и запуск из MCP-клиента на Windows 11 ещё не проверены. Desktop-версия 1.4.0 архивная. Все руководства и технические отчёты собраны в [документации](docs/README.md).
